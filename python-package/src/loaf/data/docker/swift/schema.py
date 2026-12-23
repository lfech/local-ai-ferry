"""Dump the argument schema of the pinned MS-SWIFT `pt`, `sft` and `rlhf` commands as JSON on standard output.

usage: schema.py

Luntu's runner runs this script in a network-less worker and builds the advanced settings form from the result: one entry
per dataclass field with its name, simplified type, default, choices, help text and the dataclass that declares it, and
the versions of the optional packages that recipes need (`packages`, None when absent). Only the dataclass fields are
read; no argument is parsed and nothing is written.
"""

import ast
import dataclasses
import json
from pathlib import Path
import re
import sys
import typing
from importlib.metadata import PackageNotFoundError, version
CHOICES = re.compile(r"choices:\s*(\[[^\]]*\])")
NONE_TYPE = type(None)
# Optional packages whose presence decides which Luntu recipes the image can run (bitsandbytes: QLoRA).
PACKAGES = ("bitsandbytes",)


def installed(name):
    """The version of an installed package, or None."""
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def flatten(annotation):
    """The member types of a Union, Optional or `|` annotation; the annotation alone otherwise."""
    if typing.get_origin(annotation) in (typing.Union, getattr(__import__("types"), "UnionType")):
        return [member for part in typing.get_args(annotation) for member in flatten(part)]
    return [annotation]


def simple_type(annotation):
    """One of bool, int, float, str, list or json, and the literal choices of the annotation, if it has any."""
    members = [m for m in flatten(annotation) if m is not NONE_TYPE]
    choices = None
    kinds = set()
    for member in members:
        origin = typing.get_origin(member)
        if origin is typing.Literal:
            literals = [value for value in typing.get_args(member) if value is not None]
            choices = (choices or []) + literals
            kinds.add("str")
        elif origin is list or member is list:
            kinds.add("list")
        elif origin is dict or member is dict:
            kinds.add("json")
        elif member in (bool, int, float, str):
            kinds.add(member.__name__)
        else:
            kinds.add("str")
    for kind in ("list", "json", "str", "float", "int", "bool"):
        if kind in kinds:
            # An int that may also be a float is a float; a bool next to anything else is that other type.
            return ("float" if kinds >= {"int", "float"} and kind in ("int", "float") else kind), choices
    return "str", choices


def docstrings(cls):
    """The `name (type): text` entries of the docstrings along the class hierarchy; the most derived class wins."""
    found = {}
    for base in reversed(cls.__mro__):
        text = base.__dict__.get("__doc__") or ""
        for match in re.finditer(r"^\s{4,8}(\w+) \([^)]*\):\s*(.*?)(?=^\s{4,8}\w+ \([^)]*\):|\Z)", text, re.M | re.S):
            found[match.group(1)] = " ".join(match.group(2).split())
    return found


def declaring_class(cls, name):
    for base in cls.__mro__:
        if dataclasses.is_dataclass(base) and name in base.__dict__.get("__annotations__", {}):
            return base.__name__
    return cls.__name__


def default_of(field):
    if field.default is not dataclasses.MISSING:
        value = field.default
    elif field.default_factory is not dataclasses.MISSING:
        value = field.default_factory()
    else:
        return None
    try:
        json.dumps(value)
    except TypeError:
        return None
    return value


def describe(cls):
    docs = docstrings(cls)
    hints = typing.get_type_hints(cls)
    groups = {}
    for field in dataclasses.fields(cls):
        kind, choices = simple_type(hints.get(field.name, field.type))
        help_text = field.metadata.get("help") or docs.get(field.name, "")
        if choices is None and (match := CHOICES.search(help_text)):
            try:
                choices = ast.literal_eval(match.group(1))
            except (ValueError, SyntaxError):
                choices = None
        entry = {"name": field.name, "type": kind, "default": default_of(field), "choices": choices, "help": help_text}
        groups.setdefault(declaring_class(cls, field.name), []).append(entry)
    return [{"name": name, "fields": fields} for name, fields in groups.items()]


def main():
    # Images bake the dump beside this script at build time; printing it avoids importing MS-SWIFT (and torch) at runtime.
    cached = Path(__file__).with_name("schema.json")
    if cached.is_file() and cached.stat().st_size > 0:
        sys.stdout.write(cached.read_text(encoding="utf-8"))
        return
    from swift.arguments import PretrainArguments, RLHFArguments, SftArguments
    commands = {"pt": PretrainArguments, "sft": SftArguments, "rlhf": RLHFArguments}
    json.dump({"swift_version": version("ms-swift"),
               "commands": {name: {"groups": describe(cls)} for name, cls in commands.items()},
               "packages": {name: installed(name) for name in PACKAGES}}, sys.stdout)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
