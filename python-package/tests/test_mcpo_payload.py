"""Offline checks of the MCPO volume validation in an export (transfer.validate_mcpo_payload)."""

import io
import json
import tarfile
import unittest

from loaf import mcpo, transfer

IMAGE = "sha256:" + "a" * 64
KEY = ("b" * 64 + "\n").encode()
PYTHON = {"mcpServers": {"py": {"command": "uvx", "args": ["--from", "demo==1.0.0", "demo-cli"]}}}
NODE = {"mcpServers": {"js": {"command": "npx", "args": ["-y", "demo@1.0.0"]}}}


# Build a tools.tar the way the volume export stores it, with every part adjustable.
def volume(definition=PYTHON, *, key=KEY, key_mode=0o600, key_uid=10000, state=True, image=IMAGE, identity=None,
           prepared=True, extra=(), entrypoint="tools/js/node_modules/demo/cli.js"):
    generation = mcpo.generation(definition, image)
    root = f"mcpo/prepared/{generation}"
    buffer = io.BytesIO()

    with tarfile.open(fileobj=buffer, mode="w") as archive:
        def add(name, content=None, *, mode=0o600, uid=10000, kind=tarfile.REGTYPE):
            member = tarfile.TarInfo(name)
            member.type, member.mode, member.uid = kind, mode, uid
            data = content if content is not None else b""
            member.size = len(data) if kind == tarfile.REGTYPE else 0
            archive.addfile(member, io.BytesIO(data) if kind == tarfile.REGTYPE else None)

        add("mcpo", kind=tarfile.DIRTYPE, mode=0o755)
        if key is not None:
            add("mcpo/key", key, mode=key_mode, uid=key_uid)
        if state:
            add("mcpo/state", kind=tarfile.DIRTYPE, mode=0o700)
        if prepared:
            add(f"{root}/ready.json", json.dumps({"generation": identity or generation, "image": image}).encode())
            add(f"{root}/definition.json", json.dumps(definition).encode())
            if "py" in definition["mcpServers"]:
                add(f"{root}/tools/py/venv/bin/python", mode=0o755)
                add(f"{root}/tools/py/venv/pyvenv.cfg")
                add(f"{root}/tools/py/requirements.txt")
            else:
                add(f"{root}/tools/js/node_modules/demo/cli.js")
                add(f"{root}/tools/js/entrypoint.json", json.dumps(entrypoint).encode())
        for name, content in extra:
            add(name, content)
    buffer.seek(0)

    return buffer, generation


# MCP-1, RST-2
class ValidateMcpoPayloadTests(unittest.TestCase):
    def check(self, **options):
        source, generation = volume(**options)
        return transfer.validate_mcpo_payload(source), generation

    def refuse(self, text="", **options):
        source, _ = volume(**options)
        with self.assertRaises(transfer.TransferError) as caught:
            transfer.validate_mcpo_payload(source)
        self.assertIn(text, str(caught.exception))

    def test_python_generation_is_verified(self):
        verified, generation = self.check()
        self.assertEqual(verified, {generation: IMAGE})

    def test_node_generation_is_verified(self):
        verified, generation = self.check(definition=NODE)
        self.assertEqual(verified, {generation: IMAGE})

    def test_missing_or_open_key_is_refused(self):
        self.refuse("protected key", key=None)
        self.refuse("protected key", key_mode=0o644)
        self.refuse("protected key", key_uid=0)
        self.refuse("protected key", key=b"short\n")

    def test_missing_state_or_generation_is_refused(self):
        self.refuse("state directory", state=False)
        self.refuse("prepared generation", prepared=False)

    def test_generation_that_does_not_match_its_definition_is_refused(self):
        self.refuse("identity", identity="0" * 64)
        self.refuse("identity", image="sha256:short")

    def test_node_entry_point_must_stay_inside_its_tool(self):
        self.refuse("prepared executable", definition=NODE, entrypoint="tools/js/other/cli.js")
        self.refuse("prepared executable", definition=NODE, entrypoint="tools/js/node_modules/missing.js")

    def test_unexpected_members_are_refused(self):
        self.refuse("Unexpected path", extra=(("other/file", b"x"),))
        self.refuse("Unexpected path", extra=(("mcpo/../escape", b"x"),))

    def test_oversized_metadata_is_refused(self):
        generation = mcpo.generation(PYTHON, IMAGE)
        source, _ = volume(prepared=False, extra=((f"mcpo/prepared/{generation}/ready.json", b"x" * (mcpo.LIMIT + 1)),))
        with self.assertRaises(transfer.TransferError) as caught:
            transfer.validate_mcpo_payload(source)
        self.assertIn("Invalid MCPO preparation metadata", str(caught.exception))

    def test_python_environment_must_be_complete(self):
        source, _ = volume()
        kept = io.BytesIO()
        # Rebuild the archive without the interpreter.
        with tarfile.open(fileobj=io.BytesIO(source.getvalue())) as original, tarfile.open(fileobj=kept, mode="w") as archive:
            for member in original:
                if not member.name.endswith("venv/bin/python"):
                    archive.addfile(member, original.extractfile(member) if member.isfile() else None)
        kept.seek(0)
        with self.assertRaises(transfer.TransferError) as caught:
            transfer.validate_mcpo_payload(kept)
        self.assertIn("Python environment", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
