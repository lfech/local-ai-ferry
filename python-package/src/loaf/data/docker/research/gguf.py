"""Read GGUF headers with the standard library, and check that a LoRA adapter fits its base model.

The header gives metadata, which keeps arrays as their length beyond eight items, and each tensor's shape, type
and offset. Limits on counts and string lengths keep a damaged or hostile file from exhausting memory. Only the
finiteness check reads tensor data, one tensor at a time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import struct

# GGUF scalar type ids mapped to little-endian struct formats.
SCALARS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
STRING, ARRAY = 8, 9
MAX_STRING = 1 << 20
MAX_ITEMS = 1 << 22
MAX_TENSORS = 1 << 16
# Hyperparameters that must agree between an adapter and its base model, after the architecture prefix.
SHAPE_KEYS = ("block_count", "embedding_length", "feed_forward_length", "attention.head_count",
              "attention.head_count_kv", "expert_count")


# A GGUF file this reader rejects, or an adapter that does not fit its base.
class GGUFError(ValueError):
    """The file is not a GGUF file this reader accepts, or an adapter does not fit its base model."""


# Tensor types whose coefficients the finiteness check reads: name, bytes per block, values per block, and where a
# block's exponent sits: (byte index of its high bits, their mask, mask of the next lower byte or 0).
FLOAT_TYPES = {0: ("F32", 4, 1, (3, 0x7F, 0x80)), 1: ("F16", 2, 1, (1, 0x7C, 0)),
               30: ("BF16", 2, 1, (1, 0x7F, 0x80)),
               # Q8_0 blocks start with an F16 scale followed by 32 int8 values, which are always finite.
               8: ("Q8_0", 34, 32, (1, 0x7C, 0))}


# The parsed header: metadata, tensor shapes, types, offsets and data start.
@dataclass(frozen=True)
class Header:
    version: int
    metadata: dict
    tensors: dict[str, tuple[int, ...]]
    types: dict[str, int] = field(default_factory=dict)
    offsets: dict[str, int] = field(default_factory=dict)
    data_start: int = 0

    # The base architecture that prefixes model-specific metadata keys.
    @property
    def architecture(self) -> str:
        return str(self.metadata.get("general.architecture", ""))


# Parse only the header and tensor directory, bounded against hostile files.
def read_header(path: Path) -> Header:
    with path.open("rb") as source:

        # Read exactly one value; a short read means the file is truncated.
        def unpack(fmt: str):
            size = struct.calcsize(fmt)
            data = source.read(size)
            if len(data) != size:
                raise GGUFError(f"{path.name}: truncated header")
            return struct.unpack(fmt, data)[0]

        # GGUF strings are length-prefixed; cap the length before reading.
        def text() -> str:
            length = unpack("<Q")
            if length > MAX_STRING:
                raise GGUFError(f"{path.name}: string of {length} bytes in the header")
            return source.read(length).decode("utf-8", "replace")

        # Metadata values may nest arrays; large arrays keep only their length.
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

        # Check magic and version before trusting any counts.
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

        # Read the tensor directory, then align the start of tensor data.
        tensors, types, offsets = {}, {}, {}
        for _ in range(tensor_count):
            name = text()
            dimensions = unpack("<I")
            if dimensions > 8:
                raise GGUFError(f"{path.name}: tensor {name} has {dimensions} dimensions")
            tensors[name] = tuple(unpack("<Q") for _ in range(dimensions))
            types[name] = unpack("<I")
            offsets[name] = unpack("<Q")

        # Round the data start up to the file's alignment, defaulting to 32 bytes.
        alignment = metadata.get("general.alignment", 32)
        if not isinstance(alignment, int) or not 0 < alignment <= 1 << 16:
            raise GGUFError(f"{path.name}: implausible alignment {alignment}")
        data_start = -(-source.tell() // alignment) * alignment

    return Header(version, metadata, tensors, types, offsets, data_start)


# Scan blocks for all-ones exponent bits, which mark infinity or NaN.
def nonfinite(blob: bytes, step: int, exponent: tuple[int, int, int]) -> bool:
    """Whether a block's exponent bits are all ones, which marks an infinity or NaN."""
    index, mask, lower = exponent
    marks = blob[index::step].translate(bytes(int(value & mask == mask) for value in range(256)))

    position = marks.find(1)
    while position != -1:
        # F32 and BF16 keep the lowest exponent bit in the next lower byte.
        if not lower or blob[position * step + index - 1] & lower:
            return True
        position = marks.find(1, position + 1)

    return False


# Read one tensor at a time and reject any non-finite coefficient.
def check_finite(path: Path, header: Header) -> None:
    """Raise GGUFError unless every coefficient of every tensor is finite."""
    with path.open("rb") as source:
        for name, shape in header.tensors.items():
            kind = header.types.get(name)
            if kind not in FLOAT_TYPES:
                raise GGUFError(f"{path.name}: tensor {name} has type {kind}, whose values this check cannot read")

            label, block_bytes, block_values, exponent = FLOAT_TYPES[kind]
            count = 1
            for size in shape:
                count *= size

            if count % block_values:
                raise GGUFError(f"{path.name}: tensor {name} does not fill whole {label} blocks")
            length = count // block_values * block_bytes
            source.seek(header.data_start + header.offsets[name])
            blob = source.read(length)

            if len(blob) != length:
                raise GGUFError(f"{path.name}: tensor {name} is truncated")

            if nonfinite(blob, block_bytes, exponent):
                raise GGUFError(f"{path.name}: tensor {name} holds an infinite or NaN value")


# The token embedding is a lookup table, so llama.cpp stores its LoRA pair flipped: A as [rank, vocabulary] and
# B as [rank, embedding]. Return each pair in the usual order, A as [in, rank] and B as [rank, out].
def pair_shapes(target: str, a_shape: tuple[int, ...], b_shape: tuple[int, ...]) -> tuple[tuple, tuple]:
    if target == "token_embd.weight" and len(a_shape) == 2 and len(b_shape) == 2:
        return (b_shape[1], b_shape[0]), a_shape
    return a_shape, b_shape


# Verify adapter metadata and tensor shapes against the base model.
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

    # Every lora_a needs a matching lora_b and a corresponding base weight.
    pairs = 0

    for name, stored_a in adapter.tensors.items():
        if not name.endswith(".lora_a"):
            continue
        target = name[: -len(".lora_a")]
        stored_b = adapter.tensors.get(target + ".lora_b")
        weight = base.tensors.get(target)
        if stored_b is None or weight is None:
            raise GGUFError(f"the adapter changes {target}, which the model lacks or the adapter leaves incomplete")
        a_shape, b_shape = pair_shapes(target, stored_a, stored_b)
        # ggml lists the input dimension first: W is [in, out], A is [in, rank], B is [rank, out].
        if len(a_shape) < 2 or len(b_shape) < 2 or a_shape[0] != weight[0] or b_shape[1] != weight[1] \
                or a_shape[1] != b_shape[0] or a_shape[2:] != weight[2:] or b_shape[2:] != weight[2:]:
            raise GGUFError(f"the adapter's {target} has shapes {stored_a} and {stored_b}; the model's is {weight}")
        pairs += 1

    if not pairs:
        raise GGUFError("the adapter has no LoRA tensor pairs")

    return pairs


# Summarize the adapter facts that decide what a scale value means.
def adapter_identity(base: Header, adapter: Header) -> dict:
    """What a run records about an adapter besides its SHA-256: the facts that decide what a scale means.

    llama.cpp scales a conventional LoRA by alpha / rank times the request's scale. Variants such as activated
    LoRA change the meaning of a scale and need their own capability, so they are refused here.
    """
    pairs = check_adapter(base, adapter)
    if any(key.startswith("adapter.alora.") for key in adapter.metadata):
        raise GGUFError("the adapter is an activated LoRA, which loaf research does not support")

    # Record the scaling convention, because it changes the scale's meaning.
    alpha = adapter.metadata.get("adapter.lora.alpha")
    ranks = set()
    for name, shape in adapter.tensors.items():
        if name.endswith(".lora_a"):
            target = name[: -len(".lora_a")]
            ranks.add(pair_shapes(target, shape, adapter.tensors[target + ".lora_b"])[0][1])

    return {
        "type": "lora", "architecture": adapter.architecture, "pairs": pairs, "ranks": sorted(ranks), "alpha": alpha,
        "scaling": "alpha/rank" if alpha else "1",
        "tensor_types": sorted({FLOAT_TYPES.get(kind, (str(kind),))[0] for kind in adapter.types.values()}),
        "tensors": {name: list(shape) for name, shape in sorted(adapter.tensors.items())},
        "source_model": adapter.metadata.get("general.base_model.0.name"),
    }
