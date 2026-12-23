"""The encryption of the deployment's secrets with an administrator's password (docs/proposals/done/secret-encryption.md).

Every secret is sealed for a public key, which needs no password. The private key is encrypted with a key that scrypt
derives from the password and a salt of its own, so that the sign-in hash says nothing about it. PyNaCl is part of the
Luntu image and imported only when it is used: the host CLI calls that image and stays without dependencies.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Mapping

from . import accounts

# Between the name of a secret and its value, which are sealed together: a value in another secret's row is refused.
SEPARATOR = b"\0"


class StoreError(RuntimeError):
    """The settings database cannot be read or changed."""


class VaultError(StoreError):
    """The encrypted secrets cannot be used."""


class WrongPassword(VaultError):
    """The password does not open the encrypted secrets."""


def _nacl():
    try:
        from nacl import exceptions, public, secret
    except ImportError as exc:
        raise VaultError("PyNaCl is missing, which encrypts the secrets.") from exc
    return public, secret, exceptions.CryptoError


def _text(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _derive(password: str, vault: Mapping) -> bytes:
    return hashlib.scrypt(password.encode(), salt=base64.b64decode(vault["salt"]), n=vault["n"], r=vault["r"], p=vault["p"],
                          dklen=32, maxmem=accounts.SCRYPT_MEMORY)


# Encrypt a private key with a password and a new salt.
def _lock(private, password: str) -> dict:
    _, secret, _ = _nacl()
    vault = {"salt": _text(secrets.token_bytes(16)), "n": accounts.SCRYPT_N, "r": accounts.SCRYPT_R, "p": accounts.SCRYPT_P}
    return {**vault, "public": _text(bytes(private.public_key)),
            "private": _text(bytes(secret.SecretBox(_derive(password, vault)).encrypt(bytes(private))))}


def create(password: str) -> dict:
    """A new key pair, as the columns of the vault table: salt, scrypt parameters, public key, encrypted private key."""
    public, _, _ = _nacl()
    return _lock(public.PrivateKey.generate(), password)


def unlock(vault: Mapping, password: str):
    """The private key of a vault, or WrongPassword."""
    public, secret, crypto_error = _nacl()
    try:
        private = public.PrivateKey(secret.SecretBox(_derive(password, vault)).decrypt(base64.b64decode(vault["private"])))
    except crypto_error:
        raise WrongPassword("The password is wrong.") from None
    if _text(bytes(private.public_key)) != vault["public"]:
        raise VaultError("The key of the encrypted secrets was changed. Give the account a new password with "
                         "'loaf research ui-account'.")
    return private


def relock(vault: Mapping, current: str, new: str) -> dict:
    """The same key pair behind another password."""
    return _lock(unlock(vault, current), new)


def seal(vault: Mapping, name: str, value: str) -> str:
    """Encrypt a value for its secret's name; the password is not needed."""
    public, _, _ = _nacl()
    box = public.SealedBox(public.PublicKey(base64.b64decode(vault["public"])))
    return _text(bytes(box.encrypt(name.encode() + SEPARATOR + value.encode())))


def unseal(private, name: str, sealed: str) -> str:
    """The value of a sealed secret, or VaultError when it was changed or belongs to another secret."""
    public, _, crypto_error = _nacl()
    try:
        stored, _, value = public.SealedBox(private).decrypt(base64.b64decode(sealed)).partition(SEPARATOR)
    except (crypto_error, ValueError):
        stored = None
    if stored != name.encode():
        raise VaultError(f"The encrypted value of {name} was changed. 'loaf secrets renew {name}' creates a new one.")
    return value.decode()
