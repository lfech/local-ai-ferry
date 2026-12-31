"""The method triage's analysis (docs/proposals/method-triage.md, sections 3.1 to 3.3): every arm against the plain
envelope, its category scores, the throw-out gates and the rank, computed from the run folders and the rules file
written before the run (`data/experiments/triage-rules.json`). Pure Python, no torch.

    python -m lotse.triage RULES.json RUNS_FOLDER... [--out REPORT.md] [--json RESULT.json]

The **envelope** is the upper concave hull of the baseline points (plain at every learning rate and plain checkpoints
scaled toward the start, `plain-xF`), one point per (arm, rate) as the mean over seeds, in (log KL, cloze gain). An
arm is compared with it at its own KL (Δg, learning at equal forgetting) and at its own gain (KL ratio, forgetting at
equal learning); outside the envelope's range it is not judged on that view. No extrapolation.
"""

import argparse
import json
import math
import os
import statistics as stats
import sys

from . import manifest


# ---------------------------------------------------------------- reading

def read_results(folders: list[str]) -> list[dict]:
    """Every `result.json` below the given experiment folders (ARM/lrRATE/seedSEED/result.json)."""
    out = []
    for root in folders:
        for arm in sorted(os.listdir(root)):
            arm_folder = os.path.join(root, arm)
            if not os.path.isdir(arm_folder):
                continue
            for rate in sorted(os.listdir(arm_folder)):
                rate_folder = os.path.join(arm_folder, rate)
                if not (rate.startswith("lr") and os.path.isdir(rate_folder)):
                    continue
                for seed in sorted(os.listdir(rate_folder)):
                    path = os.path.join(rate_folder, seed, "result.json")
                    if os.path.isfile(path):
                        with open(path, encoding="utf-8") as stream:
                            result = json.load(stream)
                        if "failed" not in result and result.get("kl") is not None:
                            result["folder"] = os.path.dirname(path)
                            out.append(result)
    return out


# ---------------------------------------------------------------- the envelope

def upper_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The upper concave hull of (x, y) points, by x (Andrew's monotone chain, upper half)."""
    pts = sorted(set(points))
    hull: list[tuple[float, float]] = []
    for p in pts:
        while len(hull) >= 2:
            (x1, y1), (x2, y2) = hull[-2], hull[-1]
            if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) >= 0:
                hull.pop()
            else:
                break
        hull.append(p)
    return hull


def at_x(hull, x: float):
    """The hull's y at x, linear between its corners; None outside its range."""
    if not hull or x < hull[0][0] - 1e-12 or x > hull[-1][0] + 1e-12:
        return None
    if len(hull) == 1:
        return hull[0][1]
    for (x1, y1), (x2, y2) in zip(hull, hull[1:]):
        if x1 - 1e-12 <= x <= x2 + 1e-12:
            return y1 if x2 == x1 else y1 + (y2 - y1) * (x - x1) / (x2 - x1)
    return None


def at_y(hull, y: float):
    """The smallest x at which the hull's rising part reaches y; None outside its range."""
    rising = [hull[0]] if hull else []
    for p in hull[1:]:
        if p[1] > rising[-1][1]:
            rising.append(p)
        else:
            break
    if not rising or y < rising[0][1] - 1e-12 or y > rising[-1][1] + 1e-12:
        return None
    if len(rising) == 1:
        return rising[0][0]
    for (x1, y1), (x2, y2) in zip(rising, rising[1:]):
        if y1 - 1e-12 <= y <= y2 + 1e-12:
            return x1 + (x2 - x1) * (y - y1) / (y2 - y1)
    return None


def envelope(results: list[dict], baseline, gain: str, kl: str = "kl"):
    """The hull over the baseline arms' (arm, rate) means of (log `kl`, `gain`); [] when a value is missing."""
    groups: dict[tuple, list[dict]] = {}
    for r in results:
        if baseline(r["arm"]):
            groups.setdefault((r["arm"], r["rate"]), []).append(r)
    points = []
    for rows in groups.values():
        values = [(r.get(kl), r.get(gain)) for r in rows]
        if any(k is None or g is None or k <= 0 for k, g in values):
            continue
        points.append((stats.mean(math.log(k) for k, _ in values), stats.mean(g for _, g in values)))
    return upper_hull(points)


# ---------------------------------------------------------------- scores

def banded(value, bands: list[tuple[float, int]], last: int):
    """The score of the first band whose upper limit `value` does not exceed; `last` above every band."""
    if value is None:
        return None
    for limit, score in bands:
        if value <= limit:
            return score
    return last


def outcome_score(dg, b):
    if dg is None:
        return None
    if dg >= 0.30:
        return 3
    if dg >= 0.15:
        return 2
    if dg > b:
        return 1
    if dg >= -b:
        return 0
    if dg >= -0.30:
        return -1
    return -2


def forgetting_score(ratio):
    return banded(ratio, [(0.5, 3), (0.7, 2), (0.9, 1), (1.1, 0), (1.5, -1)], -2)


def time_score(ratio):
    return banded(ratio, [(0.6, 3), (0.8, 2), (0.95, 1), (1.10, 0), (1.5, -1)], -2)


def cost_score(lines: int, internals: int):
    if lines < 150 and internals == 0:
        return 0
    if lines <= 400 and internals <= 1:
        return -1
    return -2


def module_lines(module_ids: list[str], extra_files: list[str]) -> int:
    """Lines of the modules' files and of shared files only they use (named in the rules)."""
    here = os.path.dirname(os.path.abspath(__file__))
    total = 0
    for module_id in module_ids:
        path = os.path.join(here, "modules", module_id.replace("-", "_") + ".py")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as stream:
                total += sum(1 for _ in stream)
    for name in extra_files:
        path = os.path.join(here, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as stream:
                total += sum(1 for _ in stream)
    return total


def geometric_mean(values):
    values = [v for v in values if v is not None and v > 0]
    return math.exp(stats.mean(math.log(v) for v in values)) if values else None


def mean(values):
    values = [v for v in values if v is not None]
    return stats.mean(values) if values else None


def pooled_sd(groups: list[list[float]]):
    """The pooled standard deviation of several groups of seeds; None without two seeds in any group."""
    num, den = 0.0, 0
    for g in groups:
        if len(g) >= 2:
            num += stats.variance(g) * (len(g) - 1)
            den += len(g) - 1
    return math.sqrt(num / den) if den else None


def time_ratio(cell: dict, plain_step: float, plain_steps: float, steps_big: int):
    """(Lotse before + steps on the big corpus × the arm's s/step + Lotse after) / (steps_big × plain's s/step);
    an arm that trains fewer steps than plain (selection, stopping) keeps that share of steps_big."""
    sps, steps = cell.get("time_seconds_per_step"), cell.get("time_steps")
    if sps is None or not steps or not plain_step or not plain_steps:
        return None
    arm_steps = steps_big * steps / plain_steps
    return ((cell.get("time_before_seconds") or 0.0) + arm_steps * sps + (cell.get("time_after_seconds") or 0.0)) / (
        steps_big * plain_step)


def analyse(results: list[dict], rules: dict) -> dict:
    gain_key = rules.get("gain", "cloze_gain")
    qa_key = rules.get("qa", "gain")
    extra_kl = rules.get("kl_extra", "kl_wiki")
    steps_big = int(rules.get("steps_big", 188))
    prefixes = tuple(rules.get("baseline", ["plain"]))

    def baseline(arm):
        return arm in prefixes or any(arm.startswith(p + "-x") for p in prefixes)

    env = envelope(results, baseline, gain_key)
    env_w = envelope(results, baseline, gain_key, extra_kl)
    env_q = envelope(results, baseline, qa_key)
    plain = [r for r in results if r["arm"] == rules.get("plain", "plain")]
    by_rate: dict = {}
    for r in plain:
        by_rate.setdefault(r["rate"], []).append(r[gain_key])
    seeds = max((len(v) for v in by_rate.values()), default=1)
    plain_sd = pooled_sd(list(by_rate.values()))
    band = max(rules.get("band_min", 0.05), 2 * (plain_sd or 0.0) / math.sqrt(max(seeds, 1)))
    plain_step = mean(r.get("time_seconds_per_step") for r in plain)
    plain_steps = mean(r.get("time_steps") for r in plain)
    plain_seconds = mean(r.get("train_seconds") for r in plain)
    plain_memory = mean(r.get("time_peak_memory_bytes") for r in plain)
    # A module reads the reference text itself, or through an instrument it requires (the statistics are measured
    # on the reference fit part): the plan's rule F = min(F, F_w) covers both (method-triage.md section 3.2).
    direct = {m["id"] for m in manifest.MODULES if m.get("reads_reference")}
    reads_reference = direct | {m["id"] for m in manifest.MODULES if set(m.get("requires") or []) & direct}

    def judge_cells(cells, hull, kl_key):
        dgs, ratios = [], []
        for c in cells:
            k, g = c.get(kl_key), c.get(gain_key)
            if k is None or g is None or k <= 0:
                dgs.append(None)
                ratios.append(None)
                continue
            e = at_x(hull, math.log(k))
            dgs.append(None if e is None else g - e)
            x = at_y(hull, g)
            ratios.append(None if x is None else k / math.exp(x))
        return dgs, ratios

    arms = {}
    for arm, meta in rules["arms"].items():
        cells = [r for r in results if r["arm"] == arm]
        if not cells:
            arms[arm] = {"arm": arm, "status": "no runs"}
            continue
        # One cell per (rate, seed); Δg and the KL ratio of the mean per rate against the envelope of means.
        rates = sorted({c["rate"] for c in cells})
        per_rate = []
        for rate in rates:
            rows = [c for c in cells if c["rate"] == rate]
            per_rate.append({"rate": rate, gain_key: mean(c.get(gain_key) for c in rows),
                             "kl": geometric_mean(c.get("kl") for c in rows),
                             extra_kl: geometric_mean(c.get(extra_kl) for c in rows),
                             qa_key: mean(c.get(qa_key) for c in rows)})
        rate_dg, rate_ratio = judge_cells(per_rate, env, "kl")
        cell_dg, _ = judge_cells(cells, env, "kl")
        _, rate_ratio_w = judge_cells(per_rate, env_w, extra_kl) if env_w else ([], [])
        dg = mean(rate_dg)
        kl_ratio = geometric_mean(rate_ratio)
        kl_ratio_w = geometric_mean(rate_ratio_w)
        q = []
        for row in per_rate:
            e = at_x(env_q, math.log(row["kl"])) if row["kl"] and env_q else None
            q.append(None if e is None or row[qa_key] is None else row[qa_key] - e)
        dq = mean(q)
        times = [time_ratio(c, plain_step, plain_steps, steps_big) for c in cells]
        if any(t is None for t in times) and plain_seconds:
            # Runs from before the time breakdown: the measured training time against plain's.
            times = [c["train_seconds"] / plain_seconds if c.get("train_seconds") else None for c in cells]
        t_ratio = mean(times)
        memory = mean(c.get("time_peak_memory_bytes") for c in cells)
        modules = meta.get("modules", [])
        L = outcome_score(dg, band)
        F = forgetting_score(kl_ratio)
        F_w = forgetting_score(kl_ratio_w)
        if F is not None and F_w is not None and (meta.get("reads_reference") or set(modules) & reads_reference):
            F = min(F, F_w)
        T = time_score(t_ratio)
        judged = [s for s in (L, F) if s is not None]
        phi = stats.mean(judged) if judged else None
        speed = bool(meta.get("speed"))
        if speed:
            signs = [None if t is None else (1 - t) for t in times]
            effect = 1 - t_ratio if t_ratio is not None else None
        else:
            signs, effect = cell_dg, dg
        known = [s for s in signs if s is not None]
        agree = sum(1 for s in known if effect is not None and (s > 0) == (effect > 0))
        R = None
        if known:
            share = agree / len(known)
            R = 1 if share == 1 else 0 if share >= 0.75 else -1
            arm_groups = {}
            for c in cells:
                arm_groups.setdefault(c["rate"], []).append(c[gain_key])
            arm_sd = pooled_sd(list(arm_groups.values()))
            if arm_sd is not None and plain_sd and arm_sd > 2 * plain_sd:
                R -= 1
        E = meta.get("evidence", 0)
        C = cost_score(module_lines(modules, meta.get("files", [])), meta.get("internals", 0))
        row = {"arm": arm, "modules": modules, "cells": len(cells), "rates": rates, "dg": dg, "kl_ratio": kl_ratio,
               "kl_ratio_w": kl_ratio_w, "dq": dq, "time_ratio": t_ratio,
               "memory_ratio": memory / plain_memory if memory and plain_memory else None,
               "L": L, "F": F, "F_w": F_w, "T": T, "R": R, "E": E, "C": C, "phi": phi,
               "control": meta.get("control"), "regime": meta.get("regime"), "speed": speed}
        row["S"] = (None if phi is None or T is None or R is None
                    else 3 * phi + 2 * T + R + E + C)
        arms[arm] = row
    for row in arms.values():
        if "status" not in row:
            gate(row, arms, band)
    ranked = sorted((r for r in arms.values() if r.get("status") == "pass" and r.get("S") is not None),
                    key=lambda r: (-r["S"], -r["E"]))
    cap = int(rules.get("cap", 6))
    for index, row in enumerate(ranked):
        row["rank"] = index + 1
        if index >= cap:
            row["status"], row["gate"] = "out", "cap"
    return {"band": band, "plain_sd": plain_sd, "seeds": seeds, "envelope": env, "envelope_w": env_w,
            "envelope_qa": env_q, "plain_seconds_per_step": plain_step, "arms": arms}


def gate(row: dict, arms: dict, band: float):
    """Gates G1 to G6 of the plan, in order; the first that fails decides. A module that fails only on the judged
    outcome but wins on questions by more than 2 b is parked."""
    phi, T, dg, ratio = row["phi"], row["T"], row["dg"], row["kl_ratio"]
    if row.get("regime"):
        row["status"], row["gate"] = "own check", "G6"
        return
    if phi is None or T is None:
        row["status"], row["gate"] = "not judged", "outside the envelope"
        return

    def out(name):
        parked = row["dq"] is not None and row["dq"] > 2 * band
        row["status"], row["gate"] = ("parked" if parked and name in ("G1", "G2", "G3") else "out"), name

    if phi <= 0 and T <= 0:
        return out("G1")
    if phi < 0 and row["time_ratio"] is not None and row["time_ratio"] > 0.8:
        return out("G2")
    if T >= 2 and phi <= 0 and not (dg is not None and dg >= -0.10 and (ratio is None or ratio <= 1.1)):
        return out("G3")
    if row["R"] is not None and (row["R"] <= -2 or (row["R"] == -1 and phi < 2)):
        return out("G4")
    if row["E"] <= 1:
        control = arms.get(row["control"]) if row["control"] else None
        if control is not None and control.get("dg") is not None and dg is not None:
            beats = dg - control["dg"] > band or (
                ratio is not None and control.get("kl_ratio") and ratio / control["kl_ratio"] <= 0.9)
        else:  # the control is the envelope itself (the plain sweep, uniform scaling)
            beats = (dg is not None and dg > band) or (ratio is not None and ratio <= 0.9) or (
                row["speed"] and T >= 1)
        if not beats:
            return out("G5")
    row["status"], row["gate"] = "pass", ("pass; E = -1 needs Φ ≥ 2 in confirmation" if row["E"] < 0 else "pass")


# ---------------------------------------------------------------- confirmation

T_975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262}


def interval(values: list[float]):
    """Mean and the two-sided 95 % t interval of `values`; None for fewer than two."""
    if len(values) < 2:
        return None
    m = stats.mean(values)
    half = T_975.get(len(values) - 1, 1.96) * stats.stdev(values) / math.sqrt(len(values))
    return m, m - half, m + half


def confirm(results: list[dict], rules: dict) -> dict:
    """The confirmation rule of the rules file: each arm's unscaled cell against the envelope of the same seed
    (plain and scaled plain of that seed only), the 95 % interval of the paired Δg per rate, a pass at 2 of 3
    rates with the interval above 0; a speed arm passes with time ratio ≤ 0.85 and every lower bound ≥ -0.10."""
    gain_key = rules.get("gain", "cloze_gain")
    prefixes = tuple(rules.get("baseline", ["plain"]))

    def baseline(arm):
        return arm in prefixes or any(arm.startswith(p + "-x") for p in prefixes)

    seeds = sorted({r["seed"] for r in results if r["arm"] == rules.get("plain", "plain")})
    hulls = {seed: envelope([r for r in results if r["seed"] == seed], baseline, gain_key) for seed in seeds}
    plain = [r for r in results if r["arm"] == rules.get("plain", "plain")]
    plain_seconds = mean(r.get("train_seconds") for r in plain)
    out = {}
    for arm, meta in rules["arms"].items():
        cells = [r for r in results if r["arm"] == arm]
        if not cells:
            continue
        rates = {}
        for rate in sorted({c["rate"] for c in cells}):
            deltas = []
            for c in (c for c in cells if c["rate"] == rate):
                hull = hulls.get(c["seed"])
                e = at_x(hull, math.log(c["kl"])) if hull and c.get("kl") else None
                if e is not None:
                    deltas.append(c[gain_key] - e)
            rates[rate] = {"deltas": deltas, "interval": interval(deltas)}
        time_ratio = (mean(c.get("train_seconds") for c in cells) / plain_seconds) if plain_seconds else None
        above = sum(1 for v in rates.values() if v["interval"] and v["interval"][1] > 0)
        judged = sum(1 for v in rates.values() if v["interval"])
        if meta.get("speed"):
            lows = [v["interval"][1] for v in rates.values() if v["interval"]]
            passed = bool(lows) and time_ratio is not None and time_ratio <= 0.85 and min(lows) >= -0.10
        else:
            passed = above >= min(2, judged) and judged >= 2
        out[arm] = {"rates": rates, "above_zero": above, "judged_rates": judged, "time_ratio": time_ratio,
                    "result": "ready" if passed else "out"}
    return out


# ---------------------------------------------------------------- report

def fmt(value, digits=2):
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def report(result: dict, title: str) -> str:
    lines = [f"# {title}", "",
             f"Noise band b = {result['band']:.3f} nats (plain seed SD {fmt(result['plain_sd'], 3)}, "
             f"{result['seeds']} seeds). Envelope corners (log KL, cloze): "
             + ", ".join(f"({x:.2f}, {y:.2f})" for x, y in result["envelope"]) + ".", "",
             "| Rank | Arm | Δg | KL ratio | KL ratio wiki | ΔQA | Time | Mem | L | F | T | R | E | C | Φ | S | Result |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    rows = sorted(result["arms"].values(), key=lambda r: (r.get("rank") or 999, -(r.get("S") or -99)))
    for r in rows:
        if r.get("status") == "no runs":
            lines.append(f"| | {r['arm']} | | | | | | | | | | | | | | | no runs |")
            continue
        lines.append("| " + " | ".join([fmt(r.get("rank")), r["arm"], fmt(r["dg"]), fmt(r["kl_ratio"]),
                                        fmt(r["kl_ratio_w"]), fmt(r["dq"]), fmt(r["time_ratio"]),
                                        fmt(r["memory_ratio"]), fmt(r["L"]), fmt(r["F"]), fmt(r["T"]),
                                        fmt(r["R"]), fmt(r["E"]), fmt(r["C"]), fmt(r["phi"], 1),
                                        fmt(r["S"], 1), f"{r['status']} ({r['gate']})"]) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="lotse triage", description=__doc__.split("\n\n")[0])
    parser.add_argument("rules")
    parser.add_argument("folders", nargs="+")
    parser.add_argument("--out")
    parser.add_argument("--json")
    parser.add_argument("--title", default="Method triage")
    parser.add_argument("--confirm", action="store_true", help="apply the confirmation rule (per-seed envelope)")
    args = parser.parse_args(argv)
    with open(args.rules, encoding="utf-8") as stream:
        rules = json.load(stream)
    results = read_results(args.folders)
    if args.confirm:
        confirmed = confirm(results, rules)
        lines = [f"# {args.title}", "", "| Arm | Rate | Paired Δg per seed | Mean (95 % CI) | Time ratio | Result |",
                 "| --- | --- | --- | --- | --- | --- |"]
        for arm, row in confirmed.items():
            for rate, v in row["rates"].items():
                ci = v["interval"]
                lines.append(f"| {arm} | {rate:g} | {', '.join(f'{d:+.2f}' for d in v['deltas'])} | "
                             + (f"{ci[0]:+.2f} ({ci[1]:+.2f} to {ci[2]:+.2f})" if ci else "–")
                             + f" | {fmt(row['time_ratio'])} | {row['result']} |")
        text = "\n".join(lines) + "\n"
        result = confirmed
    else:
        result = analyse(results, rules)
        text = report(result, args.title)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as stream:
            stream.write(text)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2, sort_keys=True)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
