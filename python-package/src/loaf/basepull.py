"""Pull the pinned base images of a build through the Docker daemon.

BuildKit asks the client for a registry's sign-in token. Luntu's command guard is that client and has no route out, so
its builds cannot fetch a base image. The daemon can: it pulls the bases first, and the build finds them on the host."""

from collections.abc import Callable, Mapping
import re
import shlex
import subprocess

VARIABLE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
SOURCE = re.compile(r"(?:^|[\s,])(?:--)?from=([^\s,]+)")


def _instructions(text: str) -> list[tuple[str, str]]:
    joined, line = [], ""
    for part in text.splitlines():
        if part.lstrip().startswith("#") or not part.strip():
            continue
        line += part.rstrip()
        if line.endswith("\\"):
            line = line[:-1] + " "
            continue
        word, _, rest = line.strip().partition(" ")
        joined.append((word.upper(), rest.strip()))
        line = ""
    return joined


def bases(dockerfile: str, target: str | None = None, args: Mapping[str, str] | None = None) -> list[str]:
    """The images that the target of a Dockerfile, by default its last stage, builds from, and only those."""
    values: dict[str, str] = {}
    stages: list[tuple[str, str, set[str]]] = []

    def expand(text: str) -> str:
        return VARIABLE.sub(lambda match: values.get(match[1] or match[2], ""), text)

    for word, rest in _instructions(dockerfile):
        if word == "ARG" and not stages:
            for item in shlex.split(rest):
                name, _, default = item.partition("=")
                values[name] = (args or {}).get(name) or expand(default)
        elif word == "FROM":
            words = [item for item in expand(rest).split() if not item.startswith("--")]
            name = words[2].lower() if len(words) == 3 else str(len(stages))
            stages.append((name, words[0], set()))
        elif word in ("COPY", "RUN") and stages:
            stages[-1][2].update(SOURCE.findall(rest if word == "COPY" else " ".join(
                item for item in rest.split() if item.startswith("--mount="))))
    named = {name: (parent, sources) for name, parent, sources in stages}
    found: dict[str, None] = {}
    waiting, seen = [(target or stages[-1][0]).lower()], set()
    while waiting:
        name = waiting.pop()
        if name in seen:
            continue
        seen.add(name)
        if name in named:
            parent, sources = named[name]
            if parent.lower() in named:
                waiting.append(parent.lower())
            elif parent != "scratch":
                found[parent] = None
            # A source that is no stage is an extra build context of loaf.
            waiting.extend(source.lower() for source in sources)
    return list(found)


def present(reference: str) -> bool:
    return subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", reference], capture_output=True,
                          check=False).returncode == 0


def pull(references: list[str], run: Callable[[list[str]], object], present: Callable[[str], bool]) -> None:
    """Pull what is missing. Only a digest names the same image for ever, so nothing else is pulled."""
    for reference in dict.fromkeys(references):
        if "@sha256:" in reference and not present(reference):
            run(["docker", "pull", reference])
