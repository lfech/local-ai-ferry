"""Read GGUF headers with the standard library, and check that a LoRA adapter fits its base model.

Only the header is read: metadata, which keeps arrays as their length beyond eight items, and tensor shapes.
Limits on counts and string lengths keep a damaged or hostile file from exhausting memory.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct

SCALARS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
STRING, ARRAY = 8, 9
MAX_STRING = 1 << 20
MAX_ITEMS = 1 << 22
MAX_TENSORS = 1 << 16
# Hyperparameters that must agree between an adapter and its base model, after the architecture prefix.
SHAPE_KEYS = ("block_count", "embedding_length", "feed_forward_length", "attention.head_count",
              "attention.head_count_kv", "expert_count")


class GGUFError(ValueError):
    """The file is not a GGUF file this reader accepts, or an adapter does not fit its base model."""


@dataclass(frozen=True)
class Header:
    version: int
    metadata: dict
    tensors: dict[str, tuple[int, ...]]

    @property
    def architecture(self) -> str:
        return str(self.metadata.get("general.architecture", ""))


def read_header(path: Path) -> Header:
    with path.open("rb") as source:
        def unpack(fmt: str):
            size = struct.calcsize(fmt)
            data = source.read(size)
            if len(data) != size:
                raise GGUFError(f"{path.name}: truncated header")
            return struct.unpack(fmt, data)[0]

        def text() -> str:
            length = unpack("<Q")
            if length > MAX_STRING:
                raise GGUFError(f"{path.name}: string of {length} bytes in the header")
            return source.read(length).decode("utf-8", "replace")

        def value(kind: int, depth: int = 0):
            if kind in SCALARS:
                return unpack(SCALARS[kind])
            if kind == STRING:
                return text()
            if kind == ARRAY and depth == 0:
                item_kind, count = unpack("<I"), unpack("<Q")
                if count > MAX_ITEMS:
                    raise GGUFError(f"{path.name}: array of {count} items in the header")
                items = [value(item_kind, depth + 1) for _ in range(count)]
                return items if count <= 8 else f"<array of {count}>"
            raise GGUFError(f"{path.name}: unexpected metadata type {kind}")

        if source.read(4) != b"GGUF":
            raise GGUFError(f"{path.name}: not a GGUF file")
        version = unpack("<I")
        if version not in (2, 3):
            raise GGUFError(f"{path.name}: GGUF version {version} is not supported")
        tensor_count, metadata_count = unpack("<Q"), unpack("<Q")
        if tensor_count > MAX_TENSORS or metadata_count > MAX_TENSORS:
            raise GGUFError(f"{path.name}: implausible header counts")
        metadata = {}
        for _ in range(metadata_count):
            key = text()
            metadata[key] = value(unpack("<I"))
        tensors = {}
        for _ in range(tensor_count):
            name = text()
            dimensions = unpack("<I")
            if dimensions > 8:
                raise GGUFError(f"{path.name}: tensor {name} has {dimensions} dimensions")
            shape = tuple(unpack("<Q") for _ in range(dimensions))
            unpack("<I")  # tensor type
            unpack("<Q")  # data offset
            tensors[name] = shape
    return Header(version, metadata, tensors)


def check_adapter(base: Header, adapter: Header) -> int:
    """Return the number of LoRA tensor pairs, or raise GGUFError naming the first mismatch."""
    if adapter.metadata.get("general.type") != "adapter" or adapter.metadata.get("adapter.type") != "lora":
        raise GGUFError("the adapter file is not a GGUF LoRA adapter")
    if adapter.architecture != base.architecture:
        raise GGUFError(f"the adapter is for {adapter.architecture!r}, the model is {base.architecture!r}")
    prefix = base.architecture + "."
    for key in SHAPE_KEYS:
        if prefix + key in adapter.metadata and adapter.metadata[prefix + key] != base.metadata.get(prefix + key):
            raise GGUFError(f"{prefix + key} is {adapter.metadata[prefix + key]} in the adapter and "
                            f"{base.metadata.get(prefix + key)} in the model")
    pairs = 0
    for name, a_shape in adapter.tensors.items():
        if not name.endswith(".lora_a"):
            continue
        target = name[: -len(".lora_a")]
        b_shape = adapter.tensors.get(target + ".lora_b")
        weight = base.tensors.get(target)
        if b_shape is None or weight is None:
            raise GGUFError(f"the adapter changes {target}, which the model lacks or the adapter leaves incomplete")
        # ggml lists the input dimension first: W is [in, out], A is [in, rank], B is [rank, out].
        if len(a_shape) < 2 or len(b_shape) < 2 or a_shape[0] != weight[0] or b_shape[1] != weight[1] \
                or a_shape[1] != b_shape[0] or a_shape[2:] != weight[2:] or b_shape[2:] != weight[2:]:
            raise GGUFError(f"the adapter's {target} has shapes {a_shape} and {b_shape}; the model's is {weight}")
        pairs += 1
    if not pairs:
        raise GGUFError("the adapter has no LoRA tensor pairs")
    return pairs
