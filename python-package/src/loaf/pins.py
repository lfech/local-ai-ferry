"""The image pins of the settings database against those that this release ships (CFG-1, GEN-6).

The first start fills the database with the pins of its release, and stored values always stay. After an upgrade a pin can
therefore still be an earlier release's default. A pin group is one value that is adopted or kept as a whole: a base image
with its digest, or the release of a package that a hash lock fixes. Two facts of the database tell the groups apart that
differ from the shipped value: those that the administrator chose, and those whose shipped value they kept. Every other
differing group is offered as a new pin. Pure functions, no Docker."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Mapping, Sequence

from . import assets, config, packagelocks, services, store

CHOSEN = store.PINS_CHOSEN
DECLINED = store.PINS_DECLINED
OFFERED, OWN, KEPT = "offered", "own", "kept"


@dataclass(frozen=True)
class Pin:
    """One pin group: the image row that shows it, the field of its tag or release, and the field of its digest."""
    image: str
    name: str
    field: str
    hash: str | None
    label: str

    @property
    def settings(self) -> tuple[str, ...]:
        return tuple(f"images.{field}" for field in (self.field, *((self.hash,) if self.hash else ())))


def _pins() -> tuple[Pin, ...]:
    found = []
    for image in services.IMAGES:
        if image.base:
            found.append(Pin(image.id, image.name, image.base, f"{image.base}_hash", "base"))
        if image.id == "swift":
            found.append(Pin(image.id, image.name, "vllm_image", "vllm_image_hash", "vLLM base"))
        found.extend(Pin(image.id, image.name, lock.field, None, lock.label)
                     for lock in packagelocks.LOCKS.values() if lock.field in image.versions)
    return tuple(found)


PINS = _pins()
PIN = {pin.field: pin for pin in PINS}
# The group of each setting of a pin, such as images.swift_image_hash for swift_image.
GROUP = {name: pin for pin in PINS for name in pin.settings}


# The pins that this release ships: the packaged seed only, as system.View.defaults; a project's luntu.ini does not count.
def shipped_texts(system: bool) -> dict[str, str]:
    return config.layer_texts(assets.config_dir(), system=system)


# The value of a group: the tag pinned by digest, the tag alone without a digest, or the release.
def value(pin: Pin, texts: Mapping[str, str]) -> str:
    tag = texts.get(f"images.{pin.field}", "")
    return config.image_reference(tag, texts.get(f"images.{pin.hash}", "")) if pin.hash else tag


def _load(facts: Mapping[str, str]) -> tuple[list[str], dict[str, str]]:
    """The two facts; a missing or unparsable one counts as empty."""
    try:
        chosen = json.loads(facts.get(CHOSEN) or "[]")
    except ValueError:
        chosen = []
    try:
        declined = json.loads(facts.get(DECLINED) or "{}")
    except ValueError:
        declined = {}
    chosen = [key for key in chosen if isinstance(key, str)] if isinstance(chosen, list) else []
    declined = {key: text for key, text in declined.items() if isinstance(text, str)} if isinstance(declined, dict) else {}
    return chosen, declined


def _dump(chosen: Sequence[str], declined: Mapping[str, str]) -> dict[str, str]:
    return {CHOSEN: json.dumps(sorted(set(chosen))), DECLINED: json.dumps(dict(sorted(declined.items())))}


def report(texts: Mapping[str, str], shipped: Mapping[str, str], facts: Mapping[str, str]) -> list[dict]:
    """Every group whose value in texts differs from the shipped one, with its state: offered, own or kept."""
    chosen, declined = _load(facts)
    entries = []
    for pin in PINS:
        if f"images.{pin.field}" not in shipped:
            continue
        current, new = value(pin, texts), value(pin, shipped)
        if current == new:
            continue
        state = OWN if pin.field in chosen else KEPT if declined.get(pin.field) == new else OFFERED
        entries.append({"image": pin.image, "name": pin.name, "field": pin.field, "label": pin.label,
                        "current": current, "shipped": new, "state": state})
    return entries


def offered(entries: Sequence[Mapping]) -> list[Mapping]:
    return [entry for entry in entries if entry["state"] == OFFERED]


# The settings that adopt every offered group: the tag and its digest together.
def adopt_changes(entries: Sequence[Mapping], shipped: Mapping[str, str]) -> dict[str, str]:
    return {name: shipped[name] for entry in offered(entries) for name in PIN[entry["field"]].settings if name in shipped}


def note(facts: Mapping[str, str], changes: Mapping[str, str], shipped: Mapping[str, str]) -> dict[str, str]:
    """The facts after a save that the administrator meant: a group set to its shipped value is neither chosen nor kept any
    more, a group set to another value is chosen. Empty when the changes touch no pin. Only the fields of a group that the
    changes name are compared, because a pin changes its tag and digest together."""
    touched = {GROUP[name].field: GROUP[name] for name in changes if name in GROUP}
    if not touched:
        return {}
    chosen, declined = _load(facts)
    for field, pin in touched.items():
        declined.pop(field, None)
        if all(changes[name] == shipped.get(name) for name in pin.settings if name in changes):
            chosen = [key for key in chosen if key != field]
        else:
            chosen.append(field)
    return _dump(chosen, declined)


# The facts after "Keep current": each offered group keeps its value until a release ships another one.
def keep(facts: Mapping[str, str], entries: Sequence[Mapping]) -> dict[str, str]:
    chosen, declined = _load(facts)
    declined.update({entry["field"]: entry["shipped"] for entry in offered(entries)})
    return _dump(chosen, declined)


# The minor version of Python that an official python: tag names, such as (3, 14); None for every other tag.
PYTHON_TAG = re.compile(r"^(?:docker\.io/)?(?:library/)?python:(\d+)\.(\d+)")


def _python(tag: str | None) -> tuple[int, int] | None:
    found = PYTHON_TAG.match(tag or "")
    return (int(found[1]), int(found[2])) if found else None


def python_problem(image: services.Image, settings: config.Settings,
                   shipped: Mapping[str, str]) -> tuple[str, bool] | None:
    """Why an image cannot or may not build on the Python of its base, and whether that refuses the build. The packaged hash
    locks hold wheels of one Python: that of the shipped python: tag of the same field. Other tags are not checked."""
    if image.id == "swift":
        # The cuda variant builds on the vLLM image, whose Python is unknown without pulling it.
        if services.base_field(image, settings) != "swift_image":
            return None
        field, strict = "swift_image", True
    elif image.id == "dataprep":
        # A re-locked release resolves on the actual base; only the shipped locks are for one Python.
        if any(getattr(settings, name) != shipped.get(f"images.{name}") for name in image.versions):
            return None
        field, strict = "dataprep_image", False
    else:
        return None
    tag, expected = getattr(settings, field), shipped.get(f"images.{field}")
    have, want = _python(tag), _python(expected)
    if have is None or want is None or have == want:
        return None
    wanted = f"CPython {want[0]}.{want[1]}"
    fix = f"Use the shipped pin on Luntu's Images page ({image.name} > Version > Use the version loaf ships)"
    if strict:
        return (f"The {image.name} cannot build on {tag} ([images] {field}): its packaged hash locks are {wanted} wheels, as "
                f"on the shipped {expected}. {fix}, then build again."), True
    return (f"Warning: {image.name} builds on {tag} ([images] {field}), but its packaged hash locks are for {wanted}, as on "
            f"the shipped {expected}. The build may fail. {fix}."), False
