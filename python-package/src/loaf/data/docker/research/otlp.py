"""Export research runs as OpenTelemetry traces over OTLP/HTTP with JSON encoding, using the standard library.

Every measured request becomes one trace with one span that follows the GenAI semantic conventions, so OTLP
backends such as Langfuse and OpenLIT show it as a model call with its parameters and token usage. The
loaf.research attributes carry the run, arm, adapter scales and measured margin. A run summary trace closes
each run. Export failures are recorded in the run directory and never fail the run.

The same spans carry Langfuse's attributes: a run becomes a Langfuse experiment whose items are the
measurements, keyed by example, arm and repeat, so that runs and their reproductions compare item by item. With
a Langfuse endpoint (a path ending in /api/public/otel), each margin also becomes a numeric Langfuse score.
"""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

HEADERS_FILE = Path(os.environ.get("LOAF_RESEARCH_OTLP_HEADERS_FILE", "/run/secrets/research-otlp-headers"))
SCOPE = {"name": "loaf.research", "version": "1"}
BATCH = 64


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


def attributes(values: dict) -> list[dict]:
    return [attribute(key, value) for key, value in values.items() if value is not None]


def identifier(*parts: str, length: int = 32) -> str:
    """A stable hexadecimal ID, so that a repeated export of the same run updates instead of duplicating."""
    return sha256("/".join(parts).encode()).hexdigest()[:length]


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
            "loaf.research.route": observation["route"], "loaf.research.margin": observation["margin"],
            "loaf.research.logprobs": observation["logprobs"],
            "loaf.research.score_stage": observation["score_stage"],
            "langfuse.observation.type": "generation",
            "langfuse.observation.input": {"prompt_ids": example["prompt_ids"], "candidates": candidates,
                                           "adapters": body["adapters"]},
            "langfuse.observation.output": {"margin": observation["margin"], "logprobs": observation["logprobs"]},
        },
    }


class Exporter:
    def __init__(self, endpoint: str, headers: dict[str, str], namespace: str):
        self.endpoint, self.headers, self.namespace = endpoint.rstrip("/"), headers, namespace
        self.langfuse = self.endpoint.endswith("/api/public/otel")

    @classmethod
    def from_environment(cls, namespace: str) -> "Exporter | None":
        endpoint = os.environ.get("LOAF_RESEARCH_OTLP_ENDPOINT", "")
        if not endpoint:
            return None
        headers = {}
        if HEADERS_FILE.is_file():
            for line in HEADERS_FILE.read_text().splitlines():
                name, separator, value = line.partition(":")
                if separator and name.strip() and not line.lstrip().startswith("#"):
                    headers[name.strip()] = value.strip()
        return cls(endpoint, headers, namespace)

    def post(self, url: str, payload: dict) -> int:
        request = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **self.headers})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status

    def spans(self, run_id: str, manifest: dict, record: dict, measured: list[dict], context: dict) -> list[dict]:
        """One root span per measurement, and one for the run's summary."""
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

    def export_run(self, run_id: str, manifest: dict, record: dict | None, measured: list[dict], directory: Path,
                   context: dict | None = None) -> None:
        spans = self.spans(run_id, manifest, record or {}, measured, context or {})
        status = {"endpoint": self.endpoint, "spans": len(spans), "traces": []}
        resource = {"attributes": attributes({"service.name": "loaf-research", "service.namespace": self.namespace})}
        try:
            for index in range(0, len(spans), BATCH):
                batch = [{key: value for key, value in span.items() if key != "margin"}
                         for span in spans[index:index + BATCH]]
                status["traces"].append(self.post(f"{self.endpoint}/v1/traces", {"resourceSpans": [
                    {"resource": resource, "scopeSpans": [{"scope": SCOPE, "spans": batch}]}]}))
            if self.langfuse:
                status["scores"] = self.langfuse_scores(run_id, spans)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            status["error"] = f"{type(exc).__name__}: {exc}"
        (directory / "telemetry.json").write_text(json.dumps(status, indent=1))

    def langfuse_scores(self, run_id: str, spans: list[dict]) -> int:
        """Record each measured margin as a numeric Langfuse score on its observation."""
        base = self.endpoint.removesuffix("/otel")
        count = 0
        for span in spans:
            if span.get("margin") is None:
                continue
            self.post(f"{base}/scores", {
                "id": identifier(run_id, span["spanId"], "score"), "traceId": span["traceId"],
                "observationId": span["spanId"], "name": "logprob-margin", "value": span["margin"],
                "dataType": "NUMERIC", "comment": span["name"],
            })
            count += 1
        return count
