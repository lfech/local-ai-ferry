"""Single-module experiments in parallel: every arm is the plain run plus one configuration, on the same seeds,
learning rates, statistics and evaluator.

A specification (JSON):

    {"name": "screen", "command": "pt", "model": "/m/Qwen3-0.6B-Base", "out": "/work/runs/screen",
     "swift": {"dataset": ["/work/corpus/train.jsonl"], "tuner_type": "lora", "max_steps": 200, ...},
     "reference": "/work/reference/khanacademy.jsonl", "heldout": ["/work/corpus/heldout.jsonl"],
     "seeds": [1, 2, 3], "learning_rates": [1e-4, 3e-4], "parallel": 2,
     "statistics": {"rank": 256, "tokens": 200000},
     "evaluate": {"kl_tokens": 20000, "rows": 200, "start": "/m/Qwen3-0.6B-Base"},
     "arms": {"plain": {}, "protected-inputs": {"input-projection": {}}}}

Optional: `"measures": {"cloze": ["/work/corpus/cloze.jsonl"]}`, further gains on other held-out files, scored with
the same models (`cloze_gain`); `"thresholds": {"kl_ratio": 0.8, "gain_ratio": 0.97, "gain": "cloze_gain"}`, the
screen's rule written before the run (see `verdict`), whose `gain` names the measure it judges (default `gain`). Finished runs keep their `result.json` and are skipped when the experiment starts again; a run that failed
is retried. Every run uses the copy of the code in OUT/code, made when the experiment first starts. The summary pairs
every arm with the plain arm of the same seed and learning rate.
"""

import concurrent.futures
import json
import math
import os
import subprocess
import sys
import time

from . import config

PLAIN = "plain"
# What an arm may override besides its modules: `{"modules": {...}, "swift": {...}, "model": "..."}`. The old form,
# a dictionary of modules, stays valid. Seed, learning rate and output folder belong to the experiment.
ARM_KEYS = {"modules", "swift", "model"}
FIXED_SWIFT = {"seed", "data_seed", "learning_rate", "output_dir", "model"}


def arm_parts(value: dict) -> dict:
    """`{"modules", "swift", "model"}` of an arm in either form; `model` is None when the arm keeps the experiment's."""
    if value and set(value) <= ARM_KEYS:
        return {"modules": dict(value.get("modules") or {}), "swift": dict(value.get("swift") or {}),
                "model": value.get("model")}
    return {"modules": dict(value or {}), "swift": {}, "model": None}


def swift_argv(arguments: dict) -> list[str]:
    argv = []
    for name, value in arguments.items():
        argv.append(f"--{name}")
        argv.extend(str(v) for v in (value if isinstance(value, list) else [value]))
    return argv


def jobs(spec: dict) -> list[dict]:
    """Every (arm, learning rate, seed) of the specification, plain first."""
    arms = dict(spec["arms"])
    arms.setdefault(PLAIN, {})
    order = [PLAIN] + sorted(a for a in arms if a != PLAIN)
    out = []
    for arm in order:
        for rate in spec.get("learning_rates") or [spec["swift"].get("learning_rate", 1e-4)]:
            for seed in spec.get("seeds") or [42]:
                name = f"{arm}/lr{rate:g}/seed{seed}"
                parts = arm_parts(arms[arm])
                out.append({"arm": arm, "rate": rate, "seed": seed, "name": name,
                            "folder": os.path.join(spec["out"], name), "modules": parts["modules"],
                            "swift": parts["swift"], "model": parts["model"] or spec["model"]})
    return out


def check(spec: dict) -> list[str]:
    """Every problem of the specification, before anything runs."""
    problems = []
    for key in ("name", "command", "model", "out", "swift", "reference", "heldout", "arms"):
        if key not in spec:
            problems.append(f"the specification needs {key}")
    if problems:
        return problems
    method = config.method_of(spec["swift"])
    for arm, value in spec["arms"].items():
        parts = arm_parts(value)
        fixed = sorted(FIXED_SWIFT & set(parts["swift"]))
        if fixed:
            problems.append(f"arm {arm}: {', '.join(fixed)} belong to the experiment, not to an arm")
        try:
            resolved = config.resolve({"reference": {"dataset": spec["reference"]}, "modules": parts["modules"]},
                                      spec["command"], config.method_of({**spec["swift"], **parts["swift"]}))
        except config.ConfigError as error:
            problems.extend(f"arm {arm}: {p}" for p in error.problems)
            continue
        if parts["model"] and "statistics" in resolved["modules"]:
            problems.append(f"arm {arm}: an arm with its own model cannot use the experiment's statistics")
    return problems


def snapshot(out: str, name: str = "code") -> dict:
    """Copy this Lotse package to OUT/NAME once, so that every run of the experiment uses the same code, whatever
    happens to the working tree meanwhile; the environment that makes the subprocesses import it."""
    import shutil
    target = os.path.join(out, name)
    if not os.path.isdir(target):
        shutil.copytree(os.path.dirname(os.path.abspath(__file__)), os.path.join(target + ".tmp", "lotse"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        os.replace(target + ".tmp", target)
    return {**os.environ, "PYTHONPATH": os.pathsep.join([target, os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)}


def scored_model(spec: dict, job: dict) -> tuple[str, str]:
    """`(trained, start)`: the final checkpoint of a job and the model it is compared with; for a graft, the grafted
    model and the graft's target."""
    from . import checkpoints
    train = os.path.join(job["folder"], "train")
    graft = sorted(n for n in os.listdir(train) if n.startswith("graft-"))
    if graft:
        return os.path.join(train, graft[-1]), job["modules"]["graft"]["target"]
    if job.get("model", spec["model"]) != spec["model"]:
        return checkpoints.final(train), job["model"]
    return checkpoints.final(train), spec.get("evaluate", {}).get("start", spec["model"])


def run_one(spec: dict, job: dict, statistics_cache: str, log, environment: dict | None = None) -> dict:
    """Train and evaluate one job in subprocesses; the result as stored in its folder."""
    folder = job["folder"]
    result_path = os.path.join(folder, "result.json")
    if os.path.isfile(result_path):
        with open(result_path, encoding="utf-8") as stream:
            return json.load(stream)
    os.makedirs(folder, exist_ok=True)
    cfg = {"format": 1, "reference": {"dataset": spec["reference"], "cache": statistics_cache},
           "modules": job["modules"]}
    swift = {**spec["swift"], **job.get("swift", {})}
    resolved = config.resolve({"reference": {"dataset": spec["reference"]}, "modules": job["modules"]},
                              spec["command"], config.method_of(swift))
    if "statistics" in resolved["modules"]:
        # Every arm reads the statistics measured once with the experiment's settings.
        settings = {"rank": 256, "tokens": 200000, "fisher": "sampled", **spec.get("statistics", {})}
        cfg["modules"] = {**job["modules"], "statistics": {**settings, **job["modules"].get("statistics", {})}}
    with open(os.path.join(folder, "lotse-config.json"), "w", encoding="utf-8") as stream:
        json.dump(cfg, stream, indent=2)
    arguments = {**swift, "model": job.get("model", spec["model"]), "learning_rate": job["rate"], "seed": job["seed"],
                 "data_seed": job["seed"], "output_dir": os.path.join(folder, "train"), "add_version": "false",
                 "report_to": "none", "check_model": "false"}
    started = time.time()
    with open(os.path.join(folder, "train.log"), "w", encoding="utf-8") as stream:
        code = subprocess.call([sys.executable, "-m", "lotse", "train", spec["command"], "--config",
                                os.path.join(folder, "lotse-config.json"), "--", *swift_argv(arguments)],
                               stdout=stream, stderr=subprocess.STDOUT, env=environment)
    if code:
        log(f"{job['name']}: training failed with exit code {code}, see {folder}/train.log")
        return {"name": job["name"], "failed": f"training exit code {code}"}
    seconds = time.time() - started
    evaluation = spec.get("evaluate", {})
    trained, start = scored_model(spec, job)
    measured_path = os.path.join(folder, "evaluation.json")
    started = time.time()
    with open(os.path.join(folder, "evaluate.log"), "w", encoding="utf-8") as stream:
        code = subprocess.call([sys.executable, "-m", "lotse.experiment", "evaluate", start, trained,
                                spec["reference"], json.dumps(spec["heldout"]), str(evaluation.get("kl_tokens", 20000)),
                                str(evaluation.get("rows", 200)), measured_path, json.dumps(spec.get("measures") or {}),
                                json.dumps(evaluation.get("kl_extra") or {})],
                               stdout=stream,
                               stderr=subprocess.STDOUT, env=environment)
    if code:
        log(f"{job['name']}: evaluation failed with exit code {code}")
        return {"name": job["name"], "failed": f"evaluation exit code {code}"}
    with open(measured_path, encoding="utf-8") as stream:
        measured = json.load(stream)
    timing = {}
    timing_path = os.path.join(folder, "train", "lotse-timing.json")
    if os.path.isfile(timing_path):
        with open(timing_path, encoding="utf-8") as stream:
            timing = {f"time_{k}": v for k, v in json.load(stream).items()}
    result = {"name": job["name"], "arm": job["arm"], "rate": job["rate"], "seed": job["seed"],
              "train_seconds": seconds, "evaluate_seconds": time.time() - started, **timing, **measured}
    with open(result_path + ".tmp", "w", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, sort_keys=True)
    os.replace(result_path + ".tmp", result_path)
    log(f"{job['name']}: gain {result['gain']:.4f} nats, KL {result['kl']:.5f}, {seconds:.0f} s")
    return result


def ratio(row: dict, key: str, pairs: list):
    """`row[key_ratio]`: the geometric mean of the paired ratios arm ÷ plain, with `key_ratio_ci`, the 95 % interval
    from Student's t over their logarithms. Where a value is not positive (a negative gain), the ratio of the means
    instead, without an interval, if the plain mean is positive; if it is not, `key_delta`, the arm's mean minus the
    plain mean, since a ratio to a loss has no meaning."""
    if all(i[key] > 0 and p[key] > 0 for i, p in pairs):
        logs = [math.log(i[key] / p[key]) for i, p in pairs]
        mean = sum(logs) / len(logs)
        row[f"{key}_ratio"] = math.exp(mean)
        if len(logs) > 1:
            sd = math.sqrt(sum((x - mean) ** 2 for x in logs) / (len(logs) - 1))
            t = {2: 12.71, 3: 4.30, 4: 3.18, 5: 2.78}.get(len(logs), 2.0)
            half = t * sd / math.sqrt(len(logs))
            row[f"{key}_ratio_ci"] = [math.exp(mean - half), math.exp(mean + half)]
        return
    plain_mean = sum(p[key] for _i, p in pairs) / len(pairs)
    arm_mean = sum(i[key] for i, _p in pairs) / len(pairs)
    if plain_mean > 0:
        row[f"{key}_ratio"] = arm_mean / plain_mean
    else:
        row[f"{key}_delta"] = arm_mean - plain_mean


def verdict(row: dict, thresholds: dict) -> str:
    """The screen's rule, written before the runs: an arm survives at a learning rate if its forgetting is at most
    `kl_ratio` × plain with the upper end of the interval below 1, at a gain (the measure `thresholds["gain"]`,
    default `gain`) of at least `gain_ratio` × plain. Where plain's mean gain is not positive, so that there is no
    ratio, the arm's mean gain must be at least plain's."""
    gain = thresholds.get("gain", "gain")
    if "kl_ratio" not in row or (f"{gain}_ratio" not in row and f"{gain}_delta" not in row):
        return "–"
    upper = (row.get("kl_ratio_ci") or [None, None])[1]
    if upper is None:
        return "–"
    if f"{gain}_ratio" in row:
        enough = row[f"{gain}_ratio"] >= thresholds["gain_ratio"]
    else:
        enough = row[f"{gain}_delta"] >= 0
    passed = row["kl_ratio"] <= thresholds["kl_ratio"] and upper < 1 and enough
    return "survives" if passed else "fails"


def summarize(results: list[dict], thresholds: dict | None = None) -> list[dict]:
    """Per arm and learning rate: mean gain, KL and training time, and the paired ratios to the plain arm, with a 95 %
    interval from Student's t over the log ratios of the seeds for KL and gain. The training time is the wall time of
    the whole `lotse train` run (preparation, training and the steps after it), without the statistics, which the
    experiment measures once for all arms (`statistics_seconds` in results.json)."""
    plain = {(r["rate"], r["seed"]): r for r in results if r.get("arm") == PLAIN and "failed" not in r}
    groups = {}
    for r in results:
        if "failed" not in r:
            groups.setdefault((r["arm"], r["rate"]), []).append(r)
    rows = []
    for (arm, rate), items in sorted(groups.items(), key=lambda kv: (kv[0][0] != PLAIN, kv[0])):
        row = {"arm": arm, "rate": rate, "runs": len(items),
               "gain": sum(i["gain"] for i in items) / len(items), "kl": sum(i["kl"] for i in items) / len(items),
               "seconds": sum(i.get("train_seconds", 0.0) for i in items) / len(items)}
        measures = sorted(k for k in items[0] if k.endswith("_gain") and all(k in i for i in items))
        for key in measures:
            row[key] = sum(i[key] for i in items) / len(items)
        pairs = [(i, plain[(rate, i["seed"])]) for i in items if (rate, i["seed"]) in plain]
        if arm != PLAIN and pairs:
            times = [i["train_seconds"] / p["train_seconds"] for i, p in pairs
                     if i.get("train_seconds") and p.get("train_seconds")]
            if times:
                row["seconds_ratio"] = sum(times) / len(times)
            for key in ("kl", "gain", *[m for m in measures if all(m in p for _i, p in pairs)]):
                ratio(row, key, pairs)
            if thresholds:
                row["verdict"] = verdict(row, thresholds)
        rows.append(row)
    return rows


def table(rows: list[dict]) -> str:
    measures = sorted({k for row in rows for k in row if k.endswith("_gain") and k != "gain"})
    extra = "".join(f" {m[:-5].capitalize()} gain | {m[:-5].capitalize()} ÷ plain (95 %) |" for m in measures)
    lines = ["| Arm | Rate | Runs | Gain (nats) | KL | KL ÷ plain (95 %) | Gain ÷ plain (95 %) |" + extra
             + " Time ÷ plain | Verdict |",
             "| --- " * (9 + 2 * len(measures)) + "|"]

    def shown(row, key):
        if f"{key}_delta" in row:
            return f"{row[f'{key}_delta']:+.3f} nats"
        if f"{key}_ratio" not in row:
            return "–"
        ci = row.get(f"{key}_ratio_ci")
        return f"{row[f'{key}_ratio']:.2f}" + (f" [{ci[0]:.2f}, {ci[1]:.2f}]" if ci else "")
    for row in rows:
        time = f"{row['seconds_ratio']:.2f}" if "seconds_ratio" in row else "–"
        cells = "".join(f" {row[m]:.4f} | {shown(row, m)} |" if m in row else " – | – |" for m in measures)
        lines.append(f"| {row['arm']} | {row['rate']:g} | {row['runs']} | {row['gain']:.4f} | {row['kl']:.5f} | "
                     f"{shown(row, 'kl')} | {shown(row, 'gain')} |{cells} {time} | {row.get('verdict', '–')} |")
    return "\n".join(lines)


def run(spec: dict, log=print) -> list[dict]:
    problems = check(spec)
    if problems:
        raise config.ConfigError(problems)
    os.makedirs(spec["out"], exist_ok=True)
    with open(os.path.join(spec["out"], "spec.json"), "w", encoding="utf-8") as stream:
        json.dump(spec, stream, indent=2, sort_keys=True)
    environment = snapshot(spec["out"])
    cache = os.path.join(spec["out"], "statistics")
    statistics_seconds = 0.0
    if any("statistics" in config.resolve({"reference": {"dataset": spec["reference"]},
                                           "modules": arm_parts(m)["modules"]}, spec["command"],
                                          config.method_of({**spec["swift"], **arm_parts(m)["swift"]}))["modules"]
           for m in spec["arms"].values()):
        # Measured once, before the arms start, so that parallel arms do not measure it twice.
        import torch
        from . import statistics
        settings = {"rank": 256, "tokens": 200000, "fisher": "sampled", **spec.get("statistics", {})}
        started = time.time()
        statistics.ensure(spec["model"], spec["reference"], settings, cache,
                          device="cuda" if torch.cuda.is_available() else "cpu", max_length=1024, log=log)
        statistics_seconds = time.time() - started
    todo = jobs(spec)
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, int(spec.get("parallel", 1)))) as pool:
        for result in pool.map(lambda job: run_one(spec, job, cache, log, environment), todo):
            results.append(result)
    rows = summarize(results, spec.get("thresholds"))
    with open(os.path.join(spec["out"], "summary.md"), "w", encoding="utf-8") as stream:
        stream.write(f"# {spec['name']}\n\n{table(rows)}\n")
    with open(os.path.join(spec["out"], "results.json"), "w", encoding="utf-8") as stream:
        json.dump({"results": results, "summary": rows, "statistics_seconds": statistics_seconds}, stream, indent=2,
                  sort_keys=True)
    return rows


def rescore(spec: dict, name: str, heldout: list[str], rows: int, log=print) -> list[dict]:
    """A second gain measure for the finished runs of an experiment, without training again: the gain on `heldout`,
    stored as `rescore-NAME.json` in every run and summarized with the runs' own KL in `summary-NAME.md`. It is a
    measure added after the run, so its verdict column only orients; the experiment's verdict stays the one of its
    specification. Uses its own copy of the code (OUT/code-NAME)."""
    environment = snapshot(spec["out"], f"code-{name}")
    results = []
    for job in jobs(spec):
        result_path = os.path.join(job["folder"], "result.json")
        if not os.path.isfile(result_path):
            continue
        with open(result_path, encoding="utf-8") as stream:
            result = json.load(stream)
        out = os.path.join(job["folder"], f"rescore-{name}.json")
        if not os.path.isfile(out):
            trained, start = scored_model(spec, job)
            with open(os.path.join(job["folder"], f"rescore-{name}.log"), "w", encoding="utf-8") as stream:
                code = subprocess.call([sys.executable, "-m", "lotse.experiment", "evaluate", start, trained,
                                        spec["reference"], json.dumps(heldout), "0", str(rows), out + ".tmp"],
                                       stdout=stream, stderr=subprocess.STDOUT, env=environment)
            if code:
                log(f"{job['name']}: rescoring failed with exit code {code}")
                continue
            os.replace(out + ".tmp", out)
        with open(out, encoding="utf-8") as stream:
            measured = json.load(stream)
        results.append({**result, "gain": measured["gain"], "gain_original": result["gain"]})
        log(f"{job['name']}: {name} gain {measured['gain']:.4f} nats")
    summary = summarize(results, spec.get("thresholds"))
    with open(os.path.join(spec["out"], f"summary-{name}.md"), "w", encoding="utf-8") as stream:
        stream.write(f"# {spec['name']}: gain on {', '.join(heldout)}\n\nAdded after the run; the verdict column "
                     f"applies the specification's thresholds for orientation only.\n\n{table(summary)}\n")
    with open(os.path.join(spec["out"], f"results-{name}.json"), "w", encoding="utf-8") as stream:
        json.dump({"results": results, "summary": summary, "heldout": heldout}, stream, indent=2, sort_keys=True)
    return summary


def scaled_name(arm: str, factor: float) -> str:
    return f"{arm}-x{factor:g}"


def scale_adapter(source: str, target: str, factor: float):
    """A copy of the LoRA checkpoint `source` in `target` whose change is `factor` times the trained one (B · factor):
    the uniform pull-back toward the start model (WiSE-FT style), the control of M5."""
    import shutil
    from safetensors.torch import load_file, save_file
    tmp = target + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(source, tmp, ignore=shutil.ignore_patterns("optimizer.pt", "scheduler.pt", "rng_state*",
                                                                 "global_step*", "*.pth"))
    path = os.path.join(tmp, "adapter_model.safetensors")
    tensors = load_file(path)
    changed = 0
    for key in tensors:
        if ".lora_B." in key:
            tensors[key] = (tensors[key].float() * factor).to(tensors[key].dtype)
            changed += 1
    if not changed:
        raise ValueError(f"{source} holds no LoRA B matrices to scale")
    save_file(tensors, path, metadata={"format": "pt"})
    os.replace(tmp, target)


def scale(spec: dict, arm: str, factors: list[float], log=print) -> list[dict]:
    """Evaluation only: every finished run of `arm` with its change scaled by each factor, as the arm `ARM-xF` in the
    experiment's folder (the plain envelope E0 of the method triage). The result keeps the source run's training
    time; the scaling itself is free."""
    from . import checkpoints
    environment = snapshot(spec["out"], "code-scale")
    evaluation = spec.get("evaluate", {})
    results = []
    for job in jobs(spec):
        if job["arm"] != arm:
            continue
        source_result = os.path.join(job["folder"], "result.json")
        if not os.path.isfile(source_result):
            continue
        with open(source_result, encoding="utf-8") as stream:
            source = json.load(stream)
        trained, start = scored_model(spec, job)
        if not checkpoints.is_adapter(trained):
            raise ValueError(f"{trained}: scaling needs a LoRA checkpoint")
        for factor in factors:
            name = f"{scaled_name(arm, factor)}/lr{job['rate']:g}/seed{job['seed']}"
            folder = os.path.join(spec["out"], name)
            result_path = os.path.join(folder, "result.json")
            if os.path.isfile(result_path):
                with open(result_path, encoding="utf-8") as stream:
                    results.append(json.load(stream))
                continue
            os.makedirs(folder, exist_ok=True)
            adapter = os.path.join(folder, "adapter")
            if not os.path.isdir(adapter):
                scale_adapter(trained, adapter, factor)
            measured_path = os.path.join(folder, "evaluation.json")
            started = time.time()
            with open(os.path.join(folder, "evaluate.log"), "w", encoding="utf-8") as stream:
                code = subprocess.call([sys.executable, "-m", "lotse.experiment", "evaluate", start, adapter,
                                        spec["reference"], json.dumps(spec["heldout"]),
                                        str(evaluation.get("kl_tokens", 20000)), str(evaluation.get("rows", 200)),
                                        measured_path, json.dumps(spec.get("measures") or {}),
                                        json.dumps(evaluation.get("kl_extra") or {})],
                                       stdout=stream, stderr=subprocess.STDOUT, env=environment)
            if code:
                log(f"{name}: evaluation failed with exit code {code}")
                continue
            with open(measured_path, encoding="utf-8") as stream:
                measured = json.load(stream)
            timing = {k: v for k, v in source.items() if k.startswith("time_")}
            result = {"name": name, "arm": scaled_name(arm, factor), "rate": job["rate"], "seed": job["seed"],
                      "scaled_from": job["name"], "factor": factor, "train_seconds": source["train_seconds"],
                      "evaluate_seconds": time.time() - started, **timing, **measured}
            with open(result_path + ".tmp", "w", encoding="utf-8") as stream:
                json.dump(result, stream, indent=2, sort_keys=True)
            os.replace(result_path + ".tmp", result_path)
            log(f"{name}: KL {result['kl']:.4f}, cloze {result.get('cloze_gain', float('nan')):.4f}")
            results.append(result)
    return results


def main(argv: list[str]) -> int:
    if argv and argv[0] == "evaluate":
        from .evaluate import evaluate
        start, trained, reference, heldout, kl_tokens, rows, out = argv[1:8]
        measures = json.loads(argv[8]) if len(argv) > 8 else None
        kl_extra = json.loads(argv[9]) if len(argv) > 9 else None
        result = evaluate(start, trained, reference, json.loads(heldout), kl_tokens=int(kl_tokens), rows=int(rows),
                          measures=measures, kl_extra=kl_extra)
        with open(out, "w", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, sort_keys=True)
        return 0
    with open(argv[0], encoding="utf-8") as stream:
        spec = json.load(stream)
    try:
        rows = run(spec)
    except config.ConfigError as error:
        for problem in error.problems:
            print(f"error: {problem}", file=sys.stderr)
        return 2
    print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
