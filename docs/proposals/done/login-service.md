# Proposal: specification changes for the login service and the settings review

[Development record](../../records/development.md) · [Architecture](../../specification/architecture.md) ·
[ToDo](../../specification/todo.md)

The login service from 2026-12-05 is implemented and verified. The specification was not changed, because it
needs the author's approval. This page lists the statements that now differ from the code and proposes text for
each. It also lists the setting renames that the settings review found but did not apply.

## 1. Architecture: the login profile

The login service changes three statements in [Architecture](../../specification/architecture.md).

**a. Profile table** under *Model storage and serving*: add a row.

> | `login` | `login` (Rauthy) | Internal `login` network, whose subnet `[login] subnet` lies outside the private ranges, shared with both WebUI services, Langfuse and OpenLIT; the service joins it under the alias `[login] host`. A `login-publish` bridge without IP masquerading carries its published port. |

**b. Published ports.** *"WebUI is the only service with a published host port."* has not been true since
Langfuse and OpenLIT got their UI ports. Proposed text:

> WebUI publishes the only host port of the serving profiles. The enabled Langfuse, OpenLIT and login services
> and a configured research controller port publish their own, by default on loopback.

**c. Sign-in.** Add a paragraph after the WebUI paragraph:

> With `[login] enabled = true`, Rauthy is the one source of accounts. Open WebUI, Langfuse and OpenLIT sign in
> through OpenID Connect at `https://[login] host:[login] port/auth/v1` and offer no password sign-in of their
> own. The role `admin` or `user` in the login service decides the Open WebUI role. Browsers and containers use
> the same URL: browsers through a hosts entry and the published port, containers through the network alias. A
> certificate authority that loaf creates and limits to `[login] host` signs the service certificate. OpenLIT
> accepts only its Okta provider and only issuers that resolve to public addresses, so loaf patches two places
> in OpenLIT's image at build time and fails the build when a new release no longer matches.

## 2. ToDo item 1

The item asked for a plan with Open WebUI as the single source of truth. The author chose Rauthy instead
(answers: *Pinned Rauthy*, *one login for all*). If the author accepts the result, the item can be removed from
the ToDo.

## 3. Settings review

Goal: no setting whose name or value can be misread. Changes that were applied:

| Change | Reason |
| --- | --- |
| `[research.controller] api_port` and `api_bind_address` became `port` and `bind_address` | Every other section that publishes a port uses `port` and `bind_address`. An old key fails with *"[research.controller] api_port is now [research.controller] port."* |
| The header *General section* in `config.ini` became *Images, online profile and transfer section* | "General" did not say which settings follow it. |
| `[login]` uses the names of the other service sections (`enabled`, `port`, `bind_address`, `secret_file`, `include_in_backup`) | One name per meaning. |

The following renames would remove ambiguities as well, but they change released settings, and the
specification names the first one. They were not applied.

| Current | Proposed | Why |
| --- | --- | --- |
| `[launcher] docker_env_enable` | `[launcher] docker_env` | `_enable` is the only boolean suffix besides `api_keys_enable`; all others read as a noun with true or false. |
| `[webui] api_keys_enable` | `[webui] api_keys` | As above. |
| `[webui] disable_startup_config_sync = false` | `[webui] startup_config_sync = true` | A negated switch whose default is false reads as a double negative. |

Each rename would keep the old key for one release with the same hint as the controller keys. Decide which, if
any, to apply.

## 4. Open finding

OpenLIT still shows its password form with the login service, although it refuses every password. See the
[active issues](../../issues/issues.md).

## 5. AGENTS.md

The documentation map has no row for the login service. Proposed row: *Login service: one sign-in for Open
WebUI, Langfuse and OpenLIT* → [Open WebUI](../../open-webui.md#one-sign-in-through-the-login-service).
