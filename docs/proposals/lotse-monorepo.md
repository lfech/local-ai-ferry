# Lotse in the loaf repository: one tree, one history, no vendoring

[Project overview](../../README.md) · [Lotse in Luntu](done/lotse-in-luntu.md) · [Next milestone](next-milestone.md) ·
[Test selection](done/test-selection.md)

**Status (2027-01-01, after v0.18.0):** partly done, differently than planned. Lotse's documentation is in
[`docs/lotse/`](../lotse/README.md); its Python package stays vendored in `python-package/src/loaf/data/lotse/`; the
GitHub repository is archived, not deleted. The history import, the `lotse/` folder and the engine's move are open.
[What was done and what is left](#status-after-v0180)

2027-01-01 · **System engineer decision, for the author's review.** The decisions below are the system engineer's.
None of them changes the specification or an author decision; where one would have to change, it is listed under
[questions](#questions-for-the-author) with a default. **V** = verified in the trees or at a cited source, **A** =
assumption.

The author's order: "integrate into loaf … Then commit, push with gh all, delete lotse repo. The docs and README.md go
into the lotse directory in loaf. Merge the files like licenses."

## 1. Facts this design rests on (V)

- Lotse: `/prj/lotse`, branch `lotse` (7 commits, `ed79e73` … `7860d82`; `main` = `ed79e73` is its ancestor), 154
  tracked files, 2.6 MiB of history. 6 of 7 commits are GPG-signed. Lotse's docs and loaf's AGENTS cite commit ids 19
  times (`9ff052b` 11×, `7860d82` 7×). GitHub `lfech/lotse`: private, branches `lotse` and `main`, no issues, PRs,
  releases, wiki, pages or forks. gh's token has `repo`, not `delete_repo`.
- **Uncommitted work in both checkouts**: Lotse has 46 modified or deleted and 9 new files (`evaluator.py`,
  `packs.py`, `overlay.py`, `fetch_packs.*`, reports); `/prj/loaf-lotse` has 29 modified files.
- The vendored copy `python-package/src/loaf/data/lotse/lotse` **differs** from Lotse's working tree in at least 10
  files; `release.json` says `commit: null`. `pyproject.toml` packages only `lotse/*.py` and `lotse/modules/*.py`, so
  **`shims/` is missing from the wheel and the Debian package** today (a bug independent of this plan).
- `data/` is 58 GB on the same file system as `/prj/loaf*` (device 2096). Six experiment scripts and possibly run
  manifests name `/prj/lotse/data` and `/prj/lotse/python-package/src` absolutely.
- `LICENSE.txt` of both repositories is byte-identical (BSD-3-Clause, same holder). `.claude/agents`, `.codex` are
  identical; `.kilo/kilo.jsonc` differs only by loaf's `"ui-developer": "allow"`.
- Lotse's scripts resolve everything from their own root (`$root/data`, `.cargo/config.toml`: `target-dir =
  "data/target"`), so they work unchanged below `lotse/`.
- Precedent: `python-package/README.md` and `python-package/THIRD_PARTY_NOTICES.txt` are already symlinks to the root,
  followed by setuptools (wheel), `tar -ch` (local release build) and `git archive` (tag build).
- Requirement ids collide: both specifications use `SYS-`, `GEN-`, `EXP-`.
- `git subtree` is installed (git 2.47.3); `git filter-repo` is not.

## 2. Target layout

```
/                              loaf root, one repository
├── AGENTS.md                  merged: loaf's file plus a "Lotse (lotse/)" part (areas, locks, role rules)
├── LICENSE.txt                one copy (identical text); lotse/LICENSE.txt removed
├── THIRD_PARTY_NOTICES.txt    merged, deduplicated (section 4)
├── SECURITY.md                loaf's text plus a section "Lotse" (downloads, plugins, experiment outputs)
├── .gitignore                 + /lotse/data  + /lotse/target
├── .claude/ .kilo/ .codex/    one set, loaf's (Lotse's copies removed)
├── .github/workflows/verify.yml   + Lotse job (cargo test, host unit tests)
├── python-package/src/loaf/data/lotse  ->  ../../../../lotse/python-package/src/lotse   (symlink, tracked)
└── lotse/
    ├── README.md, docs/       Lotse's own README, specification, records, issues, proposals, reports, cli-help, badges
    ├── Cargo.toml, Cargo.lock, .cargo/config.toml, src/    standalone crate, no root workspace
    ├── python-package/        src/lotse, tests
    ├── scripts/, examples/
    └── data  ->  /prj/lotse/data   (untracked, ignored; never committed)
```

- **Cargo**: the crate stays a standalone package in `lotse/`; loaf has no Rust, and a root workspace would move
  `target/` and `Cargo.lock` to the root. Cargo reads `.cargo/config.toml` from the **current directory** upwards, not
  from `--manifest-path`, so every cargo command runs with `cd lotse`; `/lotse/target` is ignored as a safeguard.
- **Ignore rules** have no trailing slash: `/lotse/data/` would not match a symlink, and the link would show as an
  untracked file in `loaf export` source archives.
- **AGENTS.md**: one root file, not a nested `lotse/AGENTS.md`. The team, tiers, dispatch and hand-back sections are
  the same text in both today; Lotse adds its areas (engine, Lotse Python, experiments), its locks
  (`/tmp/lotse-docker.lock`, one cargo build, `CARGO_BUILD_JOBS=4`), the host line and its role rules, with paths
  prefixed `lotse/`. The Specification and Records tables gain Lotse's rows. Rationale link:
  `lotse/docs/proposals/agent-dispatch.md`.
- **Specification and records stay separate** under `lotse/docs/`: they hold other content (experiments, thresholds,
  the engine), and "one writer per record" stays simple. loaf's LTS-* stay in loaf's requirements (the ferry side).
  A cross-reference to a Lotse id always links to `lotse/docs/specification/requirements.md`.
- `lotse/docs` is outside `tests.test_documentation`'s `docs/` scan; its link check is extended to `lotse/README.md`
  and `lotse/docs/**/*.md`, and broken links are fixed. loaf's README guide table gains one row: Lotse →
  `lotse/README.md`.

## 3. History: `git subtree add` without `--squash`

`git subtree add --prefix=lotse /prj/lotse lotse` makes one merge commit whose second parent is Lotse's unchanged tip,
so all 7 (8 with the WIP commit) original commits enter loaf **with their ids and GPG signatures intact**
([git-subtree(1)](https://man.archlinux.org/man/git-subtree.1.en): without `--squash` the full history is kept).
`git filter-repo --to-subdirectory-filter lotse` plus `merge --allow-unrelated-histories` gives nicer path history
(`git log -- lotse/src/lib.rs` reaches the first commit), but it rewrites every id and drops the signatures; it then
needs an old-to-new commit map for the 19 citations ([Sourcegraph](https://sourcegraph.com/blog/monorepo-migration),
[Netlify](https://www.netlify.com/blog/migrating-git-from-multirepo-to-monorepo-without-losing-history/)), and it is
not installed. With 8 commits the cost of subtree's weaker path history is small: older history of a file is
`git log <merge>^2 -- src/lib.rs`, noted once in `lotse/README.md`. **Decision: subtree add.**

## 4. Replacing the vendoring

- `python-package/src/loaf/data/lotse` becomes a tracked symlink to `lotse/python-package/src/lotse`. `loaf.lotse`:
  `PACKAGE_DIR = assets.DATA_DIR / "lotse"`; `pin()` computes version (`__version__`) and MS-SWIFT version (`SWIFT`)
  with `ast` (the `literal()` of `vendor-lotse.py` moves there) and the SHA-256 with `tree_digest`; `verify()` goes.
  Luntu's install still writes a `release.json` with these values **into the training volume**, so the run manifest
  (LTS-4) and workers keep version and SHA-256.
- `pyproject.toml`: `"data/lotse/**/*.py"` replaces the two globs (fixes the missing `shims/`).
- Removed (pre-v1.0.0, no compatibility): `scripts/vendor-lotse.py`, `data/lotse/release.json`, the vendored copy,
  and the tests of pin and vendoring. The `loaf/swift` image is unchanged: Lotse still reaches workers through the
  volume copy (LTS-2). The Lotse engine build stays manual (`cd lotse && source scripts/env.sh && cargo build
  --release --features cuda`, copied to `[luntu] lotse_engine_dir`).
- `loaf cleanup` does not walk `lotse/` and `os.walk` does not follow the symlinks (V, `cleanup.py`); the source export
  lists only tracked and non-ignored files and stores links as links (V, `transfer.checkout_paths`). Both are
  re-checked in the gate, because `lotse/data` points at the 58 GB.

**Tests** (aligned with [test selection](done/test-selection.md): groups by subject, parts by need). Lotse's
`python-package/tests` package is also called `tests` and has modules named like loaf's (`test_config`, `test_cli`),
so `loaf test` runs it in a subprocess with `cwd lotse/python-package` and reads per-test times back (JSON), so that
`--max-runtime` and the badges work.

| Group | Source | Part |
| --- | --- | --- |
| `lotse` (exists) | loaf's `test_lotse`, `test_luntu_lotse` | baseline |
| `lotse-python` (new) | Lotse's unit tests on the host Python (torch tests skip) | baseline, `slow` above 0.5 s |
| `lotse-python` | the same suite inside `loaf/swift` on the CPU (today `scripts/test-python.sh`) | `cpu` |
| `lotse-python` | the end-to-end MS-SWIFT runs (`--swift`, `RUN_SWIFT_TESTS=1`), under the GPU lock | `gpu` |
| `lotse-engine` (new) | `cargo test --release` in `lotse/` | new part `rust` (needs a Rust toolchain) |
| `lotse-engine` | `cargo test --release --features cuda`, under the GPU lock | `gpu` |

Stable cargo reports no per-test times, so a cargo run is one selection unit with one measured time. CI
(`verify.yml`) gets a job that runs `loaf test lotse-python` and `loaf test rust` with a pinned Rust toolchain action.
`scripts/test-python.sh` is removed once `loaf test` covers its three uses.

## 5. Data and retiring Lotse

- **The 58 GB stay where they are, at `/prj/lotse/data`.** Moving them would break the absolute paths in recorded
  experiment scripts and run manifests, which must not be rewritten. Each checkout that works on Lotse links
  `lotse/data -> /prj/lotse/data` (same file system; `data/target`, CUDA tools and models are then shared).
- "Delete the Lotse repository" means: (1) the GitHub repository `lfech/lotse`, (2) the Git repository and the
  tracked files of `/prj/lotse`. It never means `rm -rf /prj/lotse`: afterwards `/prj/lotse` holds only `data/`.
- Safety net before deleting anything: `git bundle create /prj/lotse/data/lotse-final.bundle --all` (about 3 MB,
  inside the kept data) and GitHub's proof that loaf contains Lotse's tip.

## 6. Steps

Owner per step: team lead unless named. Each step has its check; stop at a failed check.

1. **Freeze.** Confirm that no agent works in `/prj/lotse` or `/prj/loaf-lotse` and no GPU job writes to
   `/prj/lotse/data`. Check: `git -C /prj/lotse status --porcelain` and the GPU lock are idle.
2. **Commit Lotse's work** on branch `lotse` (signed; if gpg is locked, the author unlocks or approves an unsigned
   commit). Push it: `/prj/scripts/bin/gh-push /prj/lotse lotse`. Check: `gh api repos/lfech/lotse/branches/lotse
   --jq .commit.sha` equals `git -C /prj/lotse rev-parse HEAD`; `git status --porcelain` is empty.
3. **Commit loaf's work** on `lotse-integration` (same rule). Check: clean tree.
4. **Bundle**: `git -C /prj/lotse bundle create /prj/lotse/data/lotse-final.bundle --all` and `git bundle verify` it.
5. **Reconcile the vendored copy**: `diff -r python-package/src/loaf/data/lotse/lotse /prj/lotse/python-package/src/lotse`.
   Every change that exists only in the vendored copy is ported to Lotse first (developer backend, in `/prj/lotse`,
   committed and pushed as in step 2), else it is lost in step 8. Check: the diff shows only Lotse-newer changes.
6. **Import**: `cd /prj/loaf-lotse && git subtree add --prefix=lotse /prj/lotse lotse`. Check:
   `git merge-base --is-ancestor <lotse tip> HEAD`; `git log --show-signature -1 9ff052b` still verifies;
   `git diff --stat <lotse tip> HEAD:lotse` is empty.
7. **Link the data**: `ln -s /prj/lotse/data /prj/loaf-lotse/lotse/data`; `.gitignore` gains `/lotse/data` and
   `/lotse/target`. Check: `git status --porcelain` is empty; `git check-ignore lotse/data` prints it.
8. **Merge the root files** (one commit, documentation writer plus team lead): remove `lotse/LICENSE.txt`,
   `lotse/.gitignore`, `lotse/.claude`, `lotse/.kilo`, `lotse/.codex`; merge `lotse/SECURITY.md` and
   `lotse/AGENTS.md` into the root files (section 2) and remove them; merge `lotse/THIRD_PARTY_NOTICES.txt` into the
   root file and remove it: Liger-Kernel once (loaf's entry, plus Lotse's use of it); NVIDIA CUDA 13.0 of
   `fetch_cuda.sh` under 1.2 with the URL `https://docs.nvidia.com/cuda/eula/index.html` that Luntu's license page
   already lists; models, data sets, evaluation packs and Rust crates in a new section "3. Lotse development and
   experiments (not part of a deployment)". `test_luntu_license_page_follows_the_repository_license_files` reads the
   file up to that heading (or Luntu's page gains the rows, question Q3). Check: `tests.test_package`,
   `tests.test_documentation` pass.
9. **Replace the vendoring** (developer backend): symlink `python-package/src/loaf/data/lotse`; `loaf/lotse.py`
   computes the pin; `pyproject.toml` glob `data/lotse/**/*.py`; delete `scripts/vendor-lotse.py` and the vendored
   files; adapt `test_lotse`, `test_luntu_lotse`, `test_package`. Check: `pip wheel ./python-package` then the wheel
   lists `loaf/data/lotse/shims/swift.py` and `loaf/data/lotse/__init__.py`, and `unzip -l` shows no symlink; an
   installed wheel installs Lotse into a test volume (`test_lotse` install test) with the same SHA-256 as the tree;
   `mock/lotse-manifest.json` equals `python -m lotse manifest`. If setuptools does not follow the directory link,
   stop and return to the system engineer (fallback: copy in a `build_py` step).
10. **Fix paths** (documentation writer, explorer for the inventory): `grep -rn "/prj/lotse\|vendor-lotse\|release.json"`
    outside `lotse/docs/records`, `lotse/docs/reports` and `lotse/data`; update AGENTS.md, `docs/luntu/research.md`,
    `lotse-in-luntu.md`, `next-milestone.md` (F2 and L3 change: no vendoring, Lotse tags become `lotse-vX.Y.Z` in
    loaf), Lotse's README and proposals. Records and reports keep their historical paths; a one-line note in
    `lotse/README.md` says that `/prj/lotse/…` in them now means `lotse/…`, and how to read the older history.
11. **Tests and CI** (after test selection's runner lands, developer backend): groups `lotse-python`, `lotse-engine`,
    part `rust`, the subprocess runner; CI job. Until then the Lotse suites run by their scripts from `lotse/`.
    Check: `loaf test` baseline green; `loaf test lotse-python cpu`, `cd lotse && cargo test --release` green;
    `gpu` under the lock.
12. **Gate** (fresh verification): baseline, the Lotse suites, a wheel and a Debian install with a Luntu training step
    with modules, `loaf export` of the source with `lotse/data` present (the archive holds no `lotse/data` and stays
    small), `loaf cleanup --dry-run` does not list anything below `lotse/`. Record entries in loaf's development and
    verification records and a closing entry in `lotse/docs/records/development.md`.
13. **Push**: `/prj/scripts/bin/gh-push /prj/loaf-lotse lotse-integration`. Check:
    `gh api repos/lfech/local-ai-ferry/compare/<lotse tip>...lotse-integration --jq .status` is `ahead` (the tip is an
    ancestor) and `gh api repos/lfech/local-ai-ferry/commits/ed79e73` answers 200.
14. **Delete the GitHub repository** (the author, after step 13): `gh auth refresh -h github.com -s delete_repo`
    (interactive), then `gh repo delete lfech/lotse --yes`. Check: `gh repo view lfech/lotse` fails.
15. **Retire the local repository**: in `/prj/lotse`, remove the tracked files by list
    (`git ls-files -z | xargs -0 rm -f --`), then the remaining empty folders and `.git`, `.claude/worktrees`, and
    `__pycache__` folders, each by name. Check before: `git status --porcelain --ignored` lists nothing outside
    `data/` and `__pycache__`; after: `ls -A /prj/lotse` is `data`, and `du -sh /prj/lotse/data` is still 58 GB.
16. **Memory and notes**: the project-layout memory and `AGENTS.md` name `lotse/` in loaf and `/prj/lotse/data`.

## Questions for the author

- **Q1 Specification wording.** LTS-2 says "pinned by version and SHA-256, in its own release files", RES-2 "Lotse is a
  separate, pinned project that loaf only installs and mounts". Default: LTS-2 → "loaf carries Lotse from its
  `lotse/` directory; version and SHA-256 are computed from the files and recorded with each install"; RES-2 →
  "Lotse, a part of the repository with its own specification in `lotse/docs`". Approve or amend.
- **Q2 Requirement ids.** `SYS-`, `GEN-`, `EXP-` exist in both specifications. Default: keep them and always link the
  Lotse file; alternative: prefix Lotse's (`L-SYS-1`), a specification change.
- **Q3 Notices on Luntu's license page.** Default: Lotse's research downloads (models, data sets, packs, crates) go into
  a notices section that Luntu's page does not list, because no deployment carries them. Or list them on the page too.
- **Q4 Delete or archive** `lfech/lotse` on GitHub? Default: delete, as ordered, after step 13, with the bundle kept.
- **Q5 Data location.** Default: `/prj/lotse/data` stays, linked from each checkout. Alternative: rename to
  `/prj/lotse-data` (instant, same file system) and accept broken absolute paths in old experiment scripts.
- **Q6 Target branch.** Default: the import goes onto `lotse-integration` and reaches `main` with M0 (next-milestone
  F8). Or import straight into `main`?
- **Q7 Lotse releases.** Lotse had its own version (0.1.0, planned tag `v0.2.0`). Default: keep `__version__` in
  `lotse/python-package/src/lotse/__init__.py` and tag `lotse-vX.Y.Z` in loaf; or let Lotse follow loaf's version.
- **Q8 Unsigned commits.** If gpg is locked, may steps 2, 3 and 6 commit unsigned (`-c commit.gpgsign=false`)?
- **Q9 Rust in CI.** Add `cargo test --release` to `verify.yml` (time not yet measured, **A**: a few minutes)?

## Status after v0.18.0

Recorded 2027-01-01 with the docs reorganization of v0.18.0. It changes none of the decisions above; it says where
the tree stands, so that the steps can resume from there.

| Item of this plan | State |
| --- | --- |
| Lotse's docs and README in loaf | Done in another place: `docs/lotse/` instead of `lotse/docs/`, next to `docs/loaf/` and `docs/luntu/`. The pages are copied from the working tree of the Lotse repository at commit `fc7f5f9`, with its uncommitted changes to `README.md` and `issues/resolutions.md` and the new proposal `knowledge-gain.md`. Links to pages now point inside `docs/lotse/`, links to Python modules to the vendored copy, and links to other repository files to the archived repository at that commit. A note at the top of [Lotse's README](../lotse/README.md) says so. |
| Python package | Not moved. v0.18.0 ships the vendored copy in `python-package/src/loaf/data/lotse/`, pinned by `release.json` and written by `scripts/vendor-lotse.py` (section 4 stays open). |
| Rust engine, scripts, examples, tests | Not moved; they remain in the archived repository and in the local checkout. |
| History (`git subtree add`, section 3) | Not done. |
| Repository `lfech/lotse` (Q4) | Archived and private, not deleted (author, 2027-01-01). Its data stays in the local checkout's `data/` (about 58 GB), outside loaf. |
| Licenses (the author's "merge the files like licenses") | Open: Lotse's `LICENSE.txt` and `THIRD_PARTY_NOTICES.txt` are linked from its README at the archived commit, not merged into loaf's files. |

Next, when the author resumes this plan: section 6 from step 2 on. Steps 1, 3 and the `lotse-integration` branch
no longer apply, because that branch is merged into `main`; the import (step 6) then targets `main`, and step 8 keeps
the docs in `docs/lotse/` instead of `lotse/docs/`. Step 14 is replaced by the archive.

