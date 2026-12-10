# Development resolutions

[Development workflow](../specification/development.md) · [Active issues](issues.md) · [Development record](../records/development.md)

## Problem fix decisions

1. Partial research restore (2026-12-05): roll back the research volumes that the failed restore
   created. Volumes that existed before the restore are never touched.
2. Export stops serving, I4 (2026-12-10): `loaf research export` stops chat serving for the import and then
   restarts the profile that was running before.
3. MS-SWIFT web UI, I5 (2026-12-10): confine the UI to its own `ui/` folder of the training volume, never read
   release records from there, give it the GPU and the read-only datasets, and document the local-user risk.
4. Research command names, I9 (2026-12-10): `loaf research export RUN --as CHAT` makes the GGUF chat model,
   `loaf research archive` writes a controller run archive, and `loaf research list` shows controller runs and
   training outputs together.
5. Web UI datasets, I10 (2026-12-10): the web UI sees the datasets of every settings layer, like the training
   commands. Done: loaf copies them into a read-only folder before each start of the UI.
6. Live research adapters (2026-12-10): remove the Ollama runner hook, the research dispatcher and controller, their
   key, staged recipes and run records, and the `research` and `research-runs` backup types. MS-SWIFT trains,
   evaluates and exports; `research compare` checks the export on Ollama. Older archives with those types are
   recovered with the previous release. Open decisions are taken the simplest way.
