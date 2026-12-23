# Encrypted secrets

[Project overview](../../../README.md) · [Requirements](../../specification/requirements.md) · [Issues](../../issues/issues.md)

Status: implemented in v0.14.0 (`loaf secrets encrypt`, Luntu's Seal dialog, banner and form, `vault.py`). The specification
wording below was not adopted: the proposed CFG-10 and the changes to CFG-5, CFG-7, CTL-9 and RUI-3 are not in
[requirements.md](../../specification/requirements.md) and await the author's approval.

Requested by the author on 2026-12-22. This document holds the design, its limits and the wording that it proposes for
the specification.

## Request

Luntu seeds a deployment with generated secrets in its settings database. As long as they are stored in plain text, whoever
reads that database has every one of them. After the first start Luntu therefore asks its administrator to write the
password of `admin` down and to enter it once more. From then on the other secrets are encrypted with that password.

## Design

One password, two independent derivations:

| Use | Derivation | Stored |
| --- | --- | --- |
| Sign-in | scrypt with the account's salt | the hash, as before |
| Encryption | scrypt with a second random salt | the salt only; the result is never stored |

1. **Confirming** checks the entered password against the sign-in hash, creates a key pair, encrypts every secret for the
   public key, encrypts the private key with the second derivation and deletes the stored first password. It is one
   database transaction.
2. **Writing needs no password.** A renewed secret, or one that a newer release adds, is encrypted with the public key. No
   plain value enters the database again, and starts, upgrades and renewals stay unattended.
3. **Reading needs the password.** Showing or copying a value in Luntu and `loaf secrets -v` ask for it each time. Nothing
   keeps the opened key.
4. **Services keep their own copy.** Each service mounts one folder with only the values that it needs, so that the host can
   restart it without a person. OpenLIT and ClickHouse get such folders too; until now their values were in the containers'
   environment, which `docker inspect` shows.
5. **The guard mounts less:** the settings folder and its own three keys instead of the whole `luntu` volume.
6. **Passwords bypass the web app.** The sign-in gate sends every request that carries a password or answers with one or
   with a shown value straight to the guard: confirm, show, change the own password, create an account, reset a password.
7. **Changing the password** encrypts the private key again, together with the new sign-in hash.
8. **A lost password loses no secret, but only the host can help.** `loaf research ui-account admin` sets a new one. The
   secrets then return from the services' copies, unencrypted, and Luntu asks for confirmation again. Deleting the account
   that confirmed with the CLI, or a restore that drops it, does the same. Luntu itself refuses to reset or delete that
   account while the secrets are encrypted, for every administrator: otherwise whoever controls the web app or a second
   administrator account could undo the encryption without knowing the password.

The cryptography is libsodium through PyNaCl (`SealedBox`, `SecretBox`), pinned by hash in the Luntu image, and
`hashlib.scrypt` with N = 65536, r = 8, p = 1. The host CLI stays free of dependencies: it calls the image.

## What it protects

| Somebody obtains | Before | After |
| --- | --- | --- |
| The settings database or a copy of it | Every secret | No secret; an offline attack on the administrator's password |
| A copy of the whole `luntu` volume | Every secret | Every secret, from the services' copies |
| Control of the Luntu web app | Its own three service keys, and every password change and shown value passing through it | Its own three service keys |
| Read access to files in the command guard | Every secret | Settings and the guard's own three keys |
| The guard's Docker socket, or root on the host | Every secret | Every secret, from the services' copies ([issue 32](../../issues/issues.md)) |

A web app under foreign control can still show a false password form, because it serves the pages, and it can act with the
permissions of whoever uses it. The rows with the services' copies cannot change while services start without a person.

## Who is asked

The account `admin`; if it no longer exists or is no administrator, every administrator. After each sign-in a dialog asks,
and a banner stays on the Configuration page until it is closed or the secrets are encrypted. Both can be postponed.

## Proposed specification changes

- **CFG-5**, add: "After the administrator has confirmed the Luntu password (CFG-10), the database holds secrets only
  encrypted; each service reads its own values from a folder that no other service mounts."
- **CFG-7**, add: "encrypted values also need the Luntu administrator's password; `loaf secrets encrypt` confirms it from
  the host."
- **CFG-10**, new: "Until the secrets are encrypted, Luntu asks its administrator after every sign-in, and on the
  Configuration page in a banner that can be closed, to write down the Luntu password and to enter it again. Doing so
  encrypts every secret with a key derived from that password with a salt of its own. New and renewed secrets are encrypted
  without the password. Only the host can replace that
  password without the old one or delete the account; that returns to the unencrypted state and Luntu asks again."
- **CTL-9**, add: "a shown value needs the administrator's password once the secrets are encrypted."
- **RUI-3**, change: "the first password of `admin` is listed with the secrets until it is changed or the secrets are
  encrypted."
