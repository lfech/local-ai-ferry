# Live LLM research: handoff

Handoff · 4 December 2026, about 14:40 CET · branch `llm-research`, last commit `3cb1808` (author), everything
below is **uncommitted** in the working tree · [To-do](llm-research-todo.md) ·
[Iteration report](llm-research-todo-report.md) · [Operating guide](../../research.md)

Read [AGENTS.md](../../../AGENTS.md) first. `docs/specification/` changes need the author's approval. The author
commits; commits need the author's GPG signature.

## The author's current request

1. Resolve the four gate 2 limitations:
   - Langfuse scores through the collector;
   - runner metrics to OpenLIT;
   - Open WebUI chat traces through the collector;
   - an OpenLIT dashboard.
2. Restructure the research settings. `[research] enabled` is the master switch. With `false`, loaf behaves as
   plain loaf: the Ollama image keeps the research hook, which passes runners through, and no dispatcher runs.
   With `true`, each service has a `[research.<service>]` section whose `enabled` is `false`, `true` (starts with
   `loaf run offline|online`) or `manual` (starts with `loaf run research`).
3. Langfuse and OpenLIT become **loaf-managed** services (author's choice). The external-destination settings of
   the previous session's `[telemetry]` section are dropped.
4. Clean up all experiment leftovers (see [Environment](#environment-to-clean-up)).
5. **Test everything**: the fast suite, the research Docker gate with the real Langfuse and OpenLIT, and the other
   Docker suites per `docs/specification/testing.md`. Then update the records and report. The author commits.

## Settings as implemented (working tree)

`config/config.ini`, which the package also reads through a symlink. The table rows are in
`docs/configuration.md`:

| Section | Keys |
| --- | --- |
| `[research]` | `enabled` (master, shipped `true`), `secret_file`, `recipes`, `include_in_backup` |
| `[research.controller]` | `enabled` (`manual`), `api_port`, `api_bind_address`, `include_runs_in_backup` |
| `[research.telemetry]` | `enabled` (`false`), `retry_seconds` (120, 5–3600) |
| `[research.langfuse]` | `enabled` (`false`), `port` (3200), `bind_address`, `secret_file` (`config/research-langfuse.env`), `include_in_backup` |
| `[research.openlit]` | `enabled` (`false`), `port` (3300), `bind_address`, `secret_file` (`config/research-openlit.env`), `include_in_backup` |

The previous `[research] api_port`, `api_bind_address`, `include_runs_in_backup` and `otlp_*` keys and the
`[telemetry]` section are gone. `config.py` maps a dotted section to the field prefix `research_controller_` and
so on. `docs/configuration.md` and its test regex accept dotted section names.

## Code state

All of this is done; the fast suite passes: `.venv/bin/python -m unittest discover -s python-package/tests -t
python-package -b` ran 488 tests, all passed, 63 skipped.

- **`research.py`**
  - `Component`/`COMPONENTS`: langfuse, openlit, telemetry, controller in start order, with services, builds,
    images and volumes; also `ALL_SERVICES` and `ALL_IMAGES`.
  - Selection: `mode`, `enabled`, `services(settings, *modes)`, `images`, `builders`, `problem` (cross-checks),
    `secret_files`.
  - Compose: `compose_variables` (secret file paths, Langfuse URL, controller OTLP and scores endpoints, collector
    destinations) and `compose_files`.
  - Lifecycle: `lifecycle_steps(start=...)` removes services that are off, then starts the selection with
    `--no-deps`. A stop stops `ALL_SERVICES`.
  - Secrets: `new_secrets` and `read_secrets` (env-file format).
  - Status and backups: `ready_lines`, `describe_modes`, `backup_types`, and `COLLECTOR_COUNTS`, which reads
    the collector metrics plus the relay counts.
- **`cli.py`**
  - `plan(..., research_start=, research_build=)`: services in mode `true` start with the serving profile, and
    every research service stops with a serving stop or restart.
  - `research_lifecycle` starts the services in mode `true` or `manual`.
  - `check_research_files` checks the key and the Langfuse and OpenLIT secret files.
  - Setup part `research-key` also creates the secret files of enabled Langfuse and OpenLIT
    (`setup.ensure_research_secrets`). It never replaces them, because the databases keep the first passwords.
  - `research.problem` is checked before Compose runs.
- **`compose.yml`**: under profile `research`, the services
  - `research-controller`;
  - `research-telemetry` (renamed from `telemetry-collector`);
  - `research-langfuse-{postgres,clickhouse,redis,minio,worker}` and `research-langfuse`;
  - `research-openlit-clickhouse` and `research-openlit`.

  Their volumes are `langfuse-*` and `openlit-*`. The networks are `telemetry` (internal), `research-langfuse`
  and `research-openlit` (internal), and `research-ui` (bridge without masquerade, for the published UI ports).
  Upstream images are pinned by digest through `build.dockerfile_inline` into `loaf/research-*` images. OpenLIT's
  ClickHouse is built from `data/docker/research-openlit/`, with OpenLIT's init script and config (Apache-2.0).
- **`compose.research-telemetry.yml`**, used when telemetry is enabled: the controller and both Open WebUI
  services join `telemetry`. The old `compose.telemetry.yml` is deleted.
- **`collector.py`** in `loaf/research`, which also carries otelcol 0.166.0:
  - It builds the collector configuration: traces go to the enabled Langfuse and OpenLIT; the Prometheus
    receiver scrapes `research-dispatcher:8085/v1/metrics` with the research key, and metrics go to OpenLIT.
  - It runs a **Langfuse score relay** on port 4319 (`POST /v1/scores` with the research bearer key;
    `GET /v1/counts`).
  - It reads the secrets as root, then otelcol and the relay run as `nobody`.
- **Dispatcher**: `GET /v1/metrics` returns every runner's llama.cpp metrics, labelled with `runner` and
  `model_sha256`.
- **`otlp.py`**
  - `Exporter(endpoint, namespace, scores_endpoint, key)`; scores go to the relay.
  - The new span attribute `loaf.research.scale` is the sum of the adapter scales.
- **`transfer.py`**
  - New backup types `research-langfuse` and `research-openlit`.
  - `RESEARCH_VOLUMES` maps each type to several volumes, which must be inactive when saved.
  - `default_backup_types(research=...)` and `backup(research_images=...)`.
- **Status and Docker resources**: `readiness.py` reports each component (running, stopped with how it starts,
  partly running = FAIL), the delivery counts and the UI URLs; it checks the research images. `resources.py`
  lists the research volumes and images.
- **Docs, packaging and examples**
  - `docs/examples/functions/otel_chat_traces.py` defaults to `http://research-telemetry:4318/v1/traces`.
  - `pyproject.toml` package data covers `research-openlit/*.xml` and `docs/examples/dashboards/*`.
  - `setup.py` reinstalls the editable package when a license file changes.

## Not done yet

1. **No live run of the new structure.** Nothing of it has run in Docker yet. Verify:
   - Langfuse uses `DATABASE_HOST`, `DATABASE_USERNAME`, `DATABASE_PASSWORD` and `DATABASE_NAME` instead of
     `DATABASE_URL`. This is believed supported but unverified.
   - `redis-cli ping` is a valid health check with `requirepass`.
   - The `chainguard/minio` entrypoint `sh` works.
   - The Langfuse web and worker health checks use `node -e fetch(...)`.
   - OpenLIT health at `/`.
   - `up --no-deps` with explicitly listed services honours `depends_on` order.
   - `env_file` with `required: false` and `/dev/null`.
   - The `research-ui` port publishing.
   - The collector's Prometheus scrape of `/v1/metrics`, and the metric names that arrive in OpenLIT's
     `otel_metrics_gauge`.
   - The scores arriving in Langfuse.
2. **OpenLIT dashboard JSON** at `docs/examples/dashboards/openlit-research.json`, not written yet.
   - Format: OpenLIT's board layout, as in its `src/client/src/clickhouse/seed-data/*.json` at commit
     `5edb5450efa6be8cd4270cac3efa00985bf82302`. The top-level keys are `title`, `description`, `tags`,
     `layouts.lg[{i,x,y,w,h}]` and `widgets{id: {type, title, properties, config.query}}`.
   - Widget types: STAT_CARD, BAR_CHART, LINE_CHART, AREA_CHART, PIE_CHART. Queries use
     `{{filter.timeLimit.start}}` and `{{filter.timeLimit.end}}`.
   - Planned widgets:
     - measurement count and run count;
     - margin by example and `loaf.research.scale` (BAR_CHART);
     - research request latency over time;
     - runner throughput from `llamacpp:predicted_tokens_seconds`.
   - Import: in the UI through "Import Layout" (route `/api/manage-dashboard/board/layout/import`). Document it,
     and verify it with the Playwright image (see below).
3. **`tests/test_docker_research.py`** still uses the old `[telemetry]` section with stand-in destinations.
   Rewrite it:
   - Set `[research.langfuse]`, `[research.openlit]` and `[research.telemetry]` to `manual`, and create the
     secrets with `loaf setup research-key`.
   - Check the 18 items and 18 scores in Langfuse through `/api/public/v2/observations?sessionId=RUN` and
     `/api/public/v2/scores` on the published port. Use Basic auth with the generated project keys.
   - Check the 18 spans and the runner metrics in OpenLIT's ClickHouse.
   - Kill one destination and check the WARN in `loaf status`.
   - Back up and restore `research-langfuse`.
   - Also tag `loaf/research-*:SOURCE_TAG` images. Its `IMAGES` dictionary lists the images whose scripts it
     compares.
4. **Docs to rewrite for the new structure:**
   - `docs/research.md`: the "Enable research", "Telemetry with Langfuse and OpenLIT" (managed services, UI
     sign-in `research@loaf.local` with `LANGFUSE_INIT_USER_PASSWORD` from the secret file, OpenLIT's default
     login `user@openlit.io` / `openlituser` to change), "Reachability", "Backups" and "Limits" sections.
   - `docs/cli-help.md`: research lifecycle, the setup part `research-key`, and the backup types.
   - `docs/transfer.md`: the backup types.
   - `THIRD_PARTY_NOTICES.txt`: Langfuse (MIT outside `ee`), OpenLIT (Apache-2.0), ClickHouse (Apache-2.0),
     PostgreSQL (PostgreSQL License), Redis 7.4 (RSALv2/SSPLv1: check the author's position), MinIO
     (AGPL-3.0).
5. **Records**
   - Update the [iteration report](llm-research-todo-report.md) and the dated entries in
     `docs/records/development.md` and `verification.md`.
   - The 13:26 entries describe the superseded `[telemetry]` design. Add new entries; don't rewrite the old ones.
6. **Specification decisions to report.** The new tri-state extends D2 in `docs/specification/todo.md`. Propose
   spec text for `architecture.md` and `testing.md`, as listed in the report.

## Environment to clean up

Experiments ran in a scratch copy `/tmp/claude-1000/s/987777401342/scratchpad/rx` (namespace `rx`). Run its loaf
with `.venv/bin/loaf --project-dir <copy>`. **Leave the author's default deployment `loaf` and the images
`loaf/*:latest` alone** unless a test needs a rebuild of them, as the terminal server suite does.

| Kind | Leftovers |
| --- | --- |
| Containers | `loaf-rx-*` (its `config.ini` still has the old `[telemetry]` section, so the current loaf refuses it; fix the copy's config or stop the containers with `docker compose -p loaf-rx down`); `g2-langfuse-*` and `g2-openlit-*` (experiment-only Compose projects in `…/scratchpad/telemetry/{langfuse,openlit}/compose.yml`; stop with `docker compose -f … down -v`) |
| Volumes | `loaf-rx-*`, `g2-*`, `rx-langfuse_*` and `rx-openlit_*` from earlier sessions |
| Networks | `g2-otel`, `g2-*_default`, `rx-*_default`, `loaf-rx*` |
| Images | `loaf/*:rx`, `loaf/*:rxbase`, `loaf/ollama-offline:rxd`, `loaf/ollama-base:rxsrc`, `local/pw:rx` (Playwright), `local/research-worker:rx` (PEFT worker), `mcr.microsoft.com/playwright/python:v1.57.0-noble`, `otel/opentelemetry-collector:latest`. Keep `otel/opentelemetry-collector:0.166.0`: the research image builds from its digest. |

The auto-mode permission check refused `docker rm -f` on running containers before. Use `docker stop`, then
`docker rm`, or `compose down`.

## Host facts

- WSL2 Debian, 4 CPUs, 7.7 GB RAM; the author can raise it to 10 GB with a WSL restart. Langfuse and OpenLIT
  together took about 1 GB. No GPU.
- Docker 26.1.5, Compose 2.26.1.
- No `gh` or `curl`; Python `urllib` reaches GitHub and Hugging Face.
- The research gate test downloads the 73 MB model from Hugging Face. Its last full run took 573 s.
