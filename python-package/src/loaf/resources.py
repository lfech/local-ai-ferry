"""List and remove the Docker resources of one deployment: its containers, images, volumes and networks."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
import json
import shlex
import subprocess
from typing import Collection, Mapping, Sequence

from . import config, statusline, training, transfer


KINDS = ("containers", "images", "volumes", "networks")
SELECTABLE = ("all", *KINDS)
# Containers hold the networks, volumes and images, so they go first.
REMOVAL_ORDER = ("containers", "networks", "volumes", "images")
COLUMNS = {
    "containers": ("SERVICE", "STATE", "NAME"),
    "images": ("IMAGE", "SIZE", "CREATED", "ID"),
    "volumes": ("CONTENT", "DRIVER", "NAME"),
    "networks": ("PURPOSE", "INTERNAL", "NAME"),
}
VOLUME_CONTENT = {"models": "Ollama models", "chats": "Open WebUI accounts and chats"}
TERMINAL_VOLUME_CONTENT = "terminal user folders"
# The sessions of Luntu's sign-in gate, which no archive carries.
GATE_VOLUME = "research-ui-gate"
# The socket of the runner's Docker proxy, which no archive carries either.
# The volumes that hold only the sockets of the Docker proxies.
SOCKET_VOLUMES = {"luntu-runner-docker": "Job runner Docker access", "luntu-guard-docker": "Command guard Docker access",
                  "terminal-server-docker": "Terminal server Docker access"}
COMPOSE_SERVICE_LABEL = "com.docker.compose.service"
COMPOSE_NETWORK_LABEL = "com.docker.compose.network"
# Labels that the terminal provisioner sets on its own resources.
TERMINAL_CHAT_LABEL = "loaf.terminal.chat-id"
TERMINAL_HELPER_LABEL = "loaf.terminal.helper"
TERMINAL_CONNECTED_LABEL = "loaf.terminal.connected"
# The runner puts the deployment's namespace on every training and download worker it starts.
LUNTU_WORKER_LABEL = "loaf.luntu.namespace"
LUNTU_JOB_LABEL, LUNTU_TYPE_LABEL, LUNTU_PARKED_LABEL = "loaf.luntu.job", "loaf.luntu.type", "loaf.luntu.parked"


# A removable Docker object with its pre-rendered table row.
@dataclass(frozen=True)
class Resource:
    name: str
    row: tuple[str, ...]
    # A running Compose service container stops gracefully before removal.
    service_running: bool = False
    # Stable classification for callers that must protect terminal user data or reserved networks.
    purpose: str = ""


# Pluralize a counted noun.
def quantity(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


# Run a Docker query and return its stdout.
def docker_output(arguments: Sequence[str]) -> str:
    # Docker's own error messages reach the terminal.
    return subprocess.run(["docker", *arguments], check=True, stdout=subprocess.PIPE, text=True).stdout


# Inspect the given ids, tolerating objects that vanished since listing.
def inspect(kind: str, ids: set[str]) -> list[dict]:
    if not ids:
        return []

    # Objects removed since they were listed are missing from the output, so a nonzero exit is expected then.
    result = subprocess.run(["docker", kind, "inspect", *sorted(ids)], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True)

    return json.loads(result.stdout or "[]")


# Collect ids of containers or networks carrying any of the labels.
def labeled_ids(kind: str, labels: Sequence[str]) -> set[str]:
    listing = ["container", "ls", "--all"] if kind == "container" else ["network", "ls"]
    ids = set()

    for label in labels:
        ids.update(docker_output([*listing, "--quiet", "--no-trunc", "--filter", f"label={label}"]).split())

    return ids


# The labels that mark resources as belonging to this deployment.
def owner_labels(namespace: str) -> tuple[str, ...]:
    return (f"{transfer.COMPOSE_PROJECT_LABEL}={namespace}", f"{transfer.WORKSPACE_PROJECT_LABEL}={namespace}")


# The labels of Luntu's workers with their state. Empty when Docker does not answer: a stop must not fail for a note.
def luntu_workers(namespace: str) -> list[tuple[Mapping[str, str], str]]:
    try:
        found = inspect("container", labeled_ids("container", (f"{LUNTU_WORKER_LABEL}={namespace}",)))
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    return [(record["Config"]["Labels"] or {}, record["State"]["Status"]) for record in found]


def trainings_note(namespace: str, workers: Sequence[tuple[Mapping[str, str], str]], *, luntu: bool = True) -> str:
    """The trainings that outlive a stop of Luntu or its runner, by run; empty when there are none. Without luntu,
    Luntu keeps running and the next start of its job runner takes them over."""
    running, waiting = set(), set()
    for labels, state in workers:
        kind = labels.get(LUNTU_TYPE_LABEL, "")
        if labels.get(LUNTU_WORKER_LABEL) != namespace or not kind.startswith("train-"):
            continue
        name = f"{kind} {labels.get(LUNTU_JOB_LABEL, '')}".strip()
        if labels.get(LUNTU_PARKED_LABEL):
            waiting.add(name)
        elif state == "running":
            running.add(name)
    waiting -= running
    if not running and not waiting:
        return ""
    parts = [f"{quantity(len(names), noun)} ({', '.join(sorted(names))})" for names, noun in
             ((running, "running training"), (waiting, "waiting training")) if names]
    pronoun, stays = ("them", "stay") if len(running) + len(waiting) > 1 else ("it", "stays")
    taker, place = ("Luntu", "there") if luntu else ("the job runner", "in Luntu")
    return (f"{' and '.join(parts)} {stays}: the next start of {taker} takes {pronoun} over, "
            f"and you can cancel {pronoun} {place}.")


# Describe a container's state, adding health only while it runs.
def container_state(state: dict) -> str:
    text = f"exited ({state['ExitCode']})" if state["Status"] == "exited" else state["Status"]
    health = (state.get("Health") or {}).get("Status")

    return f"{text}, {health}" if health and state["Running"] else text


def containers(namespace: str) -> list[Resource]:
    """Compose service containers first, then the terminal provisioner's chat, draft and helper containers."""
    prefix = transfer.workspace_prefix(namespace)
    ids = labeled_ids("container", (*owner_labels(namespace), f"{TERMINAL_HELPER_LABEL}={namespace}",
                                       f"{LUNTU_WORKER_LABEL}={namespace}"))
    found = []

    for record in inspect("container", ids):
        name, labels, state = record["Name"].removeprefix("/"), record["Config"]["Labels"] or {}, record["State"]
        # Chat containers inherit the Compose labels of the provisioner's image, so its own labels decide first.
        terminal = labels.get(transfer.WORKSPACE_PROJECT_LABEL) == namespace or TERMINAL_HELPER_LABEL in labels
        service = (labels.get(COMPOSE_SERVICE_LABEL)
                   if not terminal and labels.get(transfer.COMPOSE_PROJECT_LABEL) == namespace else None)
        compose = service is not None
        if not compose:
            if labels.get(LUNTU_WORKER_LABEL) == namespace:
                found.append((True, name, Resource(name, ("luntu worker", container_state(state), name),
                                                   state["Running"], purpose="luntu-worker")))
                continue
            if not name.startswith(prefix):
                continue
            service = ("terminal helper" if TERMINAL_HELPER_LABEL in labels
                       else "terminal-chat" if TERMINAL_CHAT_LABEL in labels else "terminal-draft")
            purpose = "terminal"
        else:
            purpose = "compose"
        found.append((not compose, name, Resource(name, (service or "", container_state(state), name),
                                                  compose and state["Running"], purpose=purpose)))

    return [resource for *_, resource in sorted(found)]


# Every image that loaf builds for this deployment, the research workers included.
def image_names(namespace: str) -> tuple[str, ...]:
    return (*transfer.image_names(namespace, include_terminal=True, include_mcpo=True, include_web_search=True,
                                  include_insight=True),
            training.image_name(namespace), *(training.variant_image_name(namespace, variant) for variant in config.SWIFT_MODES),
            training.prepare_image_name(namespace))


# List the expected images of this deployment that are present locally.
def images(namespace: str) -> list[Resource]:
    expected = image_names(namespace)
    listed = {}

    for line in docker_output(["image", "ls", "--format", "{{json .}}"]).splitlines():
        record = json.loads(line)
        name = f"{record['Repository']}:{record['Tag']}"
        if name in expected:
            listed[name] = Resource(name, (name, record["Size"], record["CreatedSince"], record["ID"].removeprefix("sha256:")[:12]))

    return [listed[name] for name in expected if name in listed]


# List the expected volumes of this deployment, labeled by their content.
def volumes(namespace: str) -> list[Resource]:
    expected = {name: VOLUME_CONTENT[kind] for name, kind in transfer.volume_names(namespace).items()}
    expected[transfer.terminal_volume(namespace)] = TERMINAL_VOLUME_CONTENT
    expected[f"{namespace}-tools"] = "MCPO tools and state"
    for kind, keys in transfer.MANAGED_VOLUMES.items():
        for key in keys:
            expected[f"{namespace}-{key}"] = {
                "models-research": "Research models", "research-datasets": "Research datasets",
                "models-training": "Research training outputs", "luntu": "Luntu state"}.get(
                key, f"Insight data ({kind})")
    expected[f"{namespace}-{GATE_VOLUME}"] = "Luntu sign-ins"
    expected.update({f"{namespace}-{key}": content for key, content in SOCKET_VOLUMES.items()})
    listed = {}

    for line in docker_output(["volume", "ls", "--format", "{{json .}}"]).splitlines():
        record = json.loads(line)
        if record["Name"] in expected:
            listed[record["Name"]] = Resource(record["Name"], (expected[record["Name"]], record["Driver"], record["Name"]))

    return [listed[name] for name in expected if name in listed]


def networks(namespace: str) -> list[Resource]:
    """Compose networks first, then the terminal provisioner's workspace bridges and connected network."""
    prefix = transfer.workspace_prefix(namespace)
    found = []

    for record in inspect("network", labeled_ids("network", owner_labels(namespace))):
        name, labels = record["Name"], record["Labels"] or {}
        purpose = labels.get(COMPOSE_NETWORK_LABEL) if labels.get(transfer.COMPOSE_PROJECT_LABEL) == namespace else None
        compose = purpose is not None
        if not compose:
            if not name.startswith(prefix):
                continue
            if TERMINAL_CONNECTED_LABEL in labels:
                purpose = "terminal-host" if record["Internal"] else "terminal-connected"
            else:
                purpose = "terminal-workspace"
        found.append((not compose, name, Resource(name, (purpose or "", "yes" if record["Internal"] else "no", name),
                                                  purpose=purpose or "")))

    return [resource for *_, resource in sorted(found)]


COLLECTORS = {"containers": containers, "images": images, "volumes": volumes, "networks": networks}


def inventory(namespace: str, kinds: Sequence[str] = KINDS) -> dict[str, list[Resource]]:
    return {kind: COLLECTORS[kind](namespace) for kind in KINDS if kind in kinds}


def report(namespace: str, found: Mapping[str, Sequence[Resource]], *, title: str = "Docker resources of deployment") -> str:
    """Aligned tables of the found resources; the last column is never padded."""
    lines = [f"{title} {namespace}"]

    for kind, resources in found.items():
        lines.append("")
        if not resources:
            lines.append(f"{kind.capitalize()}: none")
            continue

        lines.append(f"{kind.capitalize()} ({len(resources)})")
        rows = [COLUMNS[kind], *(resource.row for resource in resources)]
        widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]) - 1)]
        for row in rows:
            lines.append("  " + "".join(f"{cell:<{width}}  " for cell, width in zip(row, widths)) + row[-1])

    return "\n".join(lines)


def plan(namespace: str, kinds: Sequence[str]) -> list[str]:
    """Describe a removal without Docker. Container and network names exist only at runtime (DCK-1)."""
    steps = {
        "containers": f"Stop the running services of deployment {namespace}, then remove all of its containers",
        "networks": "Remove its Compose networks and terminal workspace networks",
        "volumes": "Remove the volumes " + ", ".join(
            [*transfer.volume_names(namespace), transfer.terminal_volume(namespace), f"{namespace}-tools",
             *dict.fromkeys(f"{namespace}-{key}" for keys in transfer.MANAGED_VOLUMES.values() for key in keys),
             f"{namespace}-{GATE_VOLUME}", *(f"{namespace}-{key}" for key in SOCKET_VOLUMES)]),
        "images": "Remove the images " + ", ".join(image_names(namespace)),
    }
    check = [] if "containers" in kinds else [f"Require that deployment {namespace} has no containers"]

    return check + [steps[kind] for kind in REMOVAL_ORDER if kind in kinds]


# --- What docker prune and Luntu's cleanup remove ---
# Networks that serve jobs and chat containers which come and go.
RESERVED_NETWORKS = ("research-online", "terminal-connected", "terminal-host", "terminal-workspace")


# The stopped containers of the deployment's Compose services. Chat containers hold their users' files, so they stay.
def stopped_containers(namespace: str) -> list[Resource]:
    running = set(docker_output(["ps", "--format", "{{.Names}}"]).split())
    return [resource for resource in containers(namespace) if resource.purpose == "compose" and resource.name not in running]


# The deployment's networks without a container. gone names the containers that are removed first.
def unused_networks(namespace: str, gone: Collection[str] = ()) -> list[Resource]:
    return [resource for resource in networks(namespace) if resource.purpose not in RESERVED_NETWORKS
            and not set(docker_output(["ps", "--all", "--format", "{{.Names}}", "--filter",
                                       f"network={resource.name}"]).split()) - set(gone)]


# The untagged images that earlier builds of this deployment left.
def untagged_images(namespace: str) -> list[Resource]:
    listed = (json.loads(line) for line in docker_output([
        "image", "ls", "--format", "{{json .}}", "--filter", "dangling=true", "--filter",
        f"label={transfer.COMPOSE_PROJECT_LABEL}={namespace}"]).splitlines())
    return [Resource(record["ID"], ("untagged", record["Size"], record["CreatedSince"],
                                    record["ID"].removeprefix("sha256:")[:12])) for record in listed]


# What docker prune removes.
def leftovers(namespace: str) -> dict[str, list[Resource]]:
    stopped = stopped_containers(namespace)
    return {"containers": stopped, "images": untagged_images(namespace),
            "networks": unused_networks(namespace, [resource.name for resource in stopped])}


# Ollama's GPU kernel cache: the folder of the model volume that compose.yml names in CUDA_CACHE_PATH. It belongs to
# this host's GPU and driver, so no archive carries it (transfer.volume_sources), and docker prune --cache clears it.
KERNEL_CACHE = "/ollama/cache"


def kernel_cache(namespace: str) -> str | None:
    """Whether docker prune --cache can clear the GPU kernel cache: "idle", "running" while Ollama uses the model volume,
    or None without a model volume or Ollama image."""
    volume = f"{namespace}-models"
    if volume not in docker_output(["volume", "ls", "--quiet", "--filter", f"name={volume}"]).split() \
            or not docker_output(["image", "ls", "--quiet", transfer.image_names(namespace)[0]]).strip():
        return None
    return "running" if docker_output(["ps", "--quiet", "--filter", f"volume={volume}"]).strip() else "idle"


# Remove the listed leftovers. Docker keeps an image that a container or another image still needs, and says so.
def prune(namespace: str, found: Mapping[str, Sequence[Resource]], *, cache: bool, verbose: bool, status: statusline.Steps,
          kernel_cache: bool = False) -> None:
    for kind, noun in (("containers", "container"), ("networks", "network")):
        if names := [resource.name for resource in found[kind]]:
            status.run(f"Remove {quantity(len(names), noun)}", partial(run, [noun, "rm", *names], verbose=verbose))
    if found["images"]:
        status.run(f"Remove {quantity(len(found['images']), 'untagged image')}", lambda: run(
            ["image", "prune", "--force", "--filter", f"label={transfer.COMPOSE_PROJECT_LABEL}={namespace}"], verbose=verbose))
    if cache:
        status.run("Clean Docker's build cache", lambda: run(["builder", "prune", "--force"], verbose=verbose))
    if kernel_cache:
        # The transfer image's shell, offline and read-only but for the volume, as transfer's helpers run it.
        status.run("Clear Ollama's GPU kernel cache", lambda: run([
            *transfer.HELPER_RUN[1:], "--read-only", "--mount",
            f"type=volume,source={namespace}-models,target=/ollama,volume-nocopy",
            "--entrypoint", "rm", transfer.image_names(namespace)[0], "-rf", "--", KERNEL_CACHE], verbose=verbose))


# --- Single resources by name: docker rm NAME ---
# The named resources by kind, after every check that a removal of single resources needs.
def select(namespace: str, names: Sequence[str]) -> dict[str, list[Resource]]:
    found = inventory(namespace)
    chosen = {kind: [resource for resource in resources if resource.name in names] for kind, resources in found.items()}
    known = {resource.name for resources in chosen.values() for resource in resources}
    if unknown := [name for name in names if name not in known]:
        raise ValueError(f"Deployment {namespace} has no container, image, volume or network {unknown[0]}. "
                         "'loaf docker ps' lists the names.")
    protected = f"{namespace}-luntu"
    if protected in names:
        raise ValueError(f"{protected} holds the settings and secrets of the deployment. Only 'loaf docker rm volumes' or "
                         "'loaf docker rm all' removes it, with everything else.")
    removed = {resource.name for resource in chosen["containers"]}
    for kind, filtered in (("images", "ancestor"), ("volumes", "volume"), ("networks", "network")):
        for resource in chosen[kind]:
            lines = [line.split(maxsplit=1) for line in docker_output(
                ["ps", "--all", "--format", "{{.Names}} {{.Image}}", "--filter", f"{filtered}={resource.name}"]).splitlines()]
            # Removing a tag does not touch the containers of another tag of the same image.
            users = [name for name, image in lines if name not in removed and (kind != "images" or image == resource.name)]
            if users:
                raise ValueError(f"{resource.name} is in use by {', '.join(users[:3])}"
                                 + (f" and {len(users) - 3} more" if len(users) > 3 else "")
                                 + ". Stop the service or remove the container first.")
    return {kind: resources for kind, resources in chosen.items() if resources}


def data_warning(chosen: Mapping[str, Sequence[Resource]]) -> str:
    """What is lost for good with the chosen volumes and chat containers; empty when loaf can create everything again."""
    lost = [f"{resource.name} ({resource.row[0]})" for resource in chosen.get("volumes", ())]
    lost += [f"{resource.name} (what this chat installed or wrote outside its saved folder)"
             for resource in chosen.get("containers", ()) if resource.row[0] == "terminal-chat"]
    return f"This deletes: {', '.join(lost)}. It cannot be undone." if lost else ""


# Remove the resources that select() returned.
def remove_selected(chosen: Mapping[str, Sequence[Resource]], *, verbose: bool, status: statusline.Steps) -> int:
    for kind in REMOVAL_ORDER:
        if names := [resource.name for resource in chosen.get(kind, ())]:
            if running := [resource.name for resource in chosen[kind] if resource.service_running]:
                status.run(f"Stop {quantity(len(running), 'service container')}",
                           partial(run, ["container", "stop", *running], verbose=verbose))
            noun = kind.removesuffix("s")
            status.run(f"Remove {quantity(len(names), noun)}",
                       partial(run, [noun, "rm", *(("--force",) if kind == "containers" else ()), *names], verbose=verbose))
    return sum(map(len, chosen.values()))


# Run a Docker command quietly, echoing it when verbose.
def run(arguments: Sequence[str], *, verbose: bool) -> None:
    command = ["docker", *arguments]

    if verbose:
        print("+ " + shlex.join(command), flush=True)

    subprocess.run(command, check=True, stdout=subprocess.DEVNULL)


def remove(namespace: str, kinds: Sequence[str], *, verbose: bool, status: statusline.Steps) -> int:
    """Remove the selected kinds in dependency order and return the number of removed resources.

    Each kind is listed again right before its removal: stopping the terminal provisioner
    removes the containers of temporary chats and the networks of stopped workspaces.
    """
    removed = 0
    for kind in REMOVAL_ORDER:
        if kind not in kinds:
            continue
        if kind == "containers":
            # Services stop within their configured grace periods; the provisioner stops its workspaces.
            running = [resource.name for resource in containers(namespace) if resource.service_running]
            if running:
                status.run(f"Stop {quantity(len(running), 'service container')}",
                           partial(run, ["container", "stop", *running], verbose=verbose))

        resources = COLLECTORS[kind](namespace)
        if not resources:
            continue

        noun = kind.removesuffix("s")
        names = [resource.name for resource in resources]
        status.run(f"Remove {quantity(len(resources), noun)}",
                   partial(run, [noun, "rm", *(("--force",) if kind == "containers" else ()), *names], verbose=verbose))
        removed += len(resources)

    return removed
