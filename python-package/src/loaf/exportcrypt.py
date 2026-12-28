"""The encryption of an export (BAK-1): loaf.json stays readable, everything after it is encrypted.

The file begins with a complete gzip member that holds only loaf.json. The encrypted rest follows it: the usual compressed
tar of the other members, in blocks. scrypt derives the key from the export password, whether generated, made from a Luntu
password or entered, with the SHA-256 of loaf.json as its salt, so a changed loaf.json opens nothing. A random value in loaf.json makes that salt, and so the key, new for every export.

Each block is encrypted with AES-256-CTR and then authenticated with HMAC-SHA256 over its number, whether it is the last one
and its data. Nothing reaches the decompressor before its block is checked, and a removed, moved or missing block is noticed.
Python's standard library has no cipher and an import must work before any image exists, so the host's openssl encrypts.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import os
import re
import secrets
import shutil
import struct
from subprocess import DEVNULL, PIPE, Popen
import threading
from typing import Any, Mapping
import unicodedata

NAME = "aes-256-ctr+hmac-sha256"
BLOCK = 1 << 20
# The top bit of a block's length marks the last block.
LAST = 1 << 31
TAG = 32
# The most that one block takes in the file: its length, data and tag.
FRAME = 4 + BLOCK + TAG
# scrypt with 128 MiB of memory, as strong as the hashes of Luntu's passwords.
COST = {"n": 1 << 17, "r": 8, "p": 1}
MEMORY = 256 << 20
# The derivation that turns a Luntu password into an export password has to give the same result on every host.
SHARED_SALT = b"loaf export password from a Luntu password"
FROM_LUNTU = "luntu:"


class EncryptionError(RuntimeError):
    """An encrypted export cannot be written or read."""


class WrongPassword(EncryptionError):
    """The export password does not open the export, or loaf.json was changed."""


@dataclass(frozen=True)
class Keys:
    cipher: bytes
    tag: bytes


# Systems write the same letter in different ways, an ü as one character or as u with two dots. NFC makes them one.
def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(unicodedata.normalize("NFC", password).encode(), salt=salt, dklen=32, maxmem=MEMORY, **COST)


def from_luntu_password(password: str) -> str:
    """The export password that every deployment derives from the same Luntu password. It does not tell the password."""
    return FROM_LUNTU + base64.urlsafe_b64encode(_scrypt(password, SHARED_SALT)).decode().rstrip("=")


def header(password: str) -> dict:
    """What loaf.json says about the encryption, with a new random value for this export."""
    return {"cipher": NAME, "kdf": "scrypt", **COST, "random": secrets.token_hex(16), "luntu": password.startswith(FROM_LUNTU)}


def check_header(value) -> bool:
    """Whether loaf.json describes an encryption that this release reads. The cost is fixed: a file cannot ask for more."""
    return (isinstance(value, Mapping) and value.get("cipher") == NAME and value.get("kdf") == "scrypt"
            and all(type(value.get(key)) is int and value[key] == cost for key, cost in COST.items())
            and isinstance(value.get("random"), str) and re.fullmatch(r"[0-9a-f]{32}", value["random"]) is not None
            and isinstance(value.get("luntu"), bool))


def derive(password: str, manifest: bytes) -> Keys:
    """The keys of one export: from the export password and the exact bytes of its loaf.json."""
    key = _scrypt(password, hashlib.sha256(manifest).digest())
    return Keys(hmac.digest(key, b"loaf export encryption", "sha256"), hmac.digest(key, b"loaf export authentication", "sha256"))


def openssl() -> str:
    executable = shutil.which("openssl", path=os.defpath)
    if executable is None:
        raise EncryptionError("Encrypted exports need the program openssl. Install it with 'sudo apt install openssl'.")
    return executable


# The key travels through a pipe: arguments and the environment are visible to other processes. It is random already, so one
# round is enough for openssl's own derivation. The keys are of one export only, so the counter can start without a salt.
def _cipher(keys: Keys, *mode: str) -> Popen:
    readable, writable = os.pipe()
    try:
        os.write(writable, keys.cipher.hex().encode() + b"\n")
        os.close(writable)
        return Popen([openssl(), "enc", *mode, "-aes-256-ctr", "-nosalt", "-pbkdf2", "-iter", "1", "-md", "sha256",
                                 "-pass", f"fd:{readable}"], stdin=PIPE, stdout=PIPE,
                                stderr=DEVNULL, pass_fds=(readable,))
    finally:
        os.close(readable)


def _tag(keys: Keys, number: int, last: bool, data: bytes) -> bytes:
    return hmac.digest(keys.tag, struct.pack(">Q?", number, last) + data, "sha256")


# The cipher runs beside a thread that moves one side of it, because a program that waits on both pipes can block itself.
class _Piped:
    def __init__(self, keys: Keys, *mode: str) -> None:
        self.keys = keys
        self.problem: BaseException | None = None
        self.process = _cipher(keys, *mode)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            self._move()
        except BaseException as exc:
            self.problem = exc
            self._abandon()

    def _move(self) -> None:
        raise NotImplementedError

    def _abandon(self) -> None:
        self.process.kill()

    def _fail(self) -> None:
        if self.problem is not None:
            raise self.problem

    def discard(self) -> None:
        """End the cipher, whatever state it is in."""
        self.process.kill()
        self.thread.join()
        for pipe in (self.process.stdin, self.process.stdout):
            try:
                if pipe is not None:
                    pipe.close()
            except OSError:
                pass
        self.process.wait()


class Writer(_Piped):
    """A file object that encrypts what it gets into blocks of the output. Only finish() makes the export complete."""

    def __init__(self, output, keys: Keys) -> None:
        self.output = output
        super().__init__(keys, "-e")

    def _move(self) -> None:
        pipe: Any = self.process.stdout
        number, block = 0, pipe.read(BLOCK)
        while True:
            following = pipe.read(BLOCK) if len(block) == BLOCK else b""
            last = not following
            if last and self.process.wait():
                raise EncryptionError("openssl could not encrypt the export.")
            self.output.write(struct.pack(">I", len(block) | (LAST if last else 0)))
            self.output.write(block)
            self.output.write(_tag(self.keys, number, last, block))
            if last:
                return
            number, block = number + 1, following

    def write(self, data) -> int:
        pipe: Any = self.process.stdin
        try:
            return pipe.write(data)
        except (BrokenPipeError, ValueError):
            self.thread.join()
            self._fail()
            raise EncryptionError("openssl ended before the export was complete.") from None

    def flush(self) -> None:
        pass

    def finish(self) -> None:
        pipe: Any = self.process.stdin
        try:
            pipe.close()
        except BrokenPipeError:
            pass
        self.thread.join()
        self._fail()


def _exactly(stream, size: int) -> bytes:
    parts = []
    while size and (data := stream.read(size)):
        parts.append(data)
        size -= len(data)
    if size:
        raise EOFError("the encrypted data ends early")
    return b"".join(parts)


def _block(stream, keys: Keys, number: int) -> tuple[bytes, bool]:
    length = struct.unpack(">I", _exactly(stream, 4))[0]
    last, length = bool(length & LAST), length & ~LAST
    if length > BLOCK:
        raise EncryptionError("The encrypted data of the export is damaged.")
    data = _exactly(stream, length)
    if not hmac.compare_digest(_exactly(stream, TAG), _tag(keys, number, last, data)):
        if number == 0:
            raise WrongPassword("The export password does not open this export, or the export was changed.")
        raise EncryptionError("The encrypted data of the export was changed or damaged.")
    return data, last


def opens(stream, keys: Keys) -> bool:
    """Whether the keys fit the first block."""
    try:
        _block(stream, keys, 0)
    except WrongPassword:
        return False
    return True


class Reader(_Piped):
    """A file object with the decrypted data. Only checked blocks reach it, and its end is the end of the export."""

    def __init__(self, source, keys: Keys) -> None:
        self.source = source
        super().__init__(keys, "-d")

    def _move(self) -> None:
        pipe: Any = self.process.stdin
        number, last = 0, False
        while not last:
            data, last = _block(self.source, self.keys, number)
            pipe.write(data)
            number += 1
        if self.source.read(1):
            raise EncryptionError("Something follows the encrypted data of the export.")
        pipe.close()

    def read(self, size: int = -1) -> bytes:
        pipe: Any = self.process.stdout
        data = pipe.read(size)
        if size and not data:
            self.thread.join()
            self._fail()
            if self.process.wait():
                raise EncryptionError("openssl could not decrypt the export.")
        return data
