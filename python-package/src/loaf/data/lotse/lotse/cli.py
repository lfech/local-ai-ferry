"""`lotse`: the launcher and the tools of Lotse.

    lotse manifest                                  print the slots and modules as JSON (for Luntu)
    lotse plugins                                   list the admin plugins of LOTSE_PLUGINS and their problems
    lotse check  pt|sft|rlhf --config C [--backend B] -- ARGS   resolve a configuration, print the plan
    lotse train  pt|sft|rlhf --config C [--backend B] -- ARGS   train with the modules of the configuration
    lotse statistics --model M --reference R --out DIR
    lotse pullback CHECKPOINT --statistics S [--start M] [--keep 0.5] [--form auto]
    lotse graft CHECKPOINT --start M --target T --out DIR [--scale 1]
    lotse experiment SPEC.json                      every arm of a single-module experiment, then the summary
    lotse experiment SPEC.json --rescore NAME --heldout FILE [--rows N]   a second gain measure for finished runs
    lotse experiment SPEC.json --scale ARM --factors F...   finished runs of ARM scaled toward the start, evaluated

ARGS are the arguments of `swift pt|sft|rlhf`, unchanged. The backend (`lotse.backends`, default MS-SWIFT) trains;
without modules, `train` runs the plain backend.
"""

import argparse
import json
import os
import subprocess
import sys
import time

from . import __version__, arguments, backends, config, manifest



# ---------------------------------------------------------------- train

def resolve(cfg: dict, command: str, argv: list[str], backend: str) -> dict:
    """The resolved plan for `backend`, or ConfigError with every module or argument that the backend refuses."""
    given = arguments.parse(argv)
    plan = config.resolve(cfg, command, config.method_of(given))
    problems = backends.problems(backend, plan, manifest.by_id())
    refused = backends.refused(backend, given) if not problems else []
    if refused:
        problems.append(f"{backends.capabilities(backend)['title']} does not take "
                        f"{', '.join('--' + name for name in refused)}")
    if problems:
        raise config.ConfigError(problems)
    plan["backend"] = backend
    return plan


def prepare(command: str, cfg: dict, argv: list[str], work: str | None, log=print,
            backend: str = backends.DEFAULT) -> tuple[dict, list[str], dict]:
    """Resolve the configuration for `backend`, run the modules' `prepare` hooks and return `(plan, argv,
    environment)`."""
    plan = resolve(cfg, command, argv, backend)
    if not backends.shim(backend).available():
        raise config.ConfigError([f"the backend {backend} is not installed in this environment"])
    given = arguments.parse(argv)
    output = given.get("output_dir")
    if not work:
        if not output:
            raise config.ConfigError(["Lotse needs --output_dir in the MS-SWIFT arguments, or --work"])
        work = os.path.join(output, "lotse")
    os.makedirs(work, exist_ok=True)
    model_folder = given.get("model")
    if plan["modules"] and (not isinstance(model_folder, str) or not os.path.isdir(model_folder)):
        raise config.ConfigError(["Lotse's modules need --model to name a local model folder"])
    plan["model"] = model_folder
    plan["work"] = work
    _entries, paths, _problems = manifest.plugins()
    from . import plugins
    # The run's manifest names every admin plugin that it uses with the digest of its file.
    plan["plugins"] = {m: {"file": paths[m], "sha256": plugins.digest(paths[m])} for m in plan["modules"] if m in paths}
    step = None
    if plan["modules"]:
        import torch
        from . import modules
        step = modules.Prepare(plan, list(argv), work, "cuda" if torch.cuda.is_available() else "cpu", log)
        for module_id, code, _settings in modules.active(plan):
            if hasattr(code, "prepare"):
                before = arguments.parse(step.argv)
                code.prepare(step)
                after = arguments.parse(step.argv)
                changed = [name for name in after if after[name] != before.get(name)]
                refused = backends.refused(backend, changed)
                if refused:
                    raise config.ConfigError([f"{module_id} sets {', '.join('--' + name for name in refused)}, "
                                              f"which the backend {backend} does not take"])
        argv = step.argv
        if torch.cuda.is_available():
            # The passes before training ran in this process: give their cached memory back to the training.
            import gc
            gc.collect()
            torch.cuda.empty_cache()
    environment = dict(step.environment) if step else {}
    argv = backends.shim(backend).configure(plan, argv, environment)
    plan["argv"] = argv
    path = os.path.join(work, "plan.json")
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(plan, stream, indent=2, sort_keys=True)
        stream.write("\n")
    environment["LOTSE_RUN"] = path
    return plan, argv, environment


def run_training(backend: str, command: str, argv: list[str], environment: dict) -> int:
    """The backend's training in this process (one process) or under torchrun with Lotse in every rank."""
    os.environ.update(environment)
    if os.environ.get("NPROC_PER_NODE") or os.environ.get("NNODES"):
        launch = backends.shim(backend).torchrun_args()
        return subprocess.call([sys.executable, "-m", "torch.distributed.run", *launch, "-m", "lotse.worker", command,
                                *argv])
    from . import worker
    return worker.main([command, *argv])


def finish(plan: dict, log=print) -> list[dict]:
    """The modules' `finish` hooks on the final checkpoint, in slot order (pull-back before grafting); each one's
    facts are recorded in the checkpoint's lotse.json."""
    from . import checkpoints, modules
    output = arguments.parse(plan["argv"]).get("output_dir")
    folder = checkpoints.final(output)
    done = []
    if not folder:
        return done
    for module_id, code, settings in modules.active(plan):
        if hasattr(code, "finish"):
            facts = code.finish(modules.Finish(plan, folder, output, log))
            if facts is not None:
                checkpoints.record(folder, module_id, settings, **facts)
                log(f"lotse {module_id}: {facts}")
                done.append(facts)
    return done


def reset_peak_memory():
    import torch
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()


def write_timing(argv: list[str], before: float, swift: float, after: float):
    """`OUTPUT/lotse-timing.json`: Lotse's passes before training, MS-SWIFT's start-up (model loading, data
    preparation), its training loop (steps and seconds per step, from the trainer's own runtime), Lotse's passes
    after it and the peak GPU memory of the training in this process (None under torchrun)."""
    import torch
    output = arguments.parse(argv).get("output_dir")
    loop, steps = None, None
    # MS-SWIFT's logging.jsonl: one JSON object per line; the trainer's final line carries `train_runtime`.
    path = os.path.join(output, "logging.jsonl")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if "train_runtime" in entry:
                    loop = float(entry["train_runtime"])
                    progress = str(entry.get("global_step/max_steps", ""))
                    steps = int(progress.split("/")[0]) if progress.split("/")[0].isdigit() else entry.get("step")
    in_process = torch.cuda.is_available() and not (os.environ.get("NPROC_PER_NODE") or os.environ.get("NNODES"))
    timing = {"before_seconds": before, "swift_seconds": swift, "after_seconds": after, "loop_seconds": loop,
              "startup_seconds": swift - loop if loop is not None else None, "steps": steps,
              "seconds_per_step": loop / steps if loop and steps else None,
              "peak_memory_bytes": torch.cuda.max_memory_allocated() if in_process else None}
    with open(os.path.join(output, "lotse-timing.json"), "w", encoding="utf-8") as stream:
        json.dump(timing, stream, indent=2, sort_keys=True)


# ---------------------------------------------------------------- command line

def read_config(path: str) -> dict:
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def split(argv: list[str]) -> tuple[list[str], list[str]]:
    """Lotse's own arguments and the MS-SWIFT arguments after `--`."""
    if "--" in argv:
        at = argv.index("--")
        return argv[:at], argv[at + 1:]
    return argv, []


def main(argv: list[str] | None = None) -> int:
    own, swift_argv = split(list(sys.argv[1:] if argv is None else argv))
    parser = argparse.ArgumentParser(prog="lotse", description="Collateral-aware training modules for MS-SWIFT.")
    parser.add_argument("--version", action="version", version=f"lotse {__version__}")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("manifest", help="print the slots and modules as JSON")
    sub.add_parser("plugins", help="list the admin plugins of LOTSE_PLUGINS; exit code 1 when one has a problem")
    for name in ("check", "train"):
        p = sub.add_parser(name, help=f"{name} a configuration for a training; its MS-SWIFT arguments follow --")
        p.add_argument("command", choices=manifest.COMMANDS)
        p.add_argument("--backend", choices=list(backends.SHIMS), default=backends.DEFAULT,
                       help=f"the training backend (default {backends.DEFAULT})")
        p.add_argument("--config", help="the Lotse configuration (JSON); without it the run is the plain backend")
        p.add_argument("--work", help="folder for the plan and caches (default: OUTPUT_DIR/lotse)")
    p = sub.add_parser("statistics", help="measure the reference statistics of a model")
    p.add_argument("--model", required=True)
    p.add_argument("--reference", required=True, help="JSONL file of general text")
    p.add_argument("--out", required=True, help="cache folder")
    p.add_argument("--rank", type=int, default=256)
    p.add_argument("--tokens", type=int, default=200000)
    p.add_argument("--fisher", choices=("sampled", "empirical"), default="sampled")
    p.add_argument("--max-length", type=int, default=1024)
    p = sub.add_parser("pullback", help="pull a finished checkpoint back (M5)")
    p.add_argument("checkpoint")
    p.add_argument("--statistics", required=True)
    p.add_argument("--start", help="the start model (needed for full checkpoints)")
    p.add_argument("--keep", type=float, default=0.5)
    p.add_argument("--form", choices=("auto", "diagonal", "kronecker"), default="auto")
    p = sub.add_parser("graft", help="graft the change of a checkpoint onto another model (M4)")
    p.add_argument("checkpoint")
    p.add_argument("--start", required=True, help="the model the checkpoint was trained from")
    p.add_argument("--target", required=True, help="the post-trained model that receives the change")
    p.add_argument("--out", required=True)
    p.add_argument("--scale", type=float, default=1.0)
    p = sub.add_parser("experiment", help="run the arms of a single-module experiment and summarize them")
    p.add_argument("spec", help="the experiment specification (JSON), see lotse.experiment")
    p.add_argument("--rescore", metavar="NAME", help="score the finished runs again on --heldout, without training")
    p.add_argument("--heldout", nargs="+", help="held-out JSONL files for --rescore")
    p.add_argument("--scale", metavar="ARM", help="evaluation only: the finished runs of ARM with their change scaled "
                   "by each of --factors, as the arms ARM-xF")
    p.add_argument("--factors", nargs="+", type=float, help="scale factors for --scale, e.g. 0.25 0.5")
    p.add_argument("--rows", type=int, default=600, help="rows of --heldout to score (default 600)")
    args = parser.parse_args(own)

    if args.action == "manifest":
        json.dump(manifest.manifest(__version__), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    if args.action == "plugins":
        from . import plugins
        entries, paths, problems = manifest.plugins()
        print(f"plugin folders: {', '.join(plugins.folders()) or f'none ({plugins.ENV} is not set)'}")
        for module_id, entry in entries.items():
            print(f"{module_id}: {entry['title']} ({entry['stage']}, slot {entry['slot'] or 'instrument'}) in "
                  f"{paths[module_id]}")
        for problem in problems:
            print(f"problem: {problem}")
        return 1 if problems else 0
    try:
        if args.action in ("check", "train"):
            cfg = read_config(args.config) if args.config else {"modules": {}}
            if args.action == "check":
                plan = resolve(cfg, args.command, swift_argv, args.backend)
                json.dump(plan, sys.stdout, indent=2, sort_keys=True)
                sys.stdout.write("\n")
                return 0
            started = time.time()
            plan, final_argv, environment = prepare(args.command, cfg, swift_argv, args.work, backend=args.backend)
            prepared = time.time()
            reset_peak_memory()
            code = run_training(args.backend, args.command, final_argv, environment)
            trained = time.time()
            if code == 0:
                finish(plan)
                write_timing(final_argv, prepared - started, trained - prepared, time.time() - trained)
            return code
        if args.action == "experiment":
            from . import experiment
            spec = read_config(args.spec)
            if args.scale:
                if not args.factors:
                    parser.error("--scale needs --factors")
                experiment.scale(spec, args.scale, args.factors)
                return 0
            if args.rescore:
                if not args.heldout:
                    parser.error("--rescore needs --heldout")
                print(experiment.table(experiment.rescore(spec, args.rescore, args.heldout, args.rows)))
            else:
                print(experiment.table(experiment.run(spec)))
            return 0
        if args.action == "statistics":
            import torch
            from . import statistics
            path = statistics.ensure(args.model, args.reference, {"rank": args.rank, "tokens": args.tokens,
                                                                  "fisher": args.fisher}, args.out,
                                     device="cuda" if torch.cuda.is_available() else "cpu",
                                     max_length=args.max_length)
            print(path)
            return 0
        if args.action == "pullback":
            from . import checkpoints, modules
            settings = {"keep": args.keep, "form": args.form}
            if not checkpoints.is_adapter(args.checkpoint) and not args.start:
                parser.error("a full checkpoint needs --start")
            plan = {"modules": {"fisher-pullback": settings}, "statistics_file": args.statistics, "model": args.start}
            step = modules.Finish(plan, args.checkpoint, os.path.dirname(os.path.abspath(args.checkpoint)))
            facts = modules.load()["fisher-pullback"].finish(step)
            checkpoints.record(args.checkpoint, "fisher-pullback", settings, **facts)
            print(json.dumps(facts))
            return 0
        if args.action == "graft":
            from . import checkpoints, post
            facts = post.graft(args.checkpoint, args.start, args.target, args.out, args.scale)
            checkpoints.record(args.checkpoint, "graft", {"scale": args.scale, "target": args.target}, **facts)
            print(json.dumps(facts))
            return 0
    except config.ConfigError as error:
        for problem in error.problems:
            print(f"error: {problem}", file=sys.stderr)
        return 2
    return 1
