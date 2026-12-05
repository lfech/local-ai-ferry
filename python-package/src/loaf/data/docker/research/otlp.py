"""Export research runs as OpenTelemetry traces over OTLP/HTTP with JSON encoding, using the standard library.

Every measured request becomes one trace with one span that follows the GenAI semantic conventions, so OTLP
backends such as Langfuse and OpenLIT show it as a model call with its parameters and token usage. The
loaf.research attributes carry the run, arm, adapter scales and measured margin. A run summary trace closes
each run. Export failures are recorded in the run directory and never fail the run.

The same spans carry Langfuse's attributes: a run becomes a Langfuse experiment whose items are the
measurements, keyed by example, arm and repeat, so that runs and their reproductions compare item by item. With
Langfuse enabled, each margin also becomes a numeric Langfuse score, which the telemetry collector's score relay
forwards with the Langfuse project credentials. The controller authenticates to the relay with the research key.
"""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

# The controller's research key also authenticates score forwarding.
KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_KEY_FILE", "/run/secrets/research-key"))

# One instrumentation scope identifies every span loaf exports.
SCOPE = {"name": "loaf.research", "version": "1"}

# Bound OTLP request size by batching spans and scores.
BATCH = 64


# Encode a Python value as an OTLP AnyValue in JSON.
def attribute(key: str, value) -> dict:
    if isinstance(value, bool):
        encoded = {"boolValue": value}
    elif isinstance(value, int):
        encoded = {"intValue": str(value)}
    elif isinstance(value, float):
        encoded = {"doubleValue": value}
    else:
        encoded = {"stringValue": value if isinstance(value, str) else json.dumps(value)}

    return {"key": key, "value": encoded}


# Drop unset values instead of sending null attributes.
def attributes(values: dict) -> list[dict]:
    return [attribute(key, value) for key, value in values.items() if value is not None]


# Derive stable trace and span IDs so a repeated export updates rather than duplicates.
def identifier(*parts: str, length: int = 32) -> str:
    """A stable hexadecimal ID, so that a repeated export of the same run updates instead of duplicating."""
    return sha256("/".join(parts).encode()).hexdigest()[:length]


# Describe one measured request as a span, before run-level context is merged.
def arm_span(run_id: str, observation: dict, example: dict, start_ns: int, end_ns: int, body: dict) -> dict:
    """The attributes of one measured request; the exporter adds the run's context and the IDs."""
    candidates = [item["text"] for item in example["candidates"]]
    return {
        "name": f"arm {observation['arm']}", "start": start_ns, "end": end_ns,
        "item": f"{example['name']}/{observation['arm']}/{observation['repeat'] + 1}",
        "margin": observation["margin"],
        "attributes": {
            "gen_ai.operation.name": "text_completion", "gen_ai.provider.name": "llama.cpp",
            "gen_ai.request.temperature": float(body["temperature"]), "gen_ai.request.seed": body["seed"],
            "gen_ai.request.max_tokens": 1,
            "gen_ai.usage.input_tokens": observation.get("prompt_n"), "gen_ai.usage.output_tokens": 1,
            "loaf.research.arm": observation["arm"], "loaf.research.repeat": observation["repeat"],
            "loaf.research.sequence": observation["sequence"], "loaf.research.example": example["name"],
            "loaf.research.candidates": candidates, "loaf.research.adapter_scales": body["adapters"],
            "loaf.research.scale": (float(next(iter(body["adapters"].values()))) if len(body["adapters"]) == 1 else None),
            "loaf.research.route": observation["route"], "loaf.research.margin": observation["margin"],
            "loaf.research.logprobs": observation["logprobs"],
            "loaf.research.score_stage": observation["score_stage"],
            "langfuse.observation.type": "generation",
            "langfuse.observation.input": {"prompt_ids": example["prompt_ids"], "candidates": candidates,
                                           "adapters": body["adapters"]},
            "langfuse.observation.output": {"margin": observation["margin"], "logprobs": observation["logprobs"]},
        },
    }


# Writes OTLP spans and Langfuse scores; failures are recorded, never raised.
class Exporter:
    """Sends a run's traces to the telemetry collector, and its scores to the collector's Langfuse score relay."""

    # Normalize the endpoint so joining paths is predictable.
    def __init__(self, endpoint: str, namespace: str, scores_endpoint: str = "", key: bytes = b""):
        self.endpoint, self.namespace = endpoint.rstrip("/"), namespace
        self.scores_endpoint, self.key = scores_endpoint, key

    # Return None when telemetry is not configured; scores need the research key.
    @classmethod
    def from_environment(cls, namespace: str) -> "Exporter | None":
        endpoint = os.environ.get("LOAF_RESEARCH_OTLP_ENDPOINT", "")
        if not endpoint:
            return None

        scores = os.environ.get("LOAF_RESEARCH_SCORES_ENDPOINT", "")

        return cls(endpoint, namespace, scores, KEY_FILE.read_bytes().strip() if scores else b"")

    # POST JSON and return the decoded body, or the status when there is no JSON.
    def post(self, url: str, payload: dict, headers: dict | None = None):
        request = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **(headers or {})})

        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
            return json.loads(data) if data[:1] == b"{" else response.status

    # Build one root span per measurement plus one summary span for the run.
    def spans(self, run_id: str, manifest: dict, record: dict, measured: list[dict], context: dict) -> list[dict]:
        """One root span per measurement, and one for the run's summary."""

        # Repeat run-level attributes on each span, as these traces have no parent span.
        experiment = {
            "loaf.research.run": run_id, "loaf.research.experiment": manifest["name"],
            "loaf.research.recipe": manifest["recipe"], "loaf.research.namespace": self.namespace,
            "loaf.research.observation": "new-request", "gen_ai.request.model": context.get("model"),
            "langfuse.observation.model.name": context.get("model"), "session.id": run_id,
            "langfuse.trace.tags": ["loaf-research", manifest["recipe"]],
            "langfuse.experiment.id": run_id, "langfuse.experiment.name": f"{manifest['name']} {run_id}",
            "langfuse.experiment.description": manifest.get("description"),
            "langfuse.experiment.metadata": {"recipe": manifest["recipe"], "build_info": context.get("build_info"),
                                             "runner": context.get("runner"), "reproduces": record.get("reproduces")},
        }
        spans = []

        for span in measured:
            trace_id = identifier(self.namespace, run_id, span["item"])
            span_id = identifier(self.namespace, run_id, span["item"], "span", length=16)
            spans.append({
                "traceId": trace_id, "spanId": span_id, "name": span["name"], "kind": 3,
                "startTimeUnixNano": str(span["start"]), "endTimeUnixNano": str(span["end"]),
                "attributes": attributes({
                    **experiment, **span["attributes"], "langfuse.trace.name": f"research {manifest['name']}",
                    "langfuse.experiment.item.id": span["item"],
                    "langfuse.experiment.item.root_observation_id": span_id,
                    "langfuse.experiment.item.metadata": {"example": span["attributes"]["loaf.research.example"],
                                                          "arm": span["attributes"]["loaf.research.arm"]},
                }),
                "status": {"code": 1}, "margin": span["margin"],
            })

        # Start the summary at the earliest measurement so it sorts before its children.
        start = min((int(span["startTimeUnixNano"]) for span in spans), default=time.time_ns())
        failed = record.get("state") != "completed"
        summary_id = identifier(self.namespace, run_id, "summary", length=16)

        spans.append({
            "traceId": identifier(self.namespace, run_id, "summary"), "spanId": summary_id,
            "name": f"research {manifest['name']}", "kind": 1, "startTimeUnixNano": str(start),
            "endTimeUnixNano": str(time.time_ns()),
            "attributes": attributes({
                "loaf.research.run": run_id, "loaf.research.experiment": manifest["name"],
                "loaf.research.state": record.get("state"), "loaf.research.error": record.get("error"),
                "session.id": run_id, "langfuse.trace.name": f"research run {manifest['name']}",
                "langfuse.trace.tags": ["loaf-research", "run-summary"],
                "langfuse.observation.output": {"state": record.get("state"), "error": record.get("error"),
                                                "repeatable": context.get("repeatable")},
            }),
            "status": {"code": 2, "message": record.get("error") or ""} if failed else {"code": 1},
        })

        return spans

    # Export in batches and record the outcome; telemetry failures never fail a run.
    def export_run(self, run_id: str, manifest: dict, record: dict | None, measured: list[dict], directory: Path,
                   context: dict | None = None) -> None:
        spans = self.spans(run_id, manifest, record or {}, measured, context or {})
        status = {"endpoint": self.endpoint, "spans": len(spans), "traces": []}
        resource = {"attributes": attributes({"service.name": "loaf-research", "service.namespace": self.namespace})}

        try:

            # Strip the internal margin field before encoding OTLP spans.
            for index in range(0, len(spans), BATCH):
                batch = [{key: value for key, value in span.items() if key != "margin"}
                         for span in spans[index:index + BATCH]]
                status["traces"].append(self.post(f"{self.endpoint}/v1/traces", {"resourceSpans": [
                    {"resource": resource, "scopeSpans": [{"scope": SCOPE, "spans": batch}]}]}))
            if self.scores_endpoint:
                status["scores"] = self.langfuse_scores(run_id, spans)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            status["error"] = f"{type(exc).__name__}: {exc}"

        (directory / "telemetry.json").write_text(json.dumps(status, indent=1))

    # Turn each margin into a numeric score with an ID stable across exports.
    def langfuse_scores(self, run_id: str, spans: list[dict]) -> dict:
        """Record each measured margin as a numeric Langfuse score on its observation, through the score relay.

        Stable IDs make a repeated export update the same scores. The relay answers how many Langfuse accepted.
        """

        scores = [{
            "id": identifier(run_id, span["spanId"], "score"), "traceId": span["traceId"],
            "observationId": span["spanId"], "name": "logprob-margin", "value": span["margin"],
            "dataType": "NUMERIC", "comment": span["name"],
        } for span in spans if span.get("margin") is not None]
        status = {"sent": 0, "failed": 0}

        for index in range(0, len(scores), BATCH):
            batch = self.post(self.scores_endpoint, {"scores": scores[index:index + BATCH]},
                              {"Authorization": "Bearer " + self.key.decode()})
            for key in status:
                status[key] += batch[key]

        return status
