# Verification guide

[Project overview](../README.md) · [Development](development.md) · [Verification record](../records/verification.md)

Tests are basic regression tests for now. Add one when a defect is fixed or
when a result would be silently wrong without it.

## Run the fast suite

```bash
cargo test --release
```

The tests are next to the code they check, in `#[cfg(test)]` modules. They use
small random matrices and a tiny model that is built in memory, so they need no
download and no GPU.

The same tests and six quick checks on the real model, callable from the program:

```bash
lotse-lab test            # about half a minute on a GPU
lotse-lab test --badges   # also updates the badges in the README
```

## What a test should check

- A closed form against a direct computation.
- A gradient against finite differences.
- A property that must hold, for example that a later token cannot change an earlier state.

## Checks with the real model

`lotse-lab test` compares predictions with the Hugging Face implementation, checks that a rotation keeps the
function, and compares predicted with measured collateral. For more than that, run an experiment. Both need `bash scripts/fetch_data.sh`,
and for the GPU also `bash scripts/fetch_cuda.sh` and `source scripts/env.sh`.
Start with `lotse-lab subspaces words`, then `run --development` with few
seeds, in an `--out` folder of your own. [CLI reference](../cli-help.md)

Check values, not only the exit status: finite numbers, separate context splits
and the same result for the same seed. Report a skipped prerequisite as skipped
with its reason, never as a pass. Keep evidence from random matrices apart from
evidence from the real model.
