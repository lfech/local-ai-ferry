<p align="center">
  <img src="icon.svg" alt="Lotse icon" width="112" height="112">
</p>

<h1 align="center">Lotse</h1>

<p align="center">
  <img src="badges/tests.svg" alt="unit test result">
  <img src="badges/license.svg" alt="BSD 3-Clause license">
</p>

<p align="center">
  Training modules that keep a model steady while it takes on new knowledge, and the training backends<br>
  that run them: MS-SWIFT, TRL and Lotse's own engine. Made for Luntu and <code>loaf</code> in <a href="https://github.com/lfech/local-ai-ferry">Local AI Ferry</a>.<br>
  Research code, not production software. Implemented with AI agents, see the <a href="#development-disclosure">disclosure</a>.
</p>

> **Lotse in Local AI Ferry.** These pages are Lotse's documentation, moved here from its own repository
> ([lfech/lotse](https://github.com/lfech/lotse/tree/fc7f5f95a985ed4d625346855d007de4f729326d), archived since
> 2027-01-01) and kept as they were there. loaf ships Lotse's Python package in
> [`python-package/src/loaf/data/lotse/`](../../python-package/src/loaf/data/lotse/), pinned and vendored by
> [`scripts/vendor-lotse.py`](../../scripts/vendor-lotse.py). Paths such as `python-package/`, `src/`, `scripts/`
> and `data/` in the quick start and the layout below name that repository, and links to its other files open it.
> [Lotse in loaf](../proposals/lotse-monorepo.md) plans the move of the rest.

A Lotse (German for a harbour pilot) takes a ship through narrow waters without running it aground. Lotse does the
same for fine-tuning and continued pre-training: each module replaces one step of the classical MS-SWIFT training loop
with a published method that loses less of what the model already knows. Every module can be switched off, and with all of them off a run is a plain
MS-SWIFT run. [The modules, the loop and the experiments](proposals/collateral-aware-training.md)

Lotse is a Python package (`python-package/`) that runs inside the `loaf/swift` image without changing it; the
first modules are implemented and in their screening experiments. There are three training backends:

| Backend | What it is | State |
| --- | --- | --- |
| `swift` (default) | MS-SWIFT | works |
| `trl` (optional) | TRL, in an image of its own | planned, not usable yet |
| `lotse` (opt-in) | the Lotse engine, Rust and CUDA (`src/`, crate `lotse-engine`) | in progress: one layer's LoRA linears; no training yet |

New here? [Modules, backends and engine](architecture.md) · [Backend plan](proposals/lotse-backend.md)

The project started with a study of controllable parameter subspaces, which is closed:
[proposal and results](proposals/done/controllable-subspaces.md).

## Quick start

### Lotse

Needs Docker, the `loaf/swift` image of Local AI Ferry (MS-SWIFT 4.6) and an NVIDIA GPU for real runs. Lotse is
mounted read-only into the image; nothing is built.

```bash
bash scripts/fetch_models.sh       # pinned Qwen3-0.6B and Qwen3-0.6B-Base
bash scripts/fetch_reference.sh    # pinned general reference text (cosmopedia, Khan Academy slice)
sh scripts/test-python.sh          # fast tests; --swift adds the end-to-end MS-SWIFT runs
docker run --rm --gpus all -v "$PWD/data:/work" -v "$PWD/python-package/src:/opt/lotse:ro" \
  -e PYTHONPATH=/opt/lotse --entrypoint python3 loaf/swift:latest \
  -m lotse train sft --config /work/lotse.json -- --model /work/models/Qwen3-0.6B --dataset /work/my.jsonl \
  --tuner_type lora --output_dir /work/runs/my-run
```

The configuration names the modules and the reference text; the arguments after `--` are those of `swift sft`
unchanged. Commands, configuration and modules: [Lotse reference](cli-help.md#lotse).

`--backend swift` is the default and the only backend that runs today ([options](cli-help.md#lotse)).

### Lotse engine

Needs Linux and a Rust toolchain. The default build is the CPU reference and needs no GPU; the build stays under
`data/`, which git ignores.

```bash
cargo test --release                # CPU reference and its gradients
bash scripts/fetch_cuda.sh          # project-local CUDA tools (no root)
source scripts/env.sh
cargo build --release --features cuda
```

Its checks and benchmark: [`lotse-engine`](cli-help.md#lotse-engine).

## Layout

| Path | What it holds |
| --- | --- |
| `data/` | Everything local and git-ignored: models, texts, CUDA tools, build output, results |
| `docs/` | Architecture, proposals, specification, records and issues (in loaf: `docs/lotse/`) |
| `src/` | The Lotse engine (Rust) and its `lotse-engine` program (`src/bin/`) |
| `python-package/src/lotse/` | Launcher, backend registry, shared measurement code |
| `python-package/src/lotse/modules/` | One file per training module |
| `python-package/src/lotse/shims/` | One shim per training backend |
| `python-package/tests/` | Lotse's Python tests (unittest) |
| `examples/plugins/` | Example admin plugin |
| `scripts/` | Downloads, the CUDA environment and the Python test runner |

`Cargo.toml` and `Cargo.lock` are in the root.

## Documentation

| File | What you will find |
| --- | --- |
| [Subspace study](proposals/done/controllable-subspaces.md) | Done: the original research proposal of the subspace topic and its results |
| [Architecture](architecture.md) | Modules, backends and engine |
| [Training proposal](proposals/collateral-aware-training.md) | Proposal: modular training methods published since June 2026 |
| [Retest R1](reports/r1.md) | Report: M17, M20, M21 and M7 retested in their regime |
| [Knowledge gain](proposals/knowledge-gain.md) | Proposal: how K1 measures, tests and switches on knowledge gain (generator-free and generator-based) |
| [Backend plan](proposals/lotse-backend.md) | The three training backends and the engine |
| [Agent dispatch](proposals/agent-dispatch.md) | How work is split among AI agents |
| [CLI reference](cli-help.md) | Every command and option |
| [Requirements](specification/requirements.md) | Binding design decisions |
| [Development](specification/development.md) | Workflow, rules for code and experiments, audit |
| [Testing](specification/testing.md) | What is tested and how |
| [To-do](specification/todo.md) | Goals of the next development cycle |
| [Development record](records/development.md) | Dated implementation milestones |
| [Verification record](records/verification.md) | Verification scope and findings |
| [Issues](issues/issues.md) | Active problems |
| [Resolutions](issues/resolutions.md) | Author decisions on the issues |
| [Agent instructions](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/AGENTS.md) | Roles and delegation for AI agents |
| [Security](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/SECURITY.md) | Reporting and handling of downloads |
| [Third-party notices](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/THIRD_PARTY_NOTICES.txt) | Model, data, crate and CUDA licenses |

## Development disclosure

AI models as agents have assisted with the implementation and verification. The
author decides the design and states no claim of correctness, safety, security
or fitness for any type of use.

## License

The project's own source is distributed under the [BSD 3-Clause license](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/LICENSE.txt).
The models, the data sets, the crates and CUDA carry [their own terms](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/THIRD_PARTY_NOTICES.txt).
