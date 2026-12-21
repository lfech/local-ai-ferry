"""Drive the saved terminal connection through a disposable Open WebUI."""

import asyncio
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

from aiohttp import ClientSession, ClientTimeout, DummyCookieJar, FormData


# Endpoints of the Open WebUI terminal API exercised below.
CONNECTION = "/api/v1/configs/terminal_servers"
TERMINALS = "/api/v1/terminals/"
WORKSPACE = TERMINALS + "workspace"

# Compile the C library and link the C++ client directly with GCC and G++.
COMPILE_SOFTWARE = """gcc -std=c11 -Wall -Wextra -Werror -c arithmetic.c -o build/arithmetic.o
g++ -std=c++17 -Wall -Wextra -Werror check.cpp build/arithmetic.o -o build/check_arithmetic
"""

# Seed script: build a tiny project whose test initially fails.
BUILD_SOFTWARE = """set -eu
mkdir -p build
cat > arithmetic.c <<'EOF'
int add(int left, int right) { return left + right - 1; }
EOF
cat > check.cpp <<'EOF'
extern "C" int add(int, int);
int main() { return add(19, 23) == 42 ? 0 : 1; }
EOF
""" + COMPILE_SOFTWARE

# Seed script: fix the seeded bug, rebuild and add a pytest check.
FIX_SOFTWARE = """set -eu
python3 - <<'PY'
from pathlib import Path
source = Path("arithmetic.c")
source.write_text(source.read_text().replace("right - 1", "right"))
PY
""" + COMPILE_SOFTWARE + """cat > test_cli.py <<'EOF'
import subprocess

def test_arithmetic_binary():
    subprocess.run(["./build/check_arithmetic"], check=True)
EOF
"""

# After a restart, rebuild with GCC and G++ without cleaning the persisted build first.
REBUILD_SOFTWARE = "set -eu\n" + COMPILE_SOFTWARE

# Seed script: run both the compiled binary and the pytest suite.
TEST_SOFTWARE = """set -eu
./build/check_arithmetic
pytest -q test_cli.py
"""

# Seed script: create the minimal Sphinx source tree.
CONFIGURE_DOCS = """set -eu
mkdir -p docs
printf "project = 'Arithmetic'\n" > docs/conf.py
"""
BUILD_DOCS = "sphinx-build -W -q -b html docs html"


# Disposable credentials shared by the seeded accounts.
def credentials(name):
    return {"email": f"{name}@example.com", "password": "Disposable-workspace-test-42!"}


# Thin async client for the Open WebUI and terminal endpoints.
class WebUI:
    # Keep the shared session and base URL for all requests.
    def __init__(self, session, url):
        self.session = session
        self.url = url

    # Issue a request, add the bearer token, and enforce the expected status. A provisioner that is briefly busy
    # after a cold start may answer with its documented 503; retry that case a couple of times.
    async def request(self, method, path, account=None, *, status=200, raw=False, headers=None, **kwargs):
        headers = dict(headers or {})
        if account:
            headers["Authorization"] = f"Bearer {account['token']}"
        for attempt in range(3):
            async with self.session.request(method, self.url + path, headers=headers, **kwargs) as response:
                if response.status == status:
                    if status != 200:
                        return None
                    return await (response.read() if raw else response.json())
                body = (await response.text())[:512]
                if (status == 200 and response.status == 503
                        and "Tool workspace is unavailable" in body and attempt < 2):
                    await asyncio.sleep(0.75 * (attempt + 1))
                    continue
                raise AssertionError(f"{method} {path}: expected {status}, got {response.status}\n{body}")

    # Execute a workspace command and check its terminal status and exit code.
    async def run(self, account, command, *, exit_code=0, wait=55, chat=None):
        # The account's commands and the model's tool calls reach the same container of the chat.
        result = await self.request(
            "POST", WORKSPACE + "/execute", account, params={"wait": wait},
            json={"command": command}, headers={"X-Session-Id": chat} if chat else None,
        )
        assert result["status"] != "running", result
        if exit_code is None:
            assert result["exit_code"] not in (0, None), result
        else:
            assert result["exit_code"] == exit_code, result

    # Upload an Sphinx source file and verify the reported size.
    async def upload_docs(self, account, content):
        form = FormData()
        form.add_field("file", content.encode(), filename="index.rst", content_type="text/plain")
        uploaded = await self.request(
            "POST", WORKSPACE + "/files/upload", account, params={"directory": "docs"}, data=form,
        )
        assert uploaded["size"] == len(content.encode()), uploaded

    # Download the built HTML archive and assert its rendered text.
    async def check_docs(self, account, expected):
        data = await self.request(
            "POST", WORKSPACE + "/files/archive", account, json={"paths": ["html/index.html"]}, raw=True,
        )
        with ZipFile(BytesIO(data)) as archive:
            assert expected.encode() in archive.read("index.html"), expected


# Create an admin, grant two users access, and save the terminal connection.
async def configure(webui, key):
    admin = await webui.request("POST", "/api/v1/auths/signup", json={"name": "admin", **credentials("admin")})
    assert admin["role"] == "admin"
    accounts = []
    for name in ("alice", "bob", "denied"):
        account = await webui.request(
            "POST", "/api/v1/auths/add", admin, json={"name": name, "role": "user", **credentials(name)},
        )
        assert account["role"] == "user"
        accounts.append(account)
    connection = {
        "id": "workspace", "name": "Build workspace", "url": "http://terminal-server:8000",
        "auth_type": "bearer", "key": key,
        "config": {"access_grants": [
            {"principal_type": "user", "principal_id": account["id"], "permission": "read"}
            for account in accounts[:2]
        ]},
    }
    verified = await webui.request("POST", CONNECTION + "/verify", admin, json=connection)
    assert verified == {"status": True, "type": "terminal"}, verified
    connection["server_type"] = verified["type"]
    await webui.request("POST", CONNECTION, admin, json={"TERMINAL_SERVER_CONNECTIONS": [connection]})
    return accounts


# Check per-user access, advertised tools and inline command output.
async def check_access(webui, accounts, *, palette="standard"):
    alice, bob, denied = accounts
    for account in (alice, bob):
        connections = await webui.request("GET", TERMINALS, account)
        assert [connection["id"] for connection in connections] == ["workspace"], connections
    assert await webui.request("GET", TERMINALS, denied) == []
    await webui.request("POST", WORKSPACE + "/execute", denied, status=404, json={"command": "true"})
    metadata = await webui.request("GET", WORKSPACE + "/api/config", alice)
    assert metadata["features"]["terminal"] and metadata["features"]["system"], metadata
    schema = await webui.request("GET", WORKSPACE + "/openapi.json", alice)
    tools = {operation["operationId"] for methods in schema["paths"].values() for operation in methods.values()}
    expected = {"run_command", "get_process_status", "display_file", "read_user_terminal", "send_user_terminal_input"}
    if palette == "standard":
        expected.update({"list_files", "glob_search", "grep_search", "read_file", "write_file", "replace_file_content",
                         "match_files", "search_files", "list_processes", "send_process_input", "kill_process"})
    assert tools == expected, tools
    description = schema["paths"]["/execute"]["post"]["description"]
    assert "return its output and exit code" in description and "background" not in description, description
    # The terminal server answers the system prompt, which Open WebUI adds to every chat with the terminal.
    prompt = await webui.request("GET", WORKSPACE + "/system", alice)
    guidance = ("replace_file_content for targeted edits" if palette == "standard"
                else "run_command runs shell commands for file work")
    assert guidance in prompt["prompt"], prompt
    # A command without a wait returns its output in the same call, as a model's tool call does.
    result = await webui.request("POST", WORKSPACE + "/execute", alice, json={"command": "sleep 0.25; echo inline"})
    assert result["status"] == "done" and result["exit_code"] == 0, result
    assert "inline" in "".join(entry.get("data", "") for entry in result.get("output", [])), result


# A draft starts in an empty private directory beneath /home/chat.
async def check_draft_directories(webui, account):
    cwd = await webui.request("GET", WORKSPACE + "/files/cwd", account)
    assert cwd["cwd"] == cwd["home"] == "/home/user", cwd
    assert cwd["root"] == {"path": "/home", "label": "home"}, cwd
    listing = await webui.request("GET", WORKSPACE + "/files/list", account, params={"directory": "."})
    assert listing["dir"] == "/home/user" and listing["writable"], listing
    folders = await entries(webui, WORKSPACE, account, cwd["root"]["path"])
    assert folders["user"] == folders["chat"] == "directory", folders
    # A draft's container has its own empty /home/chat; the chat gets a container of its own.
    draft = await webui.request("GET", WORKSPACE + "/files/list", account, params={"directory": "/home/chat"})
    assert draft["dir"] == "/home/chat" and draft["writable"] and not draft["entries"], draft


# Project a directory listing into a simple name-to-type map.
async def entries(webui, terminal, account, directory="."):
    listing = await webui.request("GET", terminal + "/files/list", account, params={"directory": directory})
    return {entry["name"]: entry["type"] for entry in listing["entries"]}


# Where Open WebUI stores each account's recent-folder records.
def folder_history(account):
    return f"/home/user/.open-webui/users/{account['id']}/folders"


# Reproduce the folder picker's view of the newest path-hashed records.
async def picker_choices(webui, account, chat=None):
    directory = folder_history(account)
    headers = {"X-Session-Id": chat} if chat else None
    response = await webui.request("GET", WORKSPACE + "/files/list", account, headers=headers,
                                   params={"directory": directory})
    # The v0.13.4 menu reads the eight newest path-hashed files from this directory.
    records = [
        entry for entry in response["entries"]
        if entry["type"] == "file" and re.fullmatch(r"[a-f0-9]{64}\.json", entry["name"])
    ]
    records.sort(key=lambda entry: entry.get("modified") or 0, reverse=True)
    files = await asyncio.gather(*(
        webui.request("GET", WORKSPACE + "/files/read", account, headers=headers,
                      params={"path": f"{directory}/{entry['name']}"})
        for entry in records[:8]
    ))
    return [json.loads(file["content"])["path"] for file in files]


# The picker exposes defaults plus six recent folders, isolated per account.
async def check_picker_choices(webui, account, other_account):
    defaults = ["/home/user", "/home/chat"]
    assert await picker_choices(webui, account) == defaults
    await webui.request("GET", WORKSPACE + "/files/list", account, status=404,
                        params={"directory": folder_history(other_account)})

    # The native writes still store ordinary recent folders and a choice of chat.
    recent = [f"/home/user/project-{number}" for number in range(8)]
    for path in [*defaults, *recent]:
        filename = sha256(path.encode()).hexdigest() + ".json"
        await webui.request("POST", WORKSPACE + "/files/write", account, json={
            "path": f"{folder_history(account)}/{filename}", "content": json.dumps({"path": path}),
        })
    choices = await picker_choices(webui, account)
    assert choices[:2] == defaults and len(choices[2:]) == 6 and set(choices[2:]) <= set(recent), choices
    stored = await entries(webui, WORKSPACE, account, folder_history(account))
    assert {sha256(path.encode()).hexdigest() + ".json" for path in recent} <= stored.keys()
    assert await picker_choices(webui, other_account) == defaults


# Chat workspaces scope file operations and commands to each saved chat.
async def check_chat_directories(webui, account, other_account):
    # Open WebUI sends the picker's selection as the working directory of the new chat.
    chats = []
    for title, directory in (("Delete active workspace", "/home/chat/"), ("Keep through restart", "/home/user")):
        saved = await webui.request(
            "POST", "/api/v1/chats/new", account,
            json={"chat": {"title": title, "terminal_id": "workspace", "working_directory": directory}},
        )
        assert saved["chat"]["working_directory"] == directory, saved
        chats.append(saved)
    ids = [saved["id"] for saved in chats]
    first, second = (f"{WORKSPACE}/chats/{chat}" for chat in ids)
    chat_header = {"X-Session-Id": ids[0]}
    assert (await picker_choices(webui, account, chat=ids[0]))[:2] == ["/home/user", "/home/chat"]
    cwd = await webui.request("GET", WORKSPACE + "/files/cwd", account, headers=chat_header)
    assert cwd == {"cwd": "/home/chat", "home": "/home/user", "root": {"path": "/home", "label": "home"}}, cwd
    folders = await entries(webui, first, account, "/home")
    assert folders["user"] == folders["chat"] == "directory", folders

    # The first message initializes the selected directory after Open WebUI saves the chat.
    selected = await webui.request("POST", WORKSPACE + "/files/cwd", account, headers=chat_header,
                                   json={"path": chats[0]["chat"]["working_directory"]})
    assert selected["cwd"] == "/home/chat", selected
    # Use the advertised file operations with the same session the model uses.
    path = "project/model.txt"
    content = "quote: 'unchanged'\nvalue: $HOME\nrepeat\nrepeat\n"
    written = await webui.request("POST", WORKSPACE + "/files/write", account, headers=chat_header,
                                  json={"path": path, "content": content})
    assert written["created"] and written["path"] == f"/home/chat/{path}", written
    assert (await entries(webui, first, account))["project"] == "directory"
    assert (await entries(webui, first, account, "project"))["model.txt"] == "file"

    names = await webui.request("GET", WORKSPACE + "/files/glob", account, headers=chat_header,
                                params={"path": "project", "pattern": "*.txt"})
    assert [match["path"] for match in names["matches"]] == ["model.txt"], names
    matches = await webui.request("GET", WORKSPACE + "/files/grep", account, headers=chat_header,
                                  params={"path": "project", "query": "value: $HOME", "regex": "false"})
    assert [(match["file"], match["line"]) for match in matches["matches"]] == [(f"/home/chat/{path}", 2)], matches

    await webui.request("POST", WORKSPACE + "/files/replace", account, headers=chat_header, status=400,
                        json={"path": path, "replacements": [{"target": "repeat", "replacement": "wrong"}]})
    await webui.request("POST", WORKSPACE + "/files/replace", account, headers=chat_header,
                        json={"path": path, "replacements": [{"target": "$HOME", "replacement": "$PWD"}]})
    edited = await webui.request("GET", WORKSPACE + "/files/read", account, headers=chat_header, params={"path": path})
    assert edited["content"] == content.replace("$HOME", "$PWD"), edited
    await webui.request("GET", second + "/files/read", account, status=404, params={"path": f"/home/chat/{path}"})
    await webui.request("POST", first + "/files/write", other_account, status=403,
                        json={"path": path, "content": "unauthorized"})

    selected = await webui.request("POST", WORKSPACE + "/files/cwd", account, headers=chat_header,
                                   json={"path": "/home/user"})
    assert selected["cwd"] == "/home/user", selected
    await webui.run(account, "mkdir shared-check && printf shared > shared-check/model.txt", chat=ids[0])
    assert (await entries(webui, first, account))["shared-check"] == "directory"
    assert (await entries(webui, first, account, "shared-check"))["model.txt"] == "file"
    assert (await entries(webui, WORKSPACE, account))["shared-check"] == "directory"
    # Commands run as the account's own user in the chat's container, in the selected directory of its folder.
    await webui.run(account, 'test -f shared-check/model.txt && test "$(id -u)" = 1000 && touch model-written '
                    '&& pwd > /home/chat/command-cwd', chat=ids[0])
    assert (await entries(webui, first, account))["model-written"] == "file"
    command_cwd = await webui.request("GET", first + "/files/read", account, params={"path": "/home/chat/command-cwd"})
    assert command_cwd["content"].strip() == "/home/user", command_cwd

    assert "project" not in await entries(webui, second, account, "/home/chat")
    assert (await entries(webui, second, account, "/home/user/shared-check"))["model.txt"] == "file"
    await webui.request("GET", first + "/files/list", other_account, status=403)
    await webui.run(account, "printf retained > /home/chat/marker.txt", chat=ids[1])
    archived = await webui.request("POST", f"/api/v1/chats/{ids[1]}/archive", account)
    assert archived["archived"], archived
    assert await webui.request("DELETE", f"/api/v1/chats/{ids[0]}", account)
    await webui.request("GET", first + "/files/list", account, status=403)
    return ids[1]


# Output must stream to the terminal pane before the command completes.
async def check_live_command_output(webui, account):
    """The Terminal pane follows a model's command while it runs: its output arrives before the command ends."""
    url = webui.url.replace("http://", "ws://", 1) + WORKSPACE
    auth = {"type": "auth", "token": account["token"], "chat_id": ""}
    gate = ".release-live-output-test"
    script = f"""
trap 'rm -f {gate}' EXIT
echo live-stdout
echo live-stderr >&2
while [ ! -e {gate} ]; do sleep 0.1; done
echo live-finished
"""
    output = ""
    async with webui.session.ws_connect(url + "/execute") as processes:
        await processes.send_json(auth)
        # Like a model's tool call, the command names no wait, so the call returns only when the command ends.
        command = asyncio.create_task(
            webui.request("POST", WORKSPACE + "/execute", account, json={"command": script}))
        process = None
        while process is None:
            listing = await asyncio.wait_for(processes.receive_json(), 30)
            process = next((entry for entry in listing if entry["command"] == script), None)
        async with webui.session.ws_connect(f"{url}/execute/{process['id']}/status") as stream:
            await stream.send_json(auth)
            while not ("live-stdout" in output and "live-stderr" in output):
                update = await asyncio.wait_for(stream.receive_json(), 30)
                output += "".join(entry.get("data", "") for entry in update.get("output", []))
            assert not command.done(), "The command's output arrived only after the command ended."
            await webui.run(account, f"touch {gate}")
    result = await command
    assert result["status"] == "done" and result["exit_code"] == 0, result
    assert "live-finished" in "".join(entry.get("data", "") for entry in result["output"]), result


# Seed Alice's build workspace with code, tests and documentation.
async def seed_build_workspace(webui, alice):
    await webui.run(alice, "printf 'alice' > identity")
    await webui.run(alice, BUILD_SOFTWARE)
    await webui.run(alice, "./build/check_arithmetic", exit_code=1)
    await webui.run(alice, FIX_SOFTWARE)
    await webui.run(alice, TEST_SOFTWARE)
    await webui.run(alice, CONFIGURE_DOCS)
    await webui.upload_docs(alice, "Arithmetic\n==========\n\nOriginal offline example.\n")
    await webui.run(alice, BUILD_DOCS)
    await webui.check_docs(alice, "Original offline example.")


# Seed Bob's workspace with an identity file and a timed-out command.
async def seed_timeout_workspace(webui, bob):
    await webui.run(bob, "test ! -e identity && printf 'bob' > identity")
    await webui.run(bob, "sleep 120", exit_code=None)


# After restart, each account must see only its own persisted workspace state.
async def reopen_workspaces(webui, alice, bob):
    await asyncio.gather(
        webui.run(alice, 'test "$(cat identity)" = alice && test -x build/check_arithmetic'
                  ' && test -f build/arithmetic.o'),
        webui.run(bob, 'test "$(cat identity)" = bob && test ! -e build && test ! -e html'),
        webui.request("POST", WORKSPACE + "/files/archive", bob, status=404,
                      json={"paths": ["html/index.html"]}),
    )
    await webui.check_docs(alice, "Original offline example.")
    await webui.run(alice, REBUILD_SOFTWARE)
    await webui.run(alice, TEST_SOFTWARE)
    await webui.upload_docs(alice, "Arithmetic\n==========\n\nRevised offline example.\n")
    await webui.run(alice, BUILD_DOCS)
    await webui.check_docs(alice, "Revised offline example.")


# Seed or verify the disposable Open WebUI instance for one deployment phase.
async def main(service, phase, saved_chat=None, palette="standard"):
    async with ClientSession(timeout=ClientTimeout(total=90), cookie_jar=DummyCookieJar()) as session:
        webui = WebUI(session, f"http://{service}:8080")
        if phase == "seed":
            accounts = await configure(webui, Path("/run/secrets/terminal-server-key").read_text().strip())
            await check_access(webui, accounts, palette=palette)
            await check_live_command_output(webui, accounts[0])
            await asyncio.gather(*(check_draft_directories(webui, account) for account in accounts[:2]))
            await check_picker_choices(webui, *accounts[:2])
            retained = await check_chat_directories(webui, *accounts[:2])
            alice, bob = accounts[:2]
            await asyncio.gather(seed_build_workspace(webui, alice), seed_timeout_workspace(webui, bob))
            print(json.dumps(retained))
        else:
            accounts = [
                await webui.request("POST", "/api/v1/auths/signin", json=credentials(name))
                for name in ("alice", "bob", "denied")
            ]
            await check_access(webui, accounts, palette=palette)
            await asyncio.gather(*(check_draft_directories(webui, account) for account in accounts[:2]))
            await reopen_workspaces(webui, *accounts[:2])
            alice = accounts[0]
            chat = f"{WORKSPACE}/chats/{saved_chat}"
            assert (await entries(webui, chat, alice, "/home/chat"))["marker.txt"] == "file"
            await webui.run(alice, 'test "$(cat /home/chat/marker.txt)" = retained', chat=saved_chat)
            assert await webui.request("DELETE", "/api/v1/chats/", alice)
            await webui.request("GET", chat + "/files/list", alice, status=403)
            assert (await entries(webui, WORKSPACE, alice))["shared-check"] == "directory"


# Standalone entry point: seed or verify against a running fixture.
if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
