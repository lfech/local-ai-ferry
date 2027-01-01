"""The plan of a training step: its arguments, batch size, length, cost and the job for the runner."""

import asyncio
from typing import TYPE_CHECKING

from loaf.typed import present

from . import autobatch, datasets, jobs, lotse, metrics, recipes
from .common import ApiError

if TYPE_CHECKING:
    from .backend import Luntu


# What the plan shows for a raw source until the run imports it.
IMPORTED = "dimportedcopy"
MAX_DATASETS = jobs.MAX_DATASETS


def plan_template(chosen, source, detected: dict) -> dict:
    """`{value, choices, needed, reason}`: the MS-SWIFT chat template a step trains with and why. `needed` says that
    nothing decides it, so the start is refused until one is chosen. An export takes the template from the checkpoint's
    args.json, and chat uses the model's own chat template; a deviating choice is therefore named."""
    found, matches = detected.get("template"), detected.get("matches")
    value = chosen or source or found
    choices = list(dict.fromkeys([*([value] if value else []), *(detected.get("choices") or [])]))
    needed = False
    if chosen:
        reason = f"You chose the chat template {chosen}."
        if source and chosen != source:
            reason += f" The earlier step was trained with {source}; changing it can undo what the model learned."
    elif source:
        reason = f"Chat template {source}, as in the step this one continues from."
    elif found == "dummy":
        reason = ("MS-SWIFT knows no chat template for this model and trains on the plain text of the messages. Choose a "
                  "template under the advanced settings if the model shall learn a chat format.")
    elif found and detected.get("decided_by") == "chat_template":
        reason = f"Chat template {found}: it writes the same prompts as the model's own chat template."
    elif found and detected.get("decided_by") == "configuration":
        reason = f"Chat template {found}, named by the model's configuration; the model has no chat template of its own."
    elif found:
        reason = f"Chat template {found}, as MS-SWIFT assigns it to this model."
    elif detected.get("model_type"):
        needed = True
        reason = ("Choose a chat template: MS-SWIFT cannot tell which one this model uses" + (
            ", and none it knows writes the same prompts as the model's own one." if matches == []
            else ". Several equal the model's own one: " + ", ".join(matches) + "." if matches
            else ", and the model has no chat template of its own."))
    else:
        reason = "The chat template could not be checked; MS-SWIFT chooses it when the training starts."
    if value and matches is not None and value not in matches and value != "dummy":
        reason += " It differs from the model's own chat template, which chat uses after an export."
    return {"value": value, "choices": choices, "needed": needed, "reason": reason}


def plan_length(stats: dict, max_length: int, command: str, arguments: dict, limit: int | None = None) -> dict:
    """T5: how many rows exceed max_length and what MS-SWIFT does with them, in plain words. `limit` is the longest
    sequence that the model allows; no longer max length is suggested."""
    strategy = arguments.get("truncation_strategy") or "delete"
    action = {"delete": "dropped", "left": "truncated", "right": "truncated", "split": "split"}.get(strategy, "dropped")
    rows, over = stats["rows"], stats["over"]
    keep_all = max(max_length, stats["longest"])
    advice = f"Max length {keep_all} would keep all of them whole."
    if limit and keep_all > limit:
        keep_all = max(max_length, limit)
        advice = (f"The model reads at most {limit} tokens: shorten the longest rows"
                  + ("." if action == "truncated" else ", or set the truncation strategy to right to cut them."))
    if not over:
        text = f"All {rows} rows fit into {max_length} tokens."
    elif action == "split":
        text = (f"About {over} of {rows} rows are longer than {max_length} tokens; they are split into pieces of "
                f"{max_length} tokens, so no text is lost.")
    elif action == "truncated":
        side = "start" if strategy == "left" else "end"
        text = f"About {over} of {rows} rows are longer than {max_length} tokens and lose their {side}. {advice}"
    else:
        text = (f"About {over} of {rows} rows are longer than {max_length} tokens and will be left out of training. "
                f"{advice}")
    return {"rows": rows, "max_length": max_length, "longest": stats["longest"], "over": over, "strategy": strategy,
            "action": action, "keep_all": keep_all, "limit": limit, "advice": advice if over and action != "split" else None,
            "estimated": True, "text": text}


def plan_cost(stats: dict, arguments: dict, length: dict, global_batch: int, plan: dict | None,
              speed: dict | None) -> dict:
    """T6: steps, trained tokens and memory of a plan; a duration only from an earlier run's measured speed."""
    rows = stats["rows"]
    ratio = arguments.get("split_dataset_ratio") if not arguments.get("val_dataset") else 0
    ratio = ratio if isinstance(ratio, (int, float)) and not isinstance(ratio, bool) and 0 <= ratio < 1 else 0
    train_rows = rows - int(rows * ratio)
    if length["action"] == "split":
        samples, tokens = int(stats["samples_split"] * train_rows / rows), stats["tokens"] * train_rows / rows
    elif length["action"] == "dropped":
        kept = max(0, rows - stats["over"])
        samples = int(kept * train_rows / rows)
        tokens = stats["kept_tokens"] * train_rows / rows
    else:
        samples = train_rows
        tokens = stats["cut_tokens"] * train_rows / rows
    if arguments.get("packing"):
        samples = max(1, -(-int(tokens) // length["max_length"]))
    chosen = arguments.get("num_train_epochs")
    epochs = chosen if isinstance(chosen, (int, float)) else 1
    per_epoch = max(1, -(-samples // max(1, global_batch))) if samples else 0
    steps = int(per_epoch * epochs + 0.999) if per_epoch else 0
    max_steps = arguments.get("max_steps")
    if isinstance(max_steps, int) and not isinstance(max_steps, bool) and max_steps > 0:
        steps = max_steps
    total_tokens = int(tokens * (steps / per_epoch if per_epoch else 0))
    estimate = plan.get("estimate_mib") if isinstance(plan, dict) else None
    seconds = round(total_tokens / 1000 * speed["seconds_per_1k_tokens"]) if speed and steps else None
    amount = (f"{total_tokens / 1e6:.2f} M" if total_tokens >= 1e6 else f"{total_tokens / 1e3:.1f} k"
              if total_tokens >= 1e3 else str(total_tokens))
    parts = [f"{steps} steps", f"about {amount} tokens"]
    if estimate:
        parts.append(f"about {estimate / 1024:.1f} GiB per GPU")
    if seconds is not None:
        parts.append(f"about {max(1, round(seconds / 60))} min (from run {present(speed)['run']})")
    return {"rows": rows, "train_rows": train_rows, "samples": samples, "epochs": epochs, "steps": steps,
            "tokens": total_tokens, "estimate_mib": estimate, "seconds": seconds, "speed": speed if seconds else None,
            "text": ", ".join(parts) + "."}


class StepPlan:
    """The plan of one training step of an account, worked out part by part; every part adds what it finds wrong to `errors`."""

    def __init__(self, luntu: "Luntu", account: str, body: dict):
        self.luntu, self.account, self.body = luntu, account, body
        self.errors: list[str] = []
        self.lotse_record: dict | None = None

    async def result(self) -> dict:
        """`{arguments, yaml, autobatch, errors, job, reference, length, cost, after, early_stop}`; `job` is the runner's
        job (without id) when there are no errors."""
        body = self.body
        if not isinstance(body, dict) or not isinstance(body.get("overrides", {}), dict):
            raise ApiError("the body must be an object with overrides as an object")
        project = self.luntu.store.project(self.account, str(body.get("project", "")))
        recipe = recipes.get(str(body.get("recipe", "")))
        if not project:
            raise ApiError("no such training", 404)
        if not recipe:
            raise ApiError("no such recipe", 404)
        self.recipe, self.overrides = recipe, dict(body.get("overrides") or {})
        available, reason = recipes.availability(recipe, await self.luntu.packages())
        if not available:
            self.errors.append(str(reason))
        await self.luntu.model_types()
        self.model, earlier = self.choose_model(project)
        resolved, paths, ids = self.choose_datasets()
        evaluation = self.choose_evaluation()
        fields_schema = await self.luntu.schema(recipe["command"])
        fields = jobs.schema_index(fields_schema)
        batch_overrides, global_batch = self.batch_settings()
        arguments, template = self.combine_arguments(evaluation, fields)
        rlhf_type = arguments.get("rlhf_type") if recipe["command"] == "rlhf" else None
        reference = self.reference_model(rlhf_type, arguments)
        reference_path = reference["path"] if reference and reference["kind"] == "adapter" else None
        with_reference = {"ref_adapters": [reference_path]} if reference_path else {}
        method = autobatch.profile(recipe["command"], {**arguments, **with_reference})
        if global_batch < method["min_global"]:
            self.errors.append(f"{rlhf_type.upper() if rlhf_type else 'this method'} needs a global batch of at least "
                               f"{method['min_global']}")
        early_stop = self.early_stop(arguments)
        lotse_block, lotse_text = await self.check_lotse(recipe["command"], {**arguments, **with_reference}, ids,
                                                         fields_schema)
        max_length = int(arguments.get("max_length") or 2048)
        batch, info, row_tokens, stats = await self.estimate_batch(resolved, arguments, max_length, global_batch,
                                                                   batch_overrides, method)
        length, cost = self.length_and_cost(stats, max_length, arguments, global_batch, batch)
        shown = {**arguments, **({"model": self.model["model"]} if self.model else {}), **with_reference,
                 **({"dataset": paths} if paths else {}), "output_dir": "/out"}
        result = {"arguments": shown, "yaml": jobs.to_yaml(shown), "autobatch": batch, "errors": self.errors, "job": None,
                  "template": template,
                  "reference": reference, "length": length, "cost": cost, "early_stop": early_stop}
        if earlier is not None:
            result["after"] = {"run": earlier["id"], "status": earlier["status"], "title": earlier["title"],
                               "result": "best checkpoint when the step evaluates, else the last one"}
        if lotse_text:
            result["lotse"] = {"text": lotse_text}
        if not self.errors and batch and self.model and info:
            result["job"] = {
                "account": self.account, "project": project["id"], "type": f"train-{recipe['command']}",
                "recipe": recipe["id"], "recipe_version": recipe.get("version", 1),
                "model": self.model["model"], "datasets": paths, "arguments": arguments, "gpus": None,
                "source": self.model["source"],
                "autobatch": {"auto": True, "global_batch": global_batch, "model": info.to_dict(), "row_tokens": row_tokens,
                              **batch_overrides}}
            if reference_path:
                result["job"]["reference"] = reference_path
            if lotse_block:
                result["job"]["lotse"] = lotse_block
            if earlier is not None:
                result["job"]["after"] = earlier["id"]
            result["recipe"], result["model_path"], result["dataset_ids"] = recipe, body["model"], ids
            result["lotse_record"] = self.lotse_record
        return result

    async def check_lotse(self, command: str, arguments: dict, ids: list[str], schema: dict) -> tuple[dict | None, str | None]:
        """LTS-4: the step's `lotse` block checked against the manifest; `(job block, plan text)`. Off, a block with
        modules or another backend is refused (rule 10), never run as plain MS-SWIFT. The backend's six checks name
        every problem at once; the job and the run record carry the backend always by name."""
        self.lotse_record = None
        block, errors = lotse.read_block(self.body.get("lotse"))
        self.errors += errors
        if block is None:
            return None, None
        if not self.luntu.settings.lotse:
            self.errors.append(lotse.OFF_ERROR)
            return None, None
        try:
            manifest = await self.luntu.lotse_manifest()
        except ApiError as exc:
            self.errors.append(f"Lotse cannot be used: {exc}")
            return None, None
        if manifest.get("swift") and schema.get("swift_version") and manifest["swift"] != schema["swift_version"]:
            self.errors.append(f"Lotse {manifest.get('lotse', '?')} runs with MS-SWIFT {manifest['swift']}, but the "
                               f"worker image has MS-SWIFT {schema['swift_version']}: build the worker image of this "
                               "loaf release")
        self.errors += lotse.problems(block, command, arguments, manifest)
        detected = self.luntu.detection.get("types", {}).get(self.model["model"] if self.model else "", {})
        self.errors += lotse.backend_problems(block, command, arguments, manifest, model_type=detected.get("model_type"),
                                              start_adapter=(self.model or {}).get("adapter_config"))
        job_block: dict = {"modules": block["modules"], "reference": block["reference"], "backend": lotse.backend_of(block),
                           **({"phases": block["phases"]} if block.get("phases") else {})}
        record = {**job_block, "version": manifest.get("lotse"), "reference_name": None}
        if lotse.needs_reference(block, manifest):
            dataset = self.luntu.lotse_reference(self.account, block["reference"]) if block["reference"] else None
            validation = self.body.get("val_dataset")
            self.errors += lotse.reference_problems(block, manifest, dataset, [*ids, *([str(validation)] if validation else [])])
            if dataset and dataset["usable"]:
                job_block.update(reference_path=dataset["path"], reference_name=dataset["name"])
                record["reference_name"] = dataset["name"]
        self.lotse_record = record
        return job_block, lotse.plan_text(block, manifest)

    def choose_model(self, project: dict) -> tuple[dict | None, dict | None]:
        """The model that the step starts from, and the earlier step that it waits for."""
        body, model, earlier = self.body, None, None
        after = body.get("after")
        if body.get("model") == "@result" and not after:
            self.errors.append("the result of a previous step needs after")
        elif after is not None:
            try:
                earlier, continued = self.luntu.resolve_after(self.account, project, after)
                model = continued if body.get("model") == "@result" else None
            except ApiError as exc:
                self.errors.append(str(exc))
        if model is None and body.get("model") != "@result":
            try:
                model = self.luntu.resolve_model(self.account, body.get("model"))
            except ApiError as exc:
                self.errors.append(str(exc))
        return model, earlier

    def choose_datasets(self) -> tuple[list[dict], list[str], list[str]]:
        """The training datasets, their paths in the worker and their IDs."""
        effective_rlhf = self.recipe["defaults"].get("rlhf_type")
        if isinstance(self.overrides.get("rlhf_type"), str):
            effective_rlhf = self.overrides["rlhf_type"]
        chosen = self.body.get("datasets")
        if not isinstance(chosen, list) or not 0 < len(chosen) <= MAX_DATASETS \
                or not all(isinstance(i, str) for i in chosen) or len(set(chosen)) != len(chosen):
            raise ApiError(f"datasets must list 1 to {MAX_DATASETS} different dataset ids")
        resolved: list[dict] = []
        paths: list[str] = []
        ids: list[str] = []
        for identifier in chosen:
            try:
                found = self.luntu.resolve_dataset(self.account, identifier, check=False)
                item = found["item"]
                if found["importable"]:
                    item = self.luntu.source_item(item["id"], self.luntu.sources()[item["id"]])
                if item["missing"]:
                    self.errors.append(f"dataset {item['name']} is missing: its files are gone")
                elif not item["valid"]:
                    self.errors.append(f"dataset {item['name']} has errors: {item['errors'][0]}")
                elif reason := datasets.command_accepts(self.recipe["command"], item["format"], effective_rlhf):
                    self.errors.append(f"dataset {item['name']}: {reason}")
                resolved.append(found)
                ids.append(identifier)
                paths.append(found["path"] or f"/datasets/accounts/{IMPORTED}{len(paths)}/{datasets.DATA_FILE}")
            except ApiError as exc:
                self.errors.append(str(exc))
        if len(set(paths)) != len(paths):
            self.errors.append("choose each dataset only once")
        return resolved, paths, ids

    def choose_evaluation(self) -> dict:
        """The arguments of the validation dataset, when the step has one."""
        chosen = self.body.get("val_dataset")
        if not chosen:
            return {}
        if str(chosen) in self.body["datasets"]:
            self.errors.append("the validation dataset must not be one of the training datasets")
        try:
            return jobs.eval_arguments(self.luntu.evaluation_path(self.account, str(chosen)))
        except ApiError as exc:
            self.errors.append(str(exc))
            return {}

    def batch_settings(self) -> tuple[dict, int]:
        """The batch values that the user set, and the global batch size. What only Luntu knows leaves the overrides."""
        batch_keys = {"nproc": self.overrides.pop("NPROC_PER_NODE", None),
                      "per_device_batch": self.overrides.get("per_device_train_batch_size"),
                      "grad_accum": self.overrides.get("gradient_accumulation_steps")}
        batch_overrides = {}
        for key, value in batch_keys.items():
            if value in (None, ""):
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                self.errors.append(f"{key} must be a whole number of at least 1")
            else:
                batch_overrides[key] = value
        global_batch = self.overrides.pop("global_batch_size", self.recipe["defaults"].get("global_batch_size"))
        if isinstance(global_batch, bool) or not isinstance(global_batch, int) or not 0 < global_batch <= jobs.MAX_GLOBAL_BATCH:
            self.errors.append("global_batch_size must be a whole number up to 4096")
            global_batch = self.recipe["global_batch"]
        return batch_overrides, global_batch

    def combine_arguments(self, evaluation: dict, fields: dict) -> tuple[dict, dict | None]:
        """The arguments of MS-SWIFT, the user's last, and the chat template of the model."""
        model = self.model
        defaults = {k: v for k, v in self.recipe["defaults"].items() if k not in recipes.LUNTU_SETTINGS}
        detected = self.luntu.detection.get("types", {}).get(model["model"] if model else "", {})
        found = {}
        if detected.get("explicit_type"):
            found["model_type"] = detected["model_type"]
        if detected.get("template"):
            found["template"] = detected["template"]
        user, user_errors = jobs.validate_arguments(self.overrides, fields)
        self.errors += user_errors
        template = plan_template(user.get("template"), model.get("extra", {}).get("template"), detected) if model else None
        if template and template["needed"]:
            self.errors.append(template["reason"])
        arguments = {**recipes.FIXED, **defaults, **found, **(model["extra"] if model else {}), **evaluation, **user}
        # T9: evaluate at every saved checkpoint, so that the best one is known and kept.
        if "save_steps" in user and "eval_steps" not in user:
            arguments["eval_steps"] = arguments["save_steps"]
        if model and model["adapters"]:
            arguments.setdefault("adapters", [model["adapters"]])
        return arguments, template

    def reference_model(self, rlhf_type, arguments: dict) -> dict | None:
        """T3: DPO and KTO with LoRA on a LoRA checkpoint compare against that checkpoint, not the bare base model."""
        if rlhf_type not in jobs.REFERENCE_TYPES:
            return None
        model = self.model
        path = model["model"] if model else None
        if arguments.get("tuner_type") == "full":
            return {"kind": "copy", "path": path, "text": "Reference: a frozen copy of the model this step starts from."}
        if model and isinstance(arguments.get("adapters"), list) and arguments["adapters"] \
                and str(arguments["adapters"][0]).startswith("/ckpt/"):
            return {"kind": "adapter", "path": arguments["adapters"][0],
                    "text": "Reference: the LoRA adapter this step starts from (the model before this step)."}
        return {"kind": "base", "path": path,
                "text": "Reference: the model this step starts from, with the new adapter switched off."}

    def early_stop(self, arguments: dict) -> dict | None:
        early = arguments.get("early_stop_interval")
        if not isinstance(early, int) or isinstance(early, bool) or early <= 0:
            return None
        share = arguments.get("split_dataset_ratio")
        if not arguments.get("val_dataset") and not (isinstance(share, (int, float)) and share > 0):
            self.errors.append("early stopping needs an evaluation: hold out a share of the data or choose a validation "
                               "dataset")
        return {"patience": early,
                "text": f"Training stops after {early} evaluations without a better "
                        f"{metrics.metric_label(arguments.get('metric_for_best_model'))}."}

    async def estimate_batch(self, resolved: list[dict], arguments: dict, max_length: int, global_batch: int,
                             batch_overrides: dict, method: dict):
        """The batch size that fits the GPUs, which `arguments` receive, with the model's facts, the longest row and the
        lengths of the rows."""
        status, answer = await self.luntu.runner.call("GET", "/gpus")
        gpus: dict = answer if status == 200 else {"mode": "cpu", "gpus": []}
        batch = row_tokens = info = None
        locals_ = [found["local"] for found in resolved]
        stats = await asyncio.to_thread(datasets.length_stats, locals_, max_length) if locals_ else None
        if self.model:
            try:
                counts = [await asyncio.to_thread(datasets.row_tokens, local) for local in locals_]
                # The longest row of any chosen dataset bounds the sample; a dataset that cannot be read gives no bound.
                known = [count for count in counts if count is not None]
                row_tokens = max(known) if known and len(known) == len(counts) else None
                info = autobatch.read_model_info(self.model["folder"])
                batch = autobatch.plan(
                    info, method="full" if arguments.get("tuner_type") == "full" else "lora",
                    dtype=str(arguments.get("torch_dtype") or ("float32" if gpus["mode"] == "cpu" else info.dtype)),
                    max_length=max_length,
                    checkpointing=bool(arguments.get("gradient_checkpointing", True)), global_batch=global_batch,
                    gpus=gpus["gpus"], lora_rank=int(arguments.get("lora_rank") or 8), overrides=batch_overrides,
                    row_tokens=row_tokens, quant_bits=autobatch.quantization_bits(arguments),
                    packing=bool(arguments.get("packing")), **method)
                arguments.update(per_device_train_batch_size=batch["per_device_batch"],
                                 gradient_accumulation_steps=batch["grad_accum"])
            except (ValueError, OSError, TypeError) as exc:
                self.errors.append(f"cannot estimate the batch size: {exc}")
        return batch, info, row_tokens, stats

    def length_and_cost(self, stats: dict | None, max_length: int, arguments: dict, global_batch: int,
                        batch: dict | None) -> tuple[dict | None, dict | None]:
        if not stats or not stats["rows"]:
            return None, None
        limit = autobatch.context_limit(self.model["folder"]) if self.model else None
        length = plan_length(stats, max_length, self.recipe["command"], arguments, limit)
        if length["action"] == "dropped" and length["over"] == length["rows"]:
            self.errors.append(f"no row would be trained: all {length['rows']} rows are longer than max length {max_length}. "
                               + length["advice"])
        model = self.body.get("model")
        speed = self.luntu.measured_speed(self.account, str(model), self.recipe, lotse.backend_of(self.body.get("lotse"))) \
            if model != "@result" else None
        return length, plan_cost(stats, arguments, length, global_batch, batch, speed)
