import json
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from integrations import gguf_patch

ROOT = Path(__file__).resolve().parents[2]


def write_gguf(path, tensors, fields=(("general.architecture", "qwen"),)):
    """A GGUF v3 file with string fields and raw tensors [(name, type, shape, bytes)]."""
    def text(value):
        data = value.encode()
        return struct.pack("<Q", len(data)) + data
    head = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(fields))
    for key, value in fields:
        head += text(key) + struct.pack("<I", 8) + text(value)
    offset, blobs = 0, []
    for name, kind, shape, data in tensors:
        head += text(name) + struct.pack("<I", len(shape)) + b"".join(struct.pack("<Q", d) for d in shape)
        head += struct.pack("<IQ", kind, offset)
        blobs.append(data + b"\0" * (-len(data) % 32))
        offset += len(blobs[-1])
    head += b"\0" * (-len(head) % 32)
    Path(path).write_bytes(head + b"".join(blobs))


def reference(original, masked, key):
    """huihui-ai's xor_tensor: the masked patch XOR the key repeated from the tensor's first byte."""
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(masked))


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in self.dir.rglob("*") if p.is_file()])
        rand = random.Random(7)
        self.blob = lambda n: bytes(rand.randrange(256) for _ in range(n))
        self.key = b"1taOygsVkeyKEY0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN"[:64]

    def build(self):
        q8 = (8, (64, 2))  # 128 elements of Q8_0: 4 blocks of 34 bytes
        shard = [
            ("token_embd.weight", 8, q8[1], self.blob(136)),
            ("blk.0.ssm_out.weight", 8, q8[1], self.blob(136)),
            ("blk.0.ffn_down_shexp.weight", 8, q8[1], self.blob(136)),
            ("blk.3.attn_output.weight", 14, (256, 1), self.blob(210)),   # the patch has another type: kept
            ("blk.60.ssm_out.weight", 8, q8[1], self.blob(136)),          # outside the layers asked for: kept
            ("blk.1.ffn_up_exps.weight", 8, q8[1], self.blob(136)),       # not a target: kept
        ]
        patch = [
            ("blk.0.ssm_out.weight_8", 8, q8[1], self.blob(136)),
            ("blk.0.ffn_down_shexp.weight_8", 8, q8[1], self.blob(136)),
            ("blk.3.attn_output.weight_13", 13, (256, 1), self.blob(176)),
            ("blk.60.ssm_out.weight_8", 8, q8[1], self.blob(136)),
        ]
        models = self.dir / "model"
        models.mkdir()
        write_gguf(models / "m-00001-of-00002.gguf", [shard[0]])
        write_gguf(models / "m-00002-of-00002.gguf", shard[1:])
        write_gguf(self.dir / "patch.gguf", patch, (("general.encrypt_type", "xor"),))
        return models, shard, patch

    def tensor(self, path, name):
        start, tensors = gguf_patch.header(path)
        kind, shape, offset = tensors[name]
        with open(path, "rb") as stream:
            stream.seek(start + offset)
            return stream.read(gguf_patch.nbytes(kind, shape))

    def test_targets_of_the_same_type_get_the_unmasked_patch_and_nothing_else_changes(self):
        models, shard, patch = self.build()
        second = models / "m-00002-of-00002.gguf"
        before = second.read_bytes()
        self.assertEqual(gguf_patch.apply(models, self.dir / "patch.gguf", self.key, 0, 48),
                         {"m-00001-of-00002.gguf": 0, "m-00002-of-00002.gguf": 2})
        after = second.read_bytes()
        self.assertEqual(len(after), len(before))
        self.assertEqual(self.tensor(second, "blk.0.ssm_out.weight"), reference(shard[1][3], patch[0][3], self.key))
        self.assertEqual(self.tensor(second, "blk.0.ffn_down_shexp.weight"), reference(shard[2][3], patch[1][3], self.key))
        for name, _, _, data in shard[3:]:
            self.assertEqual(self.tensor(second, name), data)
        changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        start, tensors = gguf_patch.header(second)
        targets = [range(start + tensors[n][2], start + tensors[n][2] + 136)
                   for n in ("blk.0.ssm_out.weight", "blk.0.ffn_down_shexp.weight")]
        self.assertTrue(all(any(i in r for r in targets) for i in changed))  # header and other tensors untouched

    def test_large_tensors_are_unmasked_in_chunks_with_the_key_phase_kept(self):
        data = self.blob(1000)
        for phase in (0, 5, 63):
            rolled = self.key[phase:] + self.key[:phase]
            self.assertEqual(gguf_patch.xor(data, self.key, phase), bytes(b ^ rolled[i % 64] for i, b in enumerate(data)))
        models, shard, patch = self.build()
        original = gguf_patch.CHUNK
        gguf_patch.CHUNK = 50  # not a multiple of the key or the blocks
        try:
            gguf_patch.apply(models, self.dir / "patch.gguf", self.key, 0, 48)
        finally:
            gguf_patch.CHUNK = original
        self.assertEqual(self.tensor(models / "m-00002-of-00002.gguf", "blk.0.ssm_out.weight"),
                         reference(shard[1][3], patch[0][3], self.key))

    def test_runs_from_stdin_under_an_isolated_python_and_reads_the_key_file(self):
        models, _, _ = self.build()
        (self.dir / "patch.key").write_text(self.key.decode() + "\n")
        source = (ROOT / "integrations/gguf_patch.py").read_text(encoding="ascii")
        done = subprocess.run([sys.executable, "-I", "-", str(models), str(self.dir / "patch.gguf"),
                               str(self.dir / "patch.key"), "0", "48"], input=source, capture_output=True, text=True,
                              cwd=self.dir, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.splitlines()[-1])["patched"]["m-00002-of-00002.gguf"], 2)

    def test_files_outside_the_writable_list_are_counted_but_never_written(self):
        models, _, _ = self.build()
        second = models / "m-00002-of-00002.gguf"
        before = second.read_bytes()
        done = gguf_patch.apply(models, self.dir / "patch.gguf", self.key, 0, 48, writable={"m-00001-of-00002.gguf"})
        self.assertEqual(done["m-00002-of-00002.gguf"], 2)  # a hard link to the owner's copy is never patched
        self.assertEqual(second.read_bytes(), before)

    def test_a_file_that_is_not_gguf_is_refused(self):
        bad = self.dir / "x.gguf"
        bad.write_bytes(b"NOPE" + os.urandom(64))
        with self.assertRaisesRegex(ValueError, "not a GGUF"):
            gguf_patch.header(bad)
        self.assertTrue(re.search(r"ssm_out", gguf_patch.TARGETS.pattern))


if __name__ == "__main__":
    unittest.main()
