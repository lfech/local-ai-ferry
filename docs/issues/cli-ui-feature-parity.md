# CLI and Luntu UI feature parity

[Project overview](../../README.md) · [Issues](issues.md) · [Resolutions](resolutions.md) ·
[CLI reference](../loaf/cli-help.md)

## Verdict

Everyday operation is possible from both sides. Two areas differ: only Luntu changes settings and pins image
versions through dedicated controls, and only Luntu has dedicated screens for research data and training, which
the CLI reaches through `loaf research api`. Host installation and maintenance stay on the command line.

## Matrix

| Area | `loaf` | Luntu |
| --- | --- | --- |
| Service control | `run`, `stop`, `restart` | Overview: start, stop, recreate |
| Online/offline mode | `run online`, `run offline` | Overview |
| Serving on CPU or GPU | `--cpu` | Overview: Serving device |
| Images | `build`, `upgrade`, `docker ps`, `docker rm NAME` | Images: build, rebuild, upgrade, delete |
| Image versions (pins) | None | Images: Version |
| Volumes | `docker ps`, `docker rm NAME` | Volumes: list, delete |
| Leftovers and build cache | `docker prune [--cache]` | Images and Overview: cleanup actions |
| Models | `download`; `model list`, `download`, `import`, `export`, `rename`, `rm` | Models: download, restore defaults, local import and export, rename, delete |
| Configuration | `config list` (read only) | Configuration: edit, save for later, save and apply |
| Secrets | `secrets`, `-v`, `encrypt`, `renew` | Secrets: show, copy, renew; encryption prompt |
| Accounts | `research ui-account`: create, new password, role, rename, block, remove | Account panel: the same and single permissions; own password |
| Exports | `export` (`--verify`, `--remove`), `import` (`--replace`), `inspect` | Exports: new, restore, delete, info, verify |
| Activity and audit | `activity` | Activity, with each command's output |
| Readiness | `status` | Overview |
| Research jobs | `research jobs`, `wait`, `cancel` | Jobs |
| Publishing to chat | `research list`, `export`, `keep`, `measure` | Publish to Chat |
| Research data and training | `research api` | Projects, datasets, training, evaluation |

## Deliberate boundaries

- Host installation and maintenance are CLI only: `setup`, `install`, `package`, `clean`, `version`, `docs`,
  `completion`, `integration` and `test`.
- Transfer options that concern the host's files are CLI only: `--sha256`, an archive from standard input,
  `--with-project` and `import --delete`.
- Luntu takes local model files from the project folder and writes model exports only below `data/model-exports`.
- Only the host restores a source checkout (`loaf import source`): the command guard sees the project's code read-only.
- The volume of the settings database cannot be deleted from either side's single-resource removal.

## Open author decisions

- May scripts change settings and pin image versions? The dedicated controls are only in Luntu, while
  `loaf research api` can still send `config.*` commands.
- Shall Luntu show service logs? The CLI follows them with `-a`; Luntu shows the output of its own commands.
