# tests/test_proxypolicies.py - what the terminal server and the command guard may ask Docker for (SYS-6, Issue 32).
"""The two policies as tables: the calls that their clients make, and the ones that a taken-over client would try. No
Docker needed: a dictionary answers the proxy's own questions."""

import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import quote

from loaf import proxypolicies
from loaf.dockerproxy import LISTEN, Refused
from loaf.proxypolicies import GuardPolicy, TerminalPolicy
from tests import DATA

try:
    import yaml
except ImportError:
    yaml = None
try:  # The provisioner makes the bodies that the terminal policy must accept.
    from tests.test_terminal_server import ClientSession, load_component
except ImportError:
    ClientSession = None

NS, KEY, OWNER = "loaf-px", "a" * 64, "b" * 64
CHAT = f"{NS}-terminal-{KEY}"
ID, FOREIGN = "c" * 64, "d" * 64
IMAGE_ID, OTHER_ID = "sha256:" + "a" * 64, "sha256:" + "b" * 64
PROJECT_LABEL, SERVICE_LABEL = "com.docker.compose.project", "com.docker.compose.service"


def query(**values):
    return "?" + "&".join(f"{key}={quote(value if isinstance(value, str) else json.dumps(value))}" for key, value in values.items())


class Table(unittest.TestCase):
    docker: dict = {}
    policy = None

    def inspect(self, path):
        return copy.deepcopy(self.docker.get(path))

    def call(self, method, target, body=None, **options):
        self.policy.decide(method, f"/v1.45{target}", b"" if body is None else json.dumps(body).encode(), self.inspect, **options)

    def refused(self, method, target, body=None, status=403, **options):
        with self.assertRaises(Refused) as caught:
            self.call(method, target, body, **options)
        self.assertEqual(caught.exception.status, status, caught.exception.reason)
        return caught.exception.reason


@unittest.skipUnless(ClientSession, "Install aiohttp to load the provisioner.")
class TerminalPolicyTests(Table):
    @classmethod
    def setUpClass(cls):
        cls.module = load_component("provisioner")

    def setUp(self):
        self.policy = TerminalPolicy.from_env({
            "LOAF_NAMESPACE": NS, "LOAF_TERMINAL_IMAGE": "loaf/open-terminal:px", "LOAF_TERMINAL_CPUS": "2",
            "LOAF_TERMINAL_MEMORY_MIB": "2048", "LOAF_TERMINAL_APT_SOURCE_FILE": "/srv/apt.sources",
            "LOAF_TERMINAL_APT_REPOSITORY_DIR": "/srv/mirror"})
        self.settings = self.module.Policy(NS, 2, 2048, 4, 60, 60, "local", {})
        self.manager = self.module.Workspaces(self.settings, None, None, "provisioner", IMAGE_ID, None, repository="/srv/mirror")
        chat = {"Name": f"/{CHAT}", "Config": {"Labels": self.labels()}}
        server = {"Name": f"/{NS}-terminal-server-1", "Image": IMAGE_ID,
                  "Config": {"Labels": {PROJECT_LABEL: NS, SERVICE_LABEL: "terminal-server"}}}
        self.docker = {
            f"/images/{IMAGE_ID}/json": {"RepoTags": ["loaf/open-terminal:px"]}, f"/images/{OTHER_ID}/json": {"RepoTags": ["x:1"]},
            f"/containers/{ID}/json": chat, f"/containers/{CHAT}/json": chat, "/containers/provisioner/json": server,
            f"/containers/{FOREIGN}/json": {"Name": "/other", "Config": {"Labels": {PROJECT_LABEL: "loaf"}}},
            f"/networks/{CHAT}": {"Name": CHAT, "Labels": self.settings.labels(KEY)},
            "/networks/bridge": {"Name": "bridge", "Labels": {}}}

    def labels(self):
        return self.settings.container_labels(KEY, OWNER, "chat", "revision")

    def chat(self, **settings):
        return self.manager.container_spec(CHAT, self.labels(), "credential", OWNER, "chat", **settings)

    def create(self, body, name=CHAT):
        self.call("POST", "/containers/create" + (query(name=name) if name else ""), body)

    def test_the_provisioners_calls_are_allowed(self):
        self.create(self.chat())
        self.create(self.chat(account="alice"))
        helper = {"Image": IMAGE_ID, "User": "0:0", "Labels": {self.module.HELPER: NS}, "Entrypoint": ["ls"], "Cmd": [],
                  "Healthcheck": {"Test": ["NONE"]}, "HostConfig": {
                      "NetworkMode": "none", "CapDrop": ["ALL"], "CapAdd": ["DAC_OVERRIDE", "FOWNER"],
                      "SecurityOpt": ["no-new-privileges:true"], "PidsLimit": 16,
                      "Mounts": [{"Type": "volume", "Source": f"{NS}-terminals", "Target": "/users"}],
                      "LogConfig": {"Type": "local", "Config": {"max-size": "1m"}}}}
        self.create(helper, name="")
        self.create(helper, name=f"{NS}-terminal-{OWNER}-folder")
        for method, target, body in (
                ("GET", "/version", None), ("GET", "/networks", None),
                ("GET", "/containers/json" + query(all="true", filters={"label": [f"{self.module.PROJECT}={NS}"]}), None),
                ("GET", f"/containers/{ID}/json", None), ("GET", "/containers/provisioner/json", None),
                ("GET", f"/containers/{ID}/top", None), ("POST", f"/containers/{ID}/start", None),
                ("POST", f"/containers/{ID}/stop?t=5", None), ("DELETE", f"/containers/{ID}?force=true", None),
                ("POST", f"/networks/{CHAT}/connect", {"Container": "provisioner"}),
                ("POST", f"/networks/{CHAT}/disconnect", {"Container": ID, "Force": True}),
                ("DELETE", f"/networks/{CHAT}", None),
                ("POST", "/networks/create", {"Name": CHAT, "Driver": "bridge", "Internal": True, "EnableIPv6": False,
                                              "Options": {self.module.GATEWAY: "isolated"}, "Labels": self.settings.labels(KEY),
                                              "IPAM": {"Config": [{"Subnet": "198.19.0.0/29", "Gateway": "198.19.0.1"}]}}),
                ("POST", "/volumes/create", {"Name": f"{NS}-terminals", "Labels": self.settings.users_labels, "Driver": "local",
                                             "DriverOpts": {}})):
            with self.subTest(method=method, target=target):
                self.call(method, target, body)
        # The provisioner asks for a workspace that does not exist yet and expects Docker's 404.
        self.refused("GET", f"/containers/{NS}-terminal-{'e' * 64}/json", status=404)

    def test_other_bodies_are_refused(self):
        cases = {
            "privileged": lambda b, h: h.update(Privileged=True), "host network": lambda b, h: h.update(NetworkMode="host"),
            "another workspace's network": lambda b, h: h.update(NetworkMode=f"{NS}-terminal-{OWNER}"),
            "host pid": lambda b, h: h.update(PidMode="host"), "devices": lambda b, h: h.update(Devices=[{"PathOnHost": "/dev/sda"}]),
            "SYS_ADMIN": lambda b, h: h["CapAdd"].append("SYS_ADMIN"), "unconfined": lambda b, h: h.update(SecurityOpt=["seccomp=unconfined"]),
            "all capabilities": lambda b, h: h.update(CapDrop=[]), "binds": lambda b, h: h.update(Binds=["/:/h"]),
            "host root": lambda b, h: h["Mounts"].append({"Type": "bind", "Source": "/", "Target": "/h", "ReadOnly": True}),
            "socket": lambda b, h: h["Mounts"].append({"Type": "bind", "Source": "/var/run/docker.sock", "Target": "/s", "ReadOnly": True}),
            "writable mirror": lambda b, h: h["Mounts"][-1].update(ReadOnly=False),
            "mirror elsewhere": lambda b, h: h["Mounts"][-1].update(Source="/srv"),
            "every account's folder": lambda b, h: h["Mounts"][0].pop("VolumeOptions"),
            "another account's folder": lambda b, h: h["Mounts"][0].update(VolumeOptions={"Subpath": KEY}),
            "another volume": lambda b, h: h["Mounts"][0].update(Source=f"{NS}-luntu"),
            "no memory limit": lambda b, h: h.pop("Memory"), "more memory": lambda b, h: h.update(Memory=1 << 40),
            "more processes": lambda b, h: h.update(PidsLimit=100000), "sysctl": lambda b, h: h.update(Sysctls={"kernel.shmmax": "1"}),
            "syslog": lambda b, h: h.update(LogConfig={"Type": "syslog"}),
            "syslog in lower case": lambda b, h: h.update(LogConfig={"Type": "local", "type": "syslog"}),
            "foreign image": lambda b, h: b.update(Image=OTHER_ID), "image by name": lambda b, h: b.update(Image="alpine"),
            "labels of the server": lambda b, h: b["Labels"].update({PROJECT_LABEL: NS, SERVICE_LABEL: "terminal-server"}),
            "another deployment": lambda b, h: b["Labels"].update({self.module.PROJECT: "loaf"})}
        for case, change in cases.items():
            body = copy.deepcopy(self.chat())
            change(body, body["HostConfig"])
            with self.subTest(case=case), self.assertRaises(Refused):
                self.create(body)
        with self.assertRaises(Refused):
            self.create(self.chat(), name=f"{NS}-luntu-guard-1")

    def test_foreign_resources_and_other_calls_are_refused(self):
        for method, target, body in (
                ("POST", f"/containers/{FOREIGN}/stop", None), ("DELETE", f"/containers/{FOREIGN}", None),
                ("GET", f"/containers/{FOREIGN}/json", None), ("DELETE", "/containers/provisioner", None),
                ("POST", "/networks/bridge/connect", {"Container": ID}), ("DELETE", "/networks/bridge", None),
                ("POST", f"/networks/{CHAT}/connect", {"Container": FOREIGN}),
                ("POST", f"/networks/{CHAT}/connect", {"Container": ID, "EndpointConfig": {}}),
                ("POST", f"/containers/{ID}/exec", {"Cmd": ["id"]}), ("GET", f"/containers/{ID}/archive?path=/", None),
                ("GET", "/containers/json?all=true", None), ("POST", "/images/create?fromImage=x", None), ("GET", "/info", None),
                ("POST", "/volumes/create", {"Name": f"{NS}-terminals", "Labels": self.settings.users_labels, "Driver": "local",
                                             "DriverOpts": {"type": "none", "o": "bind", "device": "/"}})):
            with self.subTest(method=method, target=target):
                self.refused(method, target, body)
        # Only the access bridge may have a route out.
        self.refused("POST", "/networks/create", {
            "Name": CHAT, "Driver": "bridge", "Internal": False, "EnableIPv6": False, "Options": {},
            "Labels": self.settings.labels(KEY), "IPAM": {"Config": []}})


class GuardPolicyTests(Table):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="guard-policy-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.root)
        for name in ("project/config", "project/python-package", "project/data/state", "project/data/.venv", "backups", "sources", "outside"):
            (cls.root / name).mkdir(parents=True)
        (cls.root / "project/escape").symlink_to(cls.root / "outside")
        (cls.root / "project/inside").symlink_to(cls.root / "project/config")
        (cls.root / "backups/code").symlink_to(cls.root / "project/python-package")

    def setUp(self):
        self.policy = GuardPolicy.from_env({
            "LOAF_NAMESPACE": NS, "LOAF_GUARD_PROJECT": f"{self.root}/project", "LOAF_GUARD_CONFIG": f"{self.root}/project/config",
            "LOAF_GUARD_STATE": f"{self.root}/project/data/state", "LOAF_GUARD_BACKUPS": f"{self.root}/backups", "LOAF_GUARD_SOURCES": f"{self.root}/sources"})
        own = {"Config": {"Labels": {PROJECT_LABEL: NS}, "Image": "loaf/luntu:px"}}
        other = {"Config": {"Labels": {PROJECT_LABEL: "loaf"}, "Image": "loaf/luntu:latest"}}
        self.docker = {
            f"/containers/{ID}/json": own, f"/containers/{FOREIGN}/json": other,
            f"/containers/{KEY}/json": {"Config": {"Labels": {}, "Image": "loaf/swift:px"}},
            f"/exec/{ID}/json": {"ContainerID": ID}, f"/exec/{FOREIGN}/json": {"ContainerID": FOREIGN},
            f"/networks/{NS}_web": {"Name": f"{NS}_web", "Labels": {PROJECT_LABEL: NS}},
            "/networks/bridge": {"Name": "bridge", "Labels": {}},
            f"/images/{IMAGE_ID}/json": {"RepoTags": ["loaf/swift:px"]}, f"/images/{OTHER_ID}/json": {"RepoTags": ["alpine:3"]}}

    # A body as docker compose sends it.
    def service(self, **host):
        return {"Image": "loaf/open-webui:px", "Labels": {PROJECT_LABEL: NS, SERVICE_LABEL: "open-webui"}, "Env": ["A=b"],
                "HostConfig": {"NetworkMode": f"{NS}_inference", "Binds": [], "RestartPolicy": {"Name": "unless-stopped"},
                               "Mounts": [{"Type": "volume", "Source": f"{NS}-chats", "Target": "/data"}],
                               "PortBindings": {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "3000"}]},
                               "Privileged": False, "PidMode": "", "MaskedPaths": None, **host},
                "NetworkingConfig": {"EndpointsConfig": {f"{NS}_inference": {}}}}

    def bind(self, source, **values):
        return {"Type": "bind", "Source": str(source), "Target": "/x", **values}

    def test_the_guards_calls_are_allowed(self):
        gpu = {"Driver": "nvidia", "Count": -1, "Capabilities": [["gpu"]], "Options": {}}
        for host in ({}, {"DeviceRequests": [gpu]}, {"Mounts": [self.bind(self.root / "backups")]},
                     {"Mounts": [self.bind(self.root / "project/inside")]}, {"Binds": [f"{self.root}/sources:/sources:ro"]},
                     {"Binds": [f"{NS}-models:/m"]}, {"NetworkMode": "none", "CapDrop": ["ALL"], "CapAdd": ["CHOWN", "DAC_OVERRIDE"]},
                     # training.remove_download: the guard deletes a Luntu dataset download in hub/ (no wider policy).
                     {"Binds": [f"{NS}-research-datasets:/datasets"], "NetworkMode": "none", "CapDrop": ["ALL"],
                      "CapAdd": ["DAC_OVERRIDE"], "ReadonlyRootfs": True},
                     {"Devices": [{"PathOnHost": "/dev/dxg", "PathInContainer": "/dev/dxg", "CgroupPermissions": "rwm"}]}):
            with self.subTest(host=host):
                self.call("POST", "/containers/create?name=x", self.service(**host))
        for method, target, body, options in (
                ("HEAD", "/_ping", None, {}), ("GET", "/info", None, {}), ("GET", "/containers/json?all=1", None, {}),
                ("POST", f"/containers/{ID}/start", None, {}), ("DELETE", f"/containers/{KEY}?force=1", None, {}),
                ("POST", f"/containers/{ID}/exec", {"Cmd": ["id"], "Privileged": False}, {}),
                ("POST", f"/exec/{ID}/start", {"Detach": False}, {"upgrade": True}),
                ("POST", f"/containers/{ID}/attach?stream=1", None, {"upgrade": True}),
                ("POST", "/grpc", None, {"upgrade": True}), ("POST", "/session", None, {"upgrade": True}),
                ("POST", "/networks/create", {"Name": f"{NS}_web", "Labels": {PROJECT_LABEL: NS}, "Driver": "bridge",
                                              "Options": None, "Internal": True}, {}),
                ("POST", f"/networks/{NS}_web/connect", {"Container": ID}, {}), ("DELETE", f"/networks/{NS}_web", None, {}),
                ("POST", "/volumes/create", {"Name": f"{NS}-models", "Labels": {PROJECT_LABEL: NS}, "Driver": "local"}, {}),
                ("DELETE", f"/volumes/{NS}-models", None, {}), ("GET", "/images/get?names=loaf%2Fluntu%3Apx", None, {}),
                ("POST", "/images/loaf/swift-cpu:px/tag?repo=loaf%2Fswift&tag=px", None, {}),
                ("POST", f"/images/create?fromImage=alpine%2Fgit&tag=sha256%3A{'ab' * 32}", None, {}),
                ("DELETE", "/images/loaf/swift:px", None, {})):
            with self.subTest(method=method, target=target):
                self.call(method, target, body, **options)
        self.assertTrue(self.policy.uploads("POST", "/v1.45/images/load?quiet=1"))
        self.assertFalse(self.policy.uploads("POST", "/v1.45/build"))

    def test_a_container_that_reaches_the_host_is_refused(self):
        for host in ({"Privileged": True}, {"PidMode": "host"}, {"IpcMode": "host"}, {"UsernsMode": "host"}, {"UTSMode": "host"},
                     {"CgroupnsMode": "host"}, {"NetworkMode": "host"}, {"NetworkMode": f"container:{ID}"}, {"VolumesFrom": [ID]},
                     {"NetworkMode": "loaf_web"}, {"CapAdd": ["SYS_ADMIN"]}, {"CapAdd": ["CAP_SYS_PTRACE"]},
                     {"SecurityOpt": ["apparmor=unconfined"]}, {"Runtime": "other"}, {"CgroupParent": "/"}, {"MaskedPaths": []},
                     {"Devices": [{"PathOnHost": "/dev/sda"}]}, {"DeviceCgroupRules": ["a *:* rwm"]},
                     {"DeviceRequests": [{"Driver": "cdi", "Capabilities": [["gpu"]]}]}, {"privileged": True},
                     {"Sysctls": {"kernel.core_pattern": "|/x"}}, {"LogConfig": {"Type": "syslog"}},
                     {"Binds": ["/:/host"]}, {"Binds": ["/etc:/e:ro"]}, {"Binds": ["loaf-chats:/c"]}, {"Binds": ["/a:/b:rshared"]},
                     {"Mounts": [self.bind("/var/run/docker.sock")]}, {"Mounts": [self.bind("/run/docker.sock")]},
                     {"Mounts": [self.bind("/var/run")]}, {"Mounts": [self.bind(self.root)]},
                     {"Mounts": [self.bind(self.root / "project/../outside")]}, {"Mounts": [self.bind(self.root / "project/escape")]},
                     {"Mounts": [self.bind(self.root / "project/missing")]}, {"Mounts": [self.bind(f"{self.root}/project-other")]},
                     {"Mounts": [self.bind(self.root / "backups", BindOptions={"Propagation": "rshared"})]},
                     {"Mounts": [{"Type": "volume", "Source": f"{NS}-chats", "Target": "/x", "VolumeOptions": {
                         "DriverConfig": {"Name": "local", "Options": {"device": "/"}}}}]},
                     {"Mounts": [{"Type": "volume", "Source": f"{NS}-chats", "Target": "/x", "VolumeOptions": {"Subpath": "../x"}}]},
                     {"Mounts": [{"Type": "image", "Source": "x", "Target": "/x"}]}):
            with self.subTest(host=host):
                self.refused("POST", "/containers/create?name=x", self.service(**host))
        for change in ({"Image": "alpine:3"}, {"Image": OTHER_ID}, {"Image": "loaf/luntu:latest"}, {"MacAddress": "x"},
                       {"Labels": {PROJECT_LABEL: "loaf"}}, {"NetworkingConfig": {"EndpointsConfig": {"host": {}}}}):
            with self.subTest(change=change):
                self.refused("POST", "/containers/create?name=x", {**self.service(), **change})

    # The code that the owner runs is read-only for every container, by its own path, a parent or a link.
    def test_the_project_is_writable_only_in_the_folders_of_the_guard(self):
        for folder in ("project", "project/python-package", "project/data", "project/data/.venv", "backups/code", "sources"):
            path = self.root / folder
            with self.subTest(folder=folder):
                self.refused("POST", "/containers/create?name=x", self.service(Mounts=[self.bind(path)]))
                self.refused("POST", "/containers/create?name=x", self.service(Binds=[f"{path}:/x"]))
                self.refused("POST", "/containers/create?name=x", self.service(Binds=[f"{path}:/x:rw"]))
                self.call("POST", "/containers/create?name=x", self.service(Mounts=[self.bind(path, ReadOnly=True)]))
                self.call("POST", "/containers/create?name=x", self.service(Binds=[f"{path}:/x:ro"]))
        for folder in ("project/config", "project/data/state", "backups"):
            with self.subTest(folder=folder):
                self.call("POST", "/containers/create?name=x", self.service(Mounts=[self.bind(self.root / folder)]))

    def test_other_deployments_are_refused(self):
        for method, target, body, options in (
                ("POST", f"/containers/{FOREIGN}/stop", None, {}), ("DELETE", f"/containers/{FOREIGN}", None, {}),
                ("GET", f"/containers/{FOREIGN}/logs", None, {}), ("POST", f"/containers/{FOREIGN}/exec", {"Cmd": ["id"]}, {}),
                ("POST", f"/exec/{FOREIGN}/start", {}, {"upgrade": True}), ("DELETE", "/networks/bridge", None, {}),
                ("POST", f"/networks/{NS}_web/connect", {"Container": FOREIGN}, {}), ("DELETE", "/volumes/loaf-chats", None, {}),
                ("DELETE", "/images/loaf/luntu:latest", None, {}), ("GET", "/images/get?names=alpine", None, {}),
                ("POST", "/images/loaf/swift-cpu:px/tag?repo=loaf%2Fluntu&tag=px", None, {}),
                ("POST", "/images/alpine/tag?repo=loaf%2Fswift&tag=px", None, {}), ("POST", "/images/loaf/swift-cpu:px/tag?repo=loaf%2Fswift&tag=latest", None, {}),
                ("POST", "/images/create?fromImage=loaf%2Fluntu&tag=latest", None, {}), ("POST", "/images/create?fromImage=alpine", None, {}),
                ("POST", f"/images/create?fromSrc=-&repo=loaf%2Fluntu&tag=sha256%3A{'ab' * 32}", None, {}),
                ("GET", "/images/get", None, {}), ("POST", "/images/prune", None, {}),
                ("POST", f"/containers/{ID}/exec", {"Cmd": ["id"], "Privileged": True}, {}),
                ("POST", f"/containers/{ID}/exec", {"Cmd": ["id"], "privileged": True}, {}),
                ("PUT", f"/containers/{ID}/archive?path=/", None, {}), ("POST", f"/containers/{ID}/update", {"Memory": 0}, {}),
                ("POST", "/build", None, {}), ("POST", "/plugins/pull?remote=x", None, {}), ("POST", "/swarm/init", {}, {}),
                ("POST", "/containers/prune", None, {}), ("POST", "/volumes/prune", None, {}),
                ("POST", f"/containers/{ID}/start", None, {"upgrade": True}),
                ("POST", "/networks/create", {"Name": f"{NS}_web", "Labels": {PROJECT_LABEL: NS}, "Driver": "macvlan"}, {}),
                ("POST", "/networks/create", {"Name": "loaf_web", "Labels": {PROJECT_LABEL: NS}}, {}),
                ("POST", "/volumes/create", {"Name": f"{NS}-chats", "Labels": {PROJECT_LABEL: NS}, "Driver": "local",
                                             "DriverOpts": {"type": "none", "o": "bind", "device": "/"}}, {})):
            with self.subTest(method=method, target=target, body=body):
                self.refused(method, target, body, **options)

    def proxy(self, client="runner", volume="luntu-runner-docker", env=(), **host):
        return {"Image": "loaf/luntu:px", "User": "0:1000", "Cmd": ["python3", "-m", "loaf.dockerproxy", "--client", client],
                "WorkingDir": "/opt/loaf", "Healthcheck": {"Test": ["CMD", "python3", "-m", "loaf.dockerproxy", "--ping"]},
                "Labels": {PROJECT_LABEL: NS}, "Env": [f"LOAF_NAMESPACE={NS}", f"LOAF_DOCKER_PROXY_SOCKET={LISTEN}", *env],
                "HostConfig": {"NetworkMode": "none", "ReadonlyRootfs": True, "CapDrop": ["ALL"],
                               "SecurityOpt": ["no-new-privileges:true"], "Binds": ["/var/run/docker.sock:/var/run/docker.sock:rw"],
                               "Mounts": [{"Type": "volume", "Source": f"{NS}-{volume}", "Target": os.path.dirname(LISTEN)}], **host}}

    def test_the_socket_goes_only_to_the_two_proxies_of_the_model(self):
        self.call("POST", "/containers/create", self.proxy())
        limits = ("LOAF_TERMINAL_CPUS=2", "LOAF_TERMINAL_MEMORY_MIB=2048")
        self.call("POST", "/containers/create", self.proxy("terminal", "terminal-server-docker",
                                                           ("LOAF_TERMINAL_IMAGE=loaf/open-terminal:px", *limits)))
        base = self.proxy()
        cases = {
            "the guard's own proxy": self.proxy("guard", "luntu-guard-docker"), "another command": {**base, "Cmd": ["sh"]},
            "an entrypoint": {**base, "Entrypoint": ["sh"]}, "the socket volume of another client": self.proxy(volume="luntu-guard-docker"),
            "another image": {**base, "Image": "loaf/open-webui:px"}, "root group": {**base, "User": "0:0"},
            "a network": self.proxy(NetworkMode=f"{NS}_web"), "a capability": self.proxy(CapAdd=["CHOWN"]),
            "a namespace": self.proxy(env=("LOAF_NAMESPACE=loaf",)), "a worker image": self.proxy(env=("LOAF_LUNTU_WORKER_IMAGE=loaf/luntu:px",)),
            "a volume": self.proxy(env=(f"LOAF_LUNTU_MODELS_VOLUME={NS}-luntu",)), "python": self.proxy(env=("PYTHONPATH=/x",)),
            "the scripts": self.proxy(env=("LOAF_LUNTU_WORKERS_DIR=/tmp",)), "sources": self.proxy(env=("LOAF_LUNTU_SOURCES_HOST=/etc",)),
            "another mount": self.proxy(Mounts=[{"Type": "volume", "Source": f"{NS}-models", "Target": "/opt/loaf"}]),
            "an APT folder outside": self.proxy("terminal", "terminal-server-docker", (*limits, "LOAF_TERMINAL_APT_REPOSITORY_DIR=/etc")),
            "a folder with other modules": {**base, "WorkingDir": "/run/docker-proxy"}, "no folder": {**base, "WorkingDir": ""},
            "a health check": {**base, "Healthcheck": {"Test": ["CMD", "sh"]}}, "a volume over the code": {**base, "Volumes": {"/opt/loaf": {}}},
            "a terminal": {**base, "OpenStdin": True}, "another group": self.proxy(GroupAdd=["0"]),
            "no worker memory limit": self.proxy(env=("LOAF_LUNTU_WORKER_MEMORY=0",)),
            "no worker CPU limit": self.proxy(env=("LOAF_LUNTU_WORKER_CPUS=0",)),
            "no chat limit": self.proxy("terminal", "terminal-server-docker", (limits[0], "LOAF_TERMINAL_MEMORY_MIB=0"))}
        for case, body in cases.items():
            with self.subTest(case=case):
                self.refused("POST", "/containers/create", body)

    # A command inside a proxy would have the host's socket.
    def test_nothing_gets_into_a_socket_proxy(self):
        labels = {PROJECT_LABEL: NS}
        for case, info in {
                "by its service": {"Config": {"Labels": {**labels, SERVICE_LABEL: "luntu-runner-proxy"}}},
                "by its bind": {"Config": {"Labels": labels}, "HostConfig": {"Binds": ["/var/run/docker.sock:/s:ro"]}},
                "by its mount": {"Config": {"Labels": labels}, "Mounts": [{"Source": "/run/docker.sock"}]}}.items():
            self.docker[f"/containers/{ID}/json"] = info
            for target, body, options in (
                    (f"/containers/{ID}/exec", {"Cmd": ["id"]}, {}), (f"/exec/{ID}/start", {}, {"upgrade": True}),
                    (f"/containers/{ID}/attach?stdin=1", None, {"upgrade": True}),
                    (f"/networks/{NS}_web/connect", {"Container": ID}, {})):
                with self.subTest(case=case, target=target):
                    self.assertIn("socket proxy", self.refused("POST", target, body, **options))
            self.call("POST", f"/containers/{ID}/stop")
            # Compose renames the container that it replaces.
            self.call("POST", f"/containers/{ID}/rename?name=x")

    # Docker ignores the case of a key and takes the last one: neither a second spelling nor a wrong one passes.
    def test_other_spellings_of_a_key_are_refused(self):
        own = {"Type": "volume", "Source": f"{NS}-chats", "Target": "/x"}
        gpu = {"Driver": "nvidia", "Capabilities": [["gpu"]]}
        for host in ({"Mounts": [{"Type": "tmpfs", "Target": "/x", "type": "bind", "source": "/"}]},
                     {"Mounts": [{**own, "\u017fource": "loaf-chats"}]}, {"Mounts": [{**own, "volumeoptions": {"DriverConfig": {}}}]},
                     {"Mounts": [{**own, "VolumeOptions": {"driverConfig": {"Name": "x"}}}]},
                     {"Mounts": [self.bind(self.root / "backups", BindOptions={"propagation": "rshared"})]},
                     {"Devices": [{"PathOnHost": "/dev/dri", "pathOnHost": "/dev/sda"}]},
                     {"DeviceRequests": [{**gpu, "driver": "cdi"}]}, {"DeviceRequests": [{"driver": "cdi", "Capabilities": [["gpu"]]}]},
                     {"LogConfig": {"Type": "local", "type": "syslog"}}, {"LogConfig": {"type": "syslog"}}):
            with self.subTest(host=host):
                self.refused("POST", "/containers/create?name=x", self.service(**host))
        for config in ({"EndpointsConfig": {}, "endpointsConfig": {"loaf_web": {}}}, {"endpointsConfig": {"loaf_web": {}}}):
            with self.subTest(config=config):
                self.refused("POST", "/containers/create?name=x", {**self.service(), "NetworkingConfig": config})
        for body in ({"Container": ID, "container": FOREIGN}, {"Container": ID, "endpoint": {}}):
            with self.subTest(body=body):
                self.refused("POST", f"/networks/{NS}_web/connect", body)

    def test_folders_must_be_plain_paths(self):
        for folder in ("relative", "/", "/srv/../etc"):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                GuardPolicy.from_env({"LOAF_NAMESPACE": NS, "LOAF_GUARD_PROJECT": folder})

    @unittest.skipIf(yaml is None, "Install PyYAML to check the Compose model.")
    def test_the_names_are_those_of_the_compose_model(self):
        from tests.test_dockerproxy import compose

        volumes, networks = {"terminals"}, {"default"}
        for path in DATA.glob("compose*.yml"):
            model = compose(path)
            # Every volume has a name of its own, after the namespace.
            volumes |= {volume["name"].rpartition("${LOAF_NAMESPACE:-}-")[2] for volume in (model.get("volumes") or {}).values()}
            networks |= set(model.get("networks") or {})
        self.assertEqual(set(proxypolicies.VOLUMES), volumes)
        # loaf creates the online network itself (training.ensure_online_network).
        self.assertEqual(set(proxypolicies.NETWORKS), networks | {"research-online"})


if __name__ == "__main__":
    unittest.main()
