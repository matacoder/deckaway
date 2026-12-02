"""Apply a huihui-ai abliteration patch to GGUF shards in place, with the standard library only.

The patch is a GGUF whose tensors are named `<tensor>_<ggml type>` and hold the new weights XOR-ed with a key
(the `.key` file's text). A shard tensor is replaced only when the patch has the same name, type and shape, so
its size is unchanged and only those bytes are rewritten: metadata and every other tensor stay byte for byte.
This is what huihui-ai's `patch-unsloth-*-dec.py` computes, without `gguf`, `numpy` or rewriting the files.
Run as a script (also by a Python that has only this file on stdin):
`python -I - MODEL_DIR PATCH KEY START END [FILE,FILE...]`; files outside that list are only counted, never written
(they may be hard links to the owner's own copies).
"""
import json
import os
import re
import struct
import sys

TARGETS = re.compile(r"blk\.(\d+)\.(ssm_out|attn_output|ffn_down_shexp)\.weight$")
# Bytes per block and elements per block of the GGML types a patch may carry.
BLOCKS = {0: (4, 1), 1: (2, 1), 30: (2, 1), 2: (18, 32), 3: (20, 32), 6: (22, 32), 7: (24, 32), 8: (34, 32),
          10: (84, 256), 11: (110, 256), 12: (144, 256), 13: (176, 256), 14: (210, 256), 20: (18, 32), 23: (136, 256)}
CHUNK = 64 * 1024 * 1024
_SCALARS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


class Reader:
    def __init__(self, stream):
        self.stream = stream

    def take(self, fmt):
        size = struct.calcsize(fmt)
        data = self.stream.read(size)
        if len(data) != size:
            raise ValueError("truncated GGUF header")
        return struct.unpack(fmt, data)[0]

    def text(self):
        size = self.take("<Q")
        if size > 1 << 20:
            raise ValueError("GGUF string too long")
        return self.stream.read(size).decode("utf-8")

    def value(self, kind):
        if kind == 8:
            return self.text()
        if kind == 9:
            inner, count = self.take("<I"), self.take("<Q")
            return [self.value(inner) for _ in range(count)]
        if kind not in _SCALARS:
            raise ValueError("unknown GGUF value type")
        return self.take(_SCALARS[kind])


def header(path):
    """(alignment-padded start of tensor data, {name: (type, shape, offset)})."""
    with open(path, "rb") as stream:
        read = Reader(stream)
        if stream.read(4) != b"GGUF" or read.take("<I") not in (2, 3):
            raise ValueError(f"{os.path.basename(path)} is not a GGUF v2/v3 file")
        count, fields = read.take("<Q"), read.take("<Q")
        alignment = 32
        for _ in range(fields):
            key, value = read.text(), read.value(read.take("<I"))
            if key == "general.alignment" and isinstance(value, int) and value > 0:
                alignment = value
        tensors = {}
        for _ in range(count):
            name = read.text()
            shape = tuple(read.take("<Q") for _ in range(read.take("<I")))
            kind, offset = read.take("<I"), read.take("<Q")
            tensors[name] = (kind, shape, offset)
        start = stream.tell()
    return start + (-start % alignment), tensors


def nbytes(kind, shape):
    size, per = BLOCKS[kind]
    elements = 1
    for dim in shape:
        elements *= dim
    if elements % per:
        raise ValueError("tensor shape does not fill whole blocks")
    return elements // per * size


def xor(data, key, phase):
    """`data` XOR the key repeated from byte `phase` of the key; big integers keep it at memory speed."""
    if not data:
        return data
    rolled = key[phase:] + key[:phase]
    mask = (rolled * (len(data) // len(key) + 1))[:len(data)]
    return (int.from_bytes(data, "little") ^ int.from_bytes(mask, "little")).to_bytes(len(data), "little")


def copy_patched(source, target, length, key, source_at, target_at):
    done = 0
    while done < length:
        source.seek(source_at + done)
        piece = source.read(min(CHUNK, length - done))
        if not piece:
            raise ValueError("patch tensor is truncated")
        target.seek(target_at + done)
        target.write(xor(piece, key, done % len(key)))
        done += len(piece)


def apply(model_dir, patch_path, key, start_layer=0, end_layer=999, writable=None):
    """Patch the `*.gguf` in `model_dir` (only those named in `writable`, when given); returns
    {file name: tensors to patch}, counted for every file."""
    if not key:
        raise ValueError("the patch key is empty")
    patch_start, patch_tensors = header(patch_path)
    done = {}
    with open(patch_path, "rb") as patch:
        for name in sorted(n for n in os.listdir(model_dir) if n.endswith(".gguf")):
            path = os.path.join(model_dir, name)
            data_start, tensors = header(path)
            plan = []
            for tensor, (kind, shape, offset) in tensors.items():
                match = TARGETS.search(tensor)
                if not match or not start_layer <= int(match.group(1)) <= end_layer:
                    continue
                entry = patch_tensors.get(f"{tensor}_{kind}")
                if entry and entry[0] == kind and entry[1] == shape and kind in BLOCKS:
                    plan.append((offset, entry[2], nbytes(kind, shape)))
            if plan and (writable is None or name in writable):
                with open(path, "r+b") as shard:
                    for offset, source, length in plan:
                        copy_patched(patch, shard, length, key, patch_start + source, data_start + offset)
                    shard.flush()
                    os.fsync(shard.fileno())
            done[name] = len(plan)
    return done


def main(argv):
    model_dir, patch_path, key_path, start, end = argv[:5]
    writable = set(argv[5].split(",")) if len(argv) > 5 else None
    with open(key_path, encoding="utf-8") as stream:
        key = stream.read().strip().encode("utf-8")
    print(json.dumps({"patched": apply(model_dir, patch_path, key, int(start), int(end), writable)}))


if __name__ == "__main__":
    main(sys.argv[1:])
