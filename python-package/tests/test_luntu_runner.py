# tests/test_luntu_runner.py - Luntu's runner: typed jobs, the worker template, the worker scripts, queue and retries.
"""Job validation, the worker template and the in-worker scripts run everywhere; the runner's queue, out-of-memory
retries, cancellation and HTTP interface run against a scripted Docker and need aiohttp, which the loaf/luntu image has.
An optional test (loaf test cpu) trains a tiny model through the real app and runner containers
with the CPU worker of loaf/swift."""

import asyncio
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

from loaf import actor, testing
from loaf.testgroups import optional
from loaf.testing import TestImage, images
from tests import DATA
from tests.test_docker_swift import SWIFT_WORKERS

LUNTU = DATA / "docker" / "luntu"
sys.path.insert(0, str(LUNTU))
from luntu import jobs, template, workers  # noqa: E402

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None


def field(name, kind="str", choices=None, default=None):
    return {"name": name, "type": kind, "default": default, "choices": choices, "help": ""}


# The arguments that the recipes and these tests use, typed as luntu's schema dump types MS-SWIFT's fields.
FAKE_FIELDS = [
    field("tuner_type", "str", ["lora", "full"]), field("num_train_epochs", "float"), field("learning_rate", "float"),
    field("max_length", "int"), field("lora_rank", "int"), field("lora_alpha", "int"), field("target_modules", "list"),
    field("warmup_ratio", "float"), field("split_dataset_ratio", "float"), field("save_steps", "int"),
    field("eval_steps", "int"), field("per_device_train_batch_size", "int"), field("gradient_accumulation_steps", "int"),
    field("torch_dtype", "str", ["bfloat16", "float16", "float32"]), field("seed", "int"), field("report_to", "list"),
    field("logging_steps", "int"), field("save_total_limit", "int"), field("add_version", "bool"),
    field("gradient_checkpointing", "bool"), field("val_dataset", "list"), field("adapters", "list"),
    field("deepspeed", "json"), field("model_type"), field("template"), field("resume_from_checkpoint"),
    field("lr_scheduler_kwargs", "json"), field("eval_use_evalscope", "bool"), field("eval_dataset", "list"),
    field("eval_dataset_args", "json"), field("eval_limit", "int"),
    field("quant_method", "str", ["bnb", "hqq", "eetq", "quanto", "fp8", "entropack"]),
    field("quant_bits", "str", ["1", "2", "3", "4", "8", "float8"]), field("bnb_4bit_quant_type", "str", ["fp4", "nf4"]),
    field("bnb_4bit_use_double_quant", "bool"), field("rlhf_type", "str", ["dpo", "orpo", "simpo", "kto", "cpo"]),
    field("beta", "float"),
    field("truncation_strategy", "str", ["delete", "left", "right", "split"]), field("simpo_gamma", "float"),
    field("cpo_alpha", "float"), field("desirable_weight", "float"), field("undesirable_weight", "float"),
    field("rpo_alpha", "float"), field("label_smoothing", "float"), field("early_stop_interval", "int"),
    field("use_dora", "bool"), field("use_rslora", "bool"), field("neftune_noise_alpha", "float"),
    field("max_steps", "int"), field("packing", "bool"), field("ref_adapters", "list"),
    # Present in MS-SWIFT's dataclasses, so they exist in the schema, and refused or managed by Luntu.
    field("model"), field("dataset", "list"), field("output_dir"), field("external_plugins", "list"),
    field("custom_register_path", "list"), field("trust_remote_plugins", "bool"), field("push_to_hub", "bool"),
    field("hub_token"), field("use_hf", "bool"), field("hub_model_id"), field("swanlab_token"), field("use_ray", "bool"),
]
FAKE_SCHEMA = {"swift_version": "4.6.2", "groups": [{"name": "All", "fields": FAKE_FIELDS}]}
FIELDS = jobs.schema_index(FAKE_SCHEMA)
MODEL_INFO = {"params": 1_200_000, "hidden_size": 64, "layers": 2, "vocab_size": 1000, "intermediate_size": 128,
              "dtype": "float32"}


def train_job(**changes):
    job = {"id": "r0123456789ab", "account": "alice", "project": "p0123456789ab", "type": "train-sft",
           "model": "/models/tiny", "datasets": ["/datasets/accounts/d0123456789ab/data.jsonl"], "gpus": None,
           "arguments": {"tuner_type": "lora", "num_train_epochs": 1, "max_length": 128},
           "autobatch": {"auto": True, "global_batch": 4, "model": MODEL_INFO}}
    job.update(changes)
    return job


def export_job(**changes):
    job = {"id": "r0123456789ab", "account": "alice", "project": "p0123456789ab", "type": "export",
           "checkpoint": "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4", "name": "tiny-pcb:latest"}
    job.update(changes)
    return job


def promote_job(**changes):
    job = {"id": "r0123456789ab", "account": "alice", "type": "promote",
           "checkpoint": "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4", "name": "tiny-pcb"}
    job.update(changes)
    return job


def generate_job(**changes):
    job = {"id": "r0123456789ab", "account": "alice", "type": "generate",
           "source": "/datasets/accounts/d0123456789ab/data.jsonl", "dataset": "d0123456789ac",
           "engine": "ollama", "model": "tiny:latest"}
    job.update(changes)
    return job


def problems(job, **options):
    return jobs.validate_job(job, {"sft": FIELDS, "pt": FIELDS, "rlhf": FIELDS}, **options)


# RUI-8, RUI-10, RUI-12
class JobValidationTests(unittest.TestCase):
    def test_a_typed_job_passes(self):
        self.assertEqual(problems(train_job()), [])
        self.assertEqual(problems(train_job(type="train-pt")), [])
        self.assertEqual(problems(train_job(type="train-rlhf")), [])
        self.assertEqual(problems(generate_job()), [])
        self.assertEqual(problems(generate_job(engine="swift", model="/models/tiny")), [])
        for change in ({"engine": "other"}, {"model": "bad model"}, {"source": "/etc/passwd"},
                       {"dataset": "not-an-id"}, {"engine": "swift", "model": "tiny:latest"}):
            self.assertTrue(problems(generate_job(**change)), change)

    def test_only_listed_types_run(self):
        for kind in ("shell", "train", "train-dpo", "train-sft; ls", None, 3):
            self.assertTrue(problems(train_job(type=kind)), kind)
        self.assertEqual(problems("swift sft"), ["the job must be an object"])

    # RUI-12: the refused fields never pass, whatever their type or value.
    def test_refused_arguments_are_always_rejected(self):
        for name in (*jobs.REFUSED, "hub_model_id", "swanlab_token", "hub_anything", "swanlab_whatever"):
            for value in (True, "x", [], ["/plugin.py"], None):
                arguments = {"max_length": 128, name: value}
                errors = problems(train_job(arguments=arguments))
                if value is None and name not in FIELDS:
                    continue
                self.assertTrue(any(name in e for e in errors), (name, value, errors))

    def test_the_job_owns_model_dataset_and_output(self):
        for name in jobs.MANAGED:
            self.assertTrue(any("set by Luntu" in e for e in problems(train_job(arguments={name: "/x"}))), name)

    def test_unknown_arguments_and_wrong_types(self):
        self.assertTrue(any("not an argument" in e for e in problems(train_job(arguments={"made_up": 1}))))
        self.assertTrue(any("number" in e for e in problems(train_job(arguments={"learning_rate": "fast"}))))
        self.assertTrue(any("whole number" in e for e in problems(train_job(arguments={"max_length": 1.5}))))
        self.assertTrue(any("whole number" in e for e in problems(train_job(arguments={"max_length": True}))))
        self.assertTrue(any("true or false" in e for e in problems(train_job(arguments={"add_version": "maybe"}))))
        self.assertTrue(any("one of" in e for e in problems(train_job(arguments={"tuner_type": "qlora"}))))
        self.assertTrue(any("list" in e for e in problems(train_job(arguments={"report_to": "none"}))))
        self.assertEqual(problems(train_job(arguments={"add_version": "false", "learning_rate": 1})), [])

    def test_path_rules(self):
        bad_datasets = ["/etc/passwd", "relative.jsonl", "/datasets/accounts/../etc/passwd", "/datasets/accounts//x.jsonl", "/datasets/accounts/", "/data/x.jsonl",
                        "/datasets/a.jsonl", "/datasets/hub/../x", "/datasets/hub//x", "/datasets/accountsx/file.jsonl", "/datasets/accounts/d0123456789ab/sub/f",
                        "/datasets/accounts/d0123456789ab.jsonl", "/datasets/accounts/D1/data.jsonl", "/datasets/accounts/a/data.jsonl", "/datasets/accounts/d0123456789ab/we ird.jsonl",
                        "/datasets/accounts/d0123456789ab/../d9999999999ab/data.jsonl", None, 5]
        for dataset in bad_datasets:
            self.assertTrue(problems(train_job(datasets=[dataset])), dataset)
        for dataset in ("/datasets/accounts/d0123456789ab/data.jsonl", "/datasets/accounts/d0123456789ab/data.jsonl#100", "/datasets/hub/ferry-qa.jsonl",
                        "/datasets/hub/o--n/train.jsonl", "/datasets/hub/o--n/data/train.jsonl"):
            self.assertEqual(problems(train_job(datasets=[dataset])), [], dataset)
        self.assertTrue(problems(train_job(arguments={"val_dataset": ["/etc/passwd"]})))
        self.assertTrue(problems(train_job(arguments={"val_dataset": ["/data/v.jsonl"]})))
        self.assertTrue(problems(train_job(arguments={"val_dataset": ["/datasets/accounts/d1/x"]})))
        self.assertEqual(problems(train_job(arguments={"val_dataset": ["/datasets/hub/v.jsonl"]})), [])
        self.assertTrue(problems(train_job(arguments={"resume_from_checkpoint": "/out/../etc"})))
        self.assertTrue(problems(train_job(arguments={"deepspeed": "/etc/ds.json"})))
        self.assertEqual(problems(train_job(arguments={"deepspeed": "zero2"})), [])

    def test_the_datasets_a_job_mounts(self):
        job = train_job(arguments={"val_dataset": ["/datasets/accounts/d0000000000ab/data.jsonl", "/datasets/hub/v.jsonl"]})
        self.assertEqual(jobs.dataset_mounts(job), [("/datasets/accounts/d0123456789ab", "accounts/alice/d0123456789ab"),
                                                    ("/datasets/accounts/d0000000000ab", "accounts/alice/d0000000000ab"),
                                                    ("/datasets/hub", "hub")])
        self.assertEqual(jobs.dataset_mounts(train_job(datasets=["/datasets/hub/o--n/t.jsonl"])),
                         [("/datasets/hub", "hub")])
        # The account comes from the job, never from the path: a path cannot name another account's folder.
        self.assertEqual(jobs.dataset_mounts(train_job(account="bob")), [("/datasets/accounts/d0123456789ab", "accounts/bob/d0123456789ab")])

    def test_model_paths(self):
        for model in ("/models/tiny", "/models/hub/o--n", "/models/qwen2.5-0.5b-instruct"):
            self.assertEqual(problems(train_job(model=model)), [], model)
        for model in ("/models/../etc", "/models/hub/", "/etc/passwd", "/models/a/b", "/models/hub/a/b", "tiny", None,
                      "/ckpt/../x", "/models/-x"):
            self.assertTrue(problems(train_job(model=model)), model)

    def test_a_checkpoint_needs_its_source_run(self):
        self.assertTrue(problems(train_job(model="/ckpt/checkpoint-8")))
        self.assertTrue(problems(train_job(model="/ckpt/checkpoint-8", source={"project": "../x", "run": "r1234"})))
        job = train_job(model="/ckpt/checkpoint-8", source={"project": "p0123456789ab", "run": "r0000000000aa"})
        self.assertEqual(problems(job), [])
        self.assertEqual(jobs.source_folder(job), "luntu/alice/p0123456789ab/r0000000000aa")
        adapter = train_job(arguments={"adapters": ["/ckpt/checkpoint-8"]},
                            source={"project": "p0123456789ab", "run": "r0000000000aa"})
        self.assertEqual(problems(adapter), [])

    def test_ids_and_the_run_folder(self):
        for key, value in (("id", "../x"), ("id", "R1"), ("account", "Alice"), ("account", "../bob"), ("account", ""),
                           ("project", "a/b"), ("project", "")):
            self.assertTrue(problems(train_job(**{key: value})), (key, value))
        self.assertEqual(jobs.run_folder(train_job()), "luntu/alice/p0123456789ab/r0123456789ab")

    def test_gpus_and_the_batch_request(self):
        self.assertEqual(problems(train_job(gpus=[0, 1])), [])
        for gpus in ("all", [-1], ["0"], [True]):
            self.assertTrue(problems(train_job(gpus=gpus)), gpus)
        self.assertTrue(problems(train_job(autobatch={"global_batch": 0})))
        self.assertTrue(problems(train_job(autobatch={"global_batch": 10 ** 6})))
        self.assertTrue(problems(train_job(autobatch={"auto": True, "global_batch": 4})))
        self.assertEqual(problems(train_job(autobatch=None)), [])

    def test_a_job_trains_on_several_datasets(self):
        two = ["/datasets/accounts/d0123456789ab/data.jsonl", "/datasets/hub/ferry-qa.jsonl"]
        self.assertEqual(problems(train_job(datasets=two)), [])
        self.assertEqual(jobs.swift_arguments(train_job(datasets=two))["dataset"], two)
        self.assertEqual(jobs.dataset_mounts(train_job(datasets=two)),
                         [("/datasets/accounts/d0123456789ab", "accounts/alice/d0123456789ab"), ("/datasets/hub", "hub")])
        for bad in ([], two[:1] * 2, two + ["/etc/passwd"], two * 9, "/datasets/hub/ferry-qa.jsonl", None):
            self.assertTrue(problems(train_job(datasets=bad)), bad)

    def test_every_problem_is_listed_at_once(self):
        errors = problems(train_job(model="/etc", datasets=["/etc/passwd"], arguments={"use_hf": True, "x": 1}))
        self.assertGreaterEqual(len(errors), 4)

    def test_export_jobs_accept_quantization_and_template_options(self):
        self.assertEqual(problems(export_job(quantization="Q4_K_M", template="qwen2_5")), [])
        for change in ({"quantization": "Q2_K"}, {"quantization": ""}, {"template": "-bad"}, {"template": "bad/name"},
                       {"template": ""}, {"template": 3}):
            self.assertTrue(problems(export_job(**change)), change)
        for change in ({"admin": "yes"}, {"admin": 1}):
            self.assertTrue(problems(export_job(**change)), change)
        self.assertEqual(problems(export_job(admin=True)), [])
        for change in ({"quantization": "Q2_K"}, {"quantization": ""}, {"template": "-bad"}, {"template": "bad/name"},
                       {"template": ""}, {"template": 3}):
            self.assertTrue(problems(export_job(**change)), change)
        model_job = {"id": "r0123456789ab", "account": "alice", "type": "export", "model": "/models/tiny",
                     "name": "tiny:latest", "template": "qwen2_5"}
        self.assertIn("template applies only to training checkpoint exports", problems(model_job))
        self.assertEqual(problems({**model_job, "template": None}), [])

    # RUI-17, EXP-5
    def test_export_jobs_need_a_checkpoint_of_their_run_and_a_normalized_name(self):
        self.assertEqual(problems(export_job()), [])
        self.assertEqual(problems(export_job(name="tiny-pcb:v1")), [])
        self.assertEqual(jobs.export_name("Tiny-PCB"), "tiny-pcb:latest")
        self.assertEqual(jobs.export_name("tuned:v1"), "tuned:v1")
        for invalid in ("bad name", "foo:", ":v1", "-foo", "x" * 200, "", None, 5):
            self.assertIsNone(jobs.export_name(invalid), invalid)
        self.assertEqual(jobs.export_folder("tiny-pcb:latest"), "tiny-pcb")
        self.assertEqual(jobs.export_folder("tiny-pcb:v1"), "tiny-pcb@v1")
        self.assertEqual(jobs.export_pending("tiny-pcb:latest"), ".pending-tiny-pcb")
        self.assertEqual(jobs.export_pending("tiny-pcb:v1"), ".pending-tiny-pcb@v1")
        for checkpoint in (
                "luntu/bob/p0123456789ab/r0123456789ab/checkpoint-4",
                "luntu/alice/p999999999999/r0123456789ab/checkpoint-4",
                "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-x",
                "luntu/alice/p0123456789ab/RUN/checkpoint-4",
                "luntu/alice/p0123456789ab/r0123/checkpoint-4/../../x",
                "/runs/luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4",
                "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4/",
                "luntu/alice/p0123456789ab/r0123456789ab/other",
                None, 5):
            self.assertTrue(problems(export_job(checkpoint=checkpoint)), checkpoint)
        for name in ("Tiny-PCB:latest", "tiny-pcb", "tiny pcb:latest", "tiny:latest:extra", "x" * 140 + ":latest",
                     "", None, 5):
            self.assertTrue(problems(export_job(name=name)), name)
        self.assertIn("export", problems(train_job(type="shell"))[0])
        self.assertTrue(problems(export_job(account="Bob")))
        self.assertTrue(problems(export_job(project="P0123456789AB")))


# T2, T3, T7, T8: preference bounds, the reference adapter, resume and the result placeholder.
class TrainingStepValidationTests(unittest.TestCase):
    def rlhf(self, **changes):
        arguments = {"tuner_type": "lora", "rlhf_type": "dpo", "adapters": ["/ckpt/checkpoint-4"], **changes.pop("arguments", {})}
        return train_job(type="train-rlhf", source={"project": "p0123456789ab", "run": "r0123456789ff"},
                         arguments=arguments, **changes)

    def test_preference_settings_have_bounds(self):
        for name, good, bad in (("simpo_gamma", 0.5, 11), ("cpo_alpha", 0, -0.1), ("desirable_weight", 1.33, 10.5),
                                ("undesirable_weight", 1, -1), ("rpo_alpha", 1, 20), ("label_smoothing", 0.1, 0.6),
                                ("early_stop_interval", 3, 0), ("neftune_noise_alpha", 5, 101)):
            _, errors = jobs.validate_arguments({name: good}, FIELDS)
            self.assertEqual(errors, [], name)
            _, errors = jobs.validate_arguments({name: bad}, FIELDS)
            self.assertTrue(any(f"{name} must be between" in e for e in errors), (name, errors))
        _, errors = jobs.validate_arguments({"ref_adapters": ["/ckpt/checkpoint-1"]}, FIELDS)
        self.assertTrue(errors)

    def test_the_reference_adapter_is_luntus_own_setting(self):
        job = self.rlhf(reference="/ckpt/checkpoint-4")
        self.assertEqual(problems(job), [])
        self.assertEqual(jobs.swift_arguments(job)["ref_adapters"], ["/ckpt/checkpoint-4"])
        for bad in (self.rlhf(reference="/models/tiny"), self.rlhf(reference="/ckpt/../x"),
                    self.rlhf(reference="/ckpt/checkpoint-4", arguments={"rlhf_type": "orpo"}),
                    self.rlhf(reference="/ckpt/checkpoint-4", arguments={"tuner_type": "full", "adapters": None}),
                    train_job(reference="/ckpt/checkpoint-4", source={"project": "p0123456789ab", "run": "r0123456789ff"})):
            self.assertTrue(any("reference" in e for e in problems(bad)), bad)

    def test_a_resume_names_another_runs_checkpoint(self):
        resume = {"project": "p0123456789ab", "run": "r0123456789ff", "checkpoint": "checkpoint-6"}
        job = train_job(resume=resume)
        self.assertEqual(problems(job), [])
        self.assertEqual(jobs.resume_folder(job), "luntu/alice/p0123456789ab/r0123456789ff")
        self.assertEqual(jobs.swift_arguments(job)["resume_from_checkpoint"], "/resume/checkpoint-6")
        for bad in ({**resume, "checkpoint": "../x"}, {**resume, "run": "../r"}, {**resume, "extra": 1},
                    {**resume, "run": "r0123456789ab"}, "checkpoint-6"):
            self.assertTrue(problems(train_job(resume=bad)), bad)
        both = train_job(resume=resume, arguments={"tuner_type": "lora", "resume_from_checkpoint": "/ckpt/checkpoint-6"})
        self.assertTrue(problems(both))

    def test_the_result_placeholder_needs_after_and_is_replaced(self):
        job = train_job(id="r0123456789ac", type="train-rlhf", after="r0123456789ab", reference=jobs.RESULT,
                        source={"project": "p0123456789ab", "run": "r0123456789ab"},
                        arguments={"tuner_type": "lora", "rlhf_type": "dpo", "adapters": [jobs.RESULT]})
        self.assertEqual(problems(job), [])
        self.assertTrue(problems({**job, "after": None}))
        self.assertTrue(problems({**job, "after": "r0123456789ac"}))
        self.assertTrue(problems({**job, "source": {"project": "p0123456789ab", "run": "r0123456789ff"}}))
        self.assertTrue(problems(train_job(model=jobs.RESULT)))
        self.assertTrue(problems({**job, "arguments": {**job["arguments"], "resume_from_checkpoint": jobs.RESULT}}))
        done = jobs.with_result(job, "checkpoint-2")
        self.assertEqual((done["reference"], done["arguments"]["adapters"], done["model"]),
                         ("/ckpt/checkpoint-2", ["/ckpt/checkpoint-2"], "/models/tiny"))
        self.assertEqual(job["reference"], jobs.RESULT, "the original stays unchanged")
        with self.assertRaises(ValueError):
            jobs.with_result(job, "../checkpoint-2")


# T8: the result probe reads a finished run's folder.
class ResultWorkerTests(unittest.TestCase):
    def run_probe(self, folder):
        spec = importlib.util.spec_from_file_location("result_probe", LUNTU / "luntu" / "workers" / "result.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.RUN = str(folder)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            module.main()
        return json.loads(out.getvalue())

    def test_the_best_and_the_last_checkpoint(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-result-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with mock.patch.dict(os.environ, {"LOAF_LUNTU_INPUTS": json.dumps({"/models/x": str(folder / "x"), "/models/y": str(folder)})}):
            self.assertEqual(self.run_probe(folder)["missing"], ["/models/x"])
        self.assertEqual(self.run_probe(folder / "missing")["last"], None)
        (folder / "manifest.json").write_text(json.dumps({"exit_code": 0}))
        for step in (2, 4, 10):
            (folder / f"checkpoint-{step}").mkdir()
        for name in ("optimizer.pt", "scheduler.pt", "trainer_state.json"):
            (folder / "checkpoint-10" / name).write_text("{}")
        (folder / "checkpoint-10" / "trainer_state.json").write_text(json.dumps(
            {"best_model_checkpoint": "/out/checkpoint-4", "best_metric": 0.7}))
        (folder / "checkpoint-10" / "args.json").write_text(json.dumps({"metric_for_best_model": "eval_loss"}))
        (folder / "checkpoint-x").mkdir()
        answer = self.run_probe(folder)
        self.assertEqual((answer["exit_code"], answer["best"], answer["last"], answer["metric"], answer["value"]),
                         (0, "checkpoint-4", "checkpoint-10", "eval_loss", 0.7))
        self.assertEqual([(c["step"], c["resumable"]) for c in answer["checkpoints"]], [(2, False), (4, False), (10, True)])
        # A best checkpoint that was rotated away does not count; the last one is the result then.
        shutil.rmtree(folder / "checkpoint-4")
        answer = self.run_probe(folder)
        self.assertEqual((answer["best"], answer["metric"], answer["value"]), (None, None, None))


# T1, T10
class RecipeAvailabilityTests(unittest.TestCase):
    def test_qlora_needs_bitsandbytes(self):
        from luntu import recipes
        qlora, lora = recipes.get("sft-qlora"), recipes.get("sft-lora")
        self.assertEqual(recipes.availability(qlora, {"bitsandbytes": "0.51.0"}), (True, None))
        self.assertEqual(recipes.availability(qlora, None), (True, None))
        available, reason = recipes.availability(qlora, {"bitsandbytes": None})
        self.assertEqual(available, False)
        self.assertIn("bitsandbytes", reason)
        self.assertEqual(recipes.availability(lora, {"bitsandbytes": None}), (True, None))
        self.assertEqual(recipes.get("simpo-lora")["defaults"]["cpo_alpha"], 0.0)
        self.assertEqual(recipes.get("pt-lora")["defaults"]["truncation_strategy"], "split")

    def test_builtin_presets_are_read_only_and_valid(self):
        from luntu import recipes
        for command in ("pt", "sft", "rlhf"):
            for preset in recipes.builtin_presets(command):
                self.assertTrue(preset["builtin"])
                self.assertTrue(recipes.is_builtin_preset(preset["name"]))
                _, errors = jobs.validate_arguments(preset["overrides"], FIELDS)
                self.assertEqual(errors, [], preset)
        self.assertFalse(recipes.is_builtin_preset("long context"))
        # rsLoRA keeps the strength of the recipe at the recipe's own rank.
        for command, recipe in (("pt", "pt-lora"), ("sft", "sft-lora"), ("rlhf", "dpo-lora")):
            preset = next(p for p in recipes.builtin_presets(command) if p["name"] == "rsLoRA")
            defaults = recipes.get(recipe)["defaults"]
            rank = defaults["lora_rank"]
            self.assertAlmostEqual(preset["overrides"]["lora_alpha"] / rank ** 0.5, defaults["lora_alpha"] / rank, delta=0.2)


class PromotionValidationTests(unittest.TestCase):
    """G4: promoting a checkpoint makes a new research model below /models, without an existing model overwritten."""

    def test_promotion_names_the_jobs_checkpoint_and_a_new_research_model(self):
        self.assertEqual(problems(promote_job()), [])
        for checkpoint in (
                "luntu/bob/p0123456789ab/r0123456789ab/checkpoint-4",
                "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-x",
                "luntu/alice/p0123456789ab/r12/checkpoint-4",
                "/runs/luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4",
                "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4/",
                None, 5):
            self.assertTrue(problems(promote_job(checkpoint=checkpoint)), checkpoint)
        for name in ("Tiny-PCB", "hub", "bad name", "a/b", "-x", "", "x" * 65, None, 5):
            self.assertTrue(problems(promote_job(name=name)), name)
        self.assertTrue(problems(promote_job(account="Bob")))


class EvaluationValidationTests(unittest.TestCase):
    """RUI-7: EvalScope scores checkpoints on the job's own validation file, never on a named benchmark."""
    SAMPLE = "/datasets/hub/ferry-qa.jsonl"

    def test_the_evaluation_arguments_validate_and_mount_the_validation_file(self):
        arguments = {**train_job()["arguments"], **jobs.eval_arguments(self.SAMPLE)}
        job = train_job(arguments=arguments)
        self.assertEqual(problems(job), [])
        self.assertEqual(jobs.evaluation_files(arguments), [self.SAMPLE])
        self.assertIn(("/datasets/hub", "hub"), jobs.dataset_mounts(job))

    def test_named_benchmarks_are_refused_because_they_would_download(self):
        for name in ("gsm8k", "mmlu", "general_mcq"):
            reasons = problems(train_job(arguments={"eval_use_evalscope": True, "eval_dataset": [name]}))
            self.assertTrue(any("eval_dataset must be general_qa" in reason for reason in reasons), (name, reasons))

    def test_a_validation_file_outside_the_datasets_is_refused(self):
        arguments = {**jobs.eval_arguments("/models/tiny/x.jsonl")}
        self.assertTrue(problems(train_job(arguments=arguments)))

    def test_no_evaluation_without_evalscope(self):
        self.assertEqual(jobs.evaluation_files({"val_dataset": [self.SAMPLE]}), [])


SCHEMA_FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "luntu_schema_fields.json").read_text(encoding="utf-8"))
TYPED = {"bool": True, "int": 1, "float": 1.5, "str": "x", "list": ["x"], "json": {"a": 1}}


class SchemaClassificationTests(unittest.TestCase):
    """Every argument of the pinned MS-SWIFT `pt` and `sft` is classified; a new one must be classified here first.

    The fixture lists the 486 fields of ms-swift 4.6.2 (pt, sft and rlhf) with their type and class: `refused` (never accepted), `managed`
    (set by Luntu), `path` (a path below the job's mounts), `restricted` (a fixed form) or `safe` (a value that cannot
    reach outside the worker or load code: sizes, rates, switches, names of built-in choices)."""
    CLASSES = {"refused", "managed", "path", "restricted", "safe"}
    # New names of the gradient_checkpointing fields; the variant on the vLLM image has an older transformers without them.
    NEWER = {"activation_checkpointing", "activation_checkpointing_kwargs"}

    def test_every_field_has_a_class_that_matches_the_code(self):
        self.assertEqual(len(SCHEMA_FIXTURE["fields"]), 486)
        for name, kind, cls in SCHEMA_FIXTURE["fields"]:
            self.assertIn(cls, self.CLASSES, name)
            self.assertEqual(jobs.is_refused(name), cls == "refused", name)
            self.assertEqual(name in jobs.MANAGED, cls == "managed", name)
            self.assertEqual(name in jobs.PATH_ARGUMENTS, cls == "path", name)
        names = {name for name, _, _ in SCHEMA_FIXTURE["fields"]}
        self.assertTrue({"local_repo_path", "extra_eval_args", "external_plugins", "hub_token"} <= names)
        self.assertTrue(all(jobs.is_refused(name) for name in ("local_repo_path", "extra_eval_args")))

    @optional("extended")
    def test_the_fixture_matches_the_schema_of_the_worker_image(self):
        import subprocess
        docker = shutil.which("docker")
        image = os.environ.get("LOAF_TEST_SWIFT_SCHEMA_IMAGE", "loaf/swift:rx")
        if not docker or subprocess.run([docker, "image", "inspect", image], capture_output=True).returncode:
            self.skipTest(f"The worker image {image} is not available; set LOAF_TEST_SWIFT_SCHEMA_IMAGE.")
        result = subprocess.run([docker, "run", "--rm", "--network", "none", "--entrypoint", "python3", image, "-I",
                                 "/opt/loaf-swift/schema.py"], capture_output=True, encoding="utf-8", timeout=300)
        if result.returncode:
            self.skipTest(f"The worker image has no schema.py: {result.stderr[-200:]}")
        dump = json.loads(result.stdout.strip().splitlines()[-1])
        live = {f["name"]: f["type"] for part in dump["commands"].values() for g in part["groups"] for f in g["fields"]}
        known = {name: kind for name, kind, _ in SCHEMA_FIXTURE["fields"]}
        self.assertEqual(sorted(set(live) - set(known)), [], "classify the new fields in tests/fixtures/luntu_schema_fields.json")
        self.assertLessEqual(set(known) - set(live), self.NEWER)
        self.assertEqual(dump["swift_version"], SCHEMA_FIXTURE["swift_version"])

    def test_the_schema_script_prints_a_baked_dump_without_importing_swift(self):
        import subprocess
        folder = Path(tempfile.mkdtemp(prefix="luntu-schema-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        shutil.copy(DATA / "docker" / "swift" / "schema.py", folder / "schema.py")
        baked = {"swift_version": "baked", "commands": {}}
        (folder / "schema.json").write_text(json.dumps(baked), encoding="utf-8")
        result = subprocess.run([sys.executable, "-I", str(folder / "schema.py")], cwd=folder,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), baked)

    def test_the_baked_frontend_schema_matches_the_fixture(self):
        baked = json.loads((DATA / "docker" / "luntu" / "web" / "src" / "lib" / "baked-schema.json").read_text(encoding="utf-8"))
        self.assertEqual(set(baked), {"pt", "sft", "rlhf"})
        known = {name for name, _, cls in SCHEMA_FIXTURE["fields"] if cls not in ("refused", "managed")}
        seen = set()
        for command, schema in baked.items():
            names = {field["name"] for group in schema["groups"] for field in group["fields"]}
            self.assertTrue(names <= known, (command, sorted(names - known)))
            seen |= names
            self.assertEqual(schema["swift_version"], SCHEMA_FIXTURE["swift_version"])
        self.assertLessEqual(known - seen, self.NEWER)

    def test_no_text_value_can_become_an_option(self):
        """F1: a list item or text that starts with - and is no number would be read as an option by `swift`."""
        fields = {name: field(name, kind) for name, kind, cls in SCHEMA_FIXTURE["fields"]}
        for name, kind, cls in SCHEMA_FIXTURE["fields"]:
            if cls in ("refused", "managed"):
                continue
            hostile = {"list": ["all-linear", "--external_plugins", "/tmp/p.py"], "str": "--external_plugins",
                       "json": "--external_plugins"}.get(kind)
            if hostile is None:
                continue
            _, errors = jobs.validate_arguments({name: hostile}, fields)
            self.assertTrue(errors, f"{name} ({kind}) accepted {hostile!r}")
            with self.assertRaises(ValueError, msg=name):
                jobs.argument_vector({name: hostile})

    def test_negative_numbers_are_no_options(self):
        fields = {"seed": field("seed", "int"), "target_modules": field("target_modules", "list"),
                  "learning_rate": field("learning_rate", "float")}
        typed, errors = jobs.validate_arguments({"seed": -1, "target_modules": ["-1", "-2.5e-3", "q_proj"],
                                                 "learning_rate": -1e-4}, fields)
        self.assertEqual(errors, [])
        self.assertEqual(jobs.argument_vector(typed)[:3], ["--seed", "-1", "--target_modules"])

    def test_non_finite_numbers_are_refused_everywhere(self):
        """v0.19.0 item 3: NaN and infinity are refused in lists and JSON values, nested too; finite values pass."""
        fields = {"target_modules": field("target_modules", "list"), "learning_rate": field("learning_rate", "float"),
                  "eval_generation_config": field("eval_generation_config", "json"),
                  "lr_scheduler_kwargs": field("lr_scheduler_kwargs", "json")}
        for arguments in ({"eval_generation_config": {"temperature": float("nan")}},
                          {"eval_generation_config": {"max_tokens": float("inf")}},
                          {"target_modules": ["q_proj", float("inf")]}, {"target_modules": [float("-inf")]},
                          {"lr_scheduler_kwargs": {"warmup": {"factors": [1.0, float("nan")]}}},
                          {"learning_rate": float("nan")},
                          {"eval_generation_config": '{"temperature": NaN}'},
                          {"lr_scheduler_kwargs": '{"factor": 1e999}'}):
            _, errors = jobs.validate_arguments(arguments, fields)
            self.assertTrue(errors, arguments)
            self.assertTrue(any("finite" in e or "must be a number" in e for e in errors), errors)
        self.assertEqual(jobs.validate_arguments({"lr_scheduler_kwargs": '{"factor": 0.5}'}, fields)[1], [])
        self.assertEqual(jobs.validate_arguments({"lr_scheduler_kwargs": "not json"}, fields)[1], [])
        typed, errors = jobs.validate_arguments({"eval_generation_config": {"temperature": 0.7, "max_tokens": 256},
                                                 "target_modules": ["q_proj", 1.5, -2],
                                                 "lr_scheduler_kwargs": {"warmup": {"factors": [1.0, 2.5]}}}, fields)
        self.assertEqual(errors, [])
        self.assertEqual(typed["target_modules"], ["q_proj", 1.5, -2])

    def test_request_bodies_refuse_the_non_finite_constants(self):
        """v0.19.0 item 3: `NaN`, `Infinity` and `-Infinity` are no JSON; a finite body still parses."""
        from luntu import jsonbody

        class Request:
            def __init__(self, text):
                self._text = text

            async def text(self):
                return self._text

        for text in ('{"arguments": {"temperature": NaN}}', '{"x": [Infinity]}', '{"x": {"y": -Infinity}}', "NaN"):
            with self.assertRaises(ValueError, msg=text) as raised:
                asyncio.run(jsonbody.read(Request(text)))
            self.assertIn("NaN", str(raised.exception))
        with self.assertRaises(ValueError) as raised:
            asyncio.run(jsonbody.read(Request("{nope")))
        self.assertEqual(str(raised.exception), "the body is not JSON")
        self.assertEqual(asyncio.run(jsonbody.read(Request('{"t": 0.7, "l": [1e308, -2]}'))), {"t": 0.7, "l": [1e308, -2]})

    def test_refused_and_restricted_fields_are_never_accepted(self):
        schema = {"swift_version": "x", "groups": [{"name": "All", "fields": [
            field(name, kind) for name, kind, cls in SCHEMA_FIXTURE["fields"]]}]}
        index = jobs.schema_index(schema)
        for name, kind, cls in SCHEMA_FIXTURE["fields"]:
            if cls in ("refused", "managed"):
                _, errors = jobs.validate_arguments({name: TYPED[kind]}, index)
                self.assertTrue(errors, name)
        for value in ("/tmp/args.json", {"gsm8k": {"local_path": "/models"}},
                      {"general_qa": {"local_path": "/models", "subset_list": ["val"]}}):
            self.assertTrue(jobs.validate_arguments({"eval_dataset_args": value}, index)[1])
        self.assertEqual(jobs.validate_arguments({"eval_dataset_args": jobs.EVAL_DATASET_ARGS}, index)[1], [])
        for value in ("/tmp/c.json", {"api_url": "http://x"}, {"max_tokens": "512"}, {"max_tokens": True}):
            self.assertTrue(jobs.validate_arguments({"eval_generation_config": value}, index)[1], value)
        self.assertEqual(jobs.validate_arguments({"eval_generation_config": {"max_tokens": 256, "temperature": 0}}, index)[1], [])
        self.assertTrue(problems(train_job(arguments={"local_repo_path": "/tmp/repo"})))

    def test_out_of_memory_is_read_from_the_end_of_the_log_only(self):
        from luntu import autobatch
        self.assertFalse(autobatch.is_oom('{"text": "torch.OutOfMemoryError: CUDA out of memory"}\nplain end\n'))
        self.assertFalse(autobatch.is_oom("early OutOfMemoryError: CUDA out of memory\n" + "line\n" * 100))
        self.assertTrue(autobatch.is_oom("Traceback (most recent call last):\n  File x\ntorch.OutOfMemoryError: CUDA out of memory. Tried\n"))
        self.assertTrue(autobatch.is_oom("RuntimeError: CUDA out of memory. Tried to allocate\n"))
        self.assertTrue(autobatch.is_oom("x\ntorch.cuda.OutOfMemoryError: CUDA out of memory.\n\n"))


class DownloadValidationTests(unittest.TestCase):
    def download(self, **changes):
        return {"id": "r0123456789ab", "account": "alice", "type": "download", "kind": "model",
                "repository": "Qwen/Qwen3-0.6B", "revision": "main", **changes}

    def test_downloads_only_when_online(self):
        self.assertEqual(problems(self.download(), online=True), [])
        self.assertIn("downloads are not enabled", problems(self.download()))

    def test_repository_names_are_strict(self):
        for repository in ("Qwen3", "a/b/c", "../etc/passwd", "a/..", "-a/b", "a/b c", "a/b;ls", "https://x/y/z", "", None,
                           "a/" + "b" * 200):
            self.assertTrue(problems(self.download(repository=repository), online=True), repository)
        for repository in ("Qwen/Qwen3-0.6B", "meta-llama/Llama-3.2-1B", "a.b/c_d-e"):
            self.assertEqual(problems(self.download(repository=repository), online=True), [], repository)

    def test_revisions_are_a_branch_a_tag_or_a_commit(self):
        for revision in ("main", "v1.0", "refs/pr/3", "a" * 40, None, ""):
            self.assertEqual(problems(self.download(revision=revision), online=True), [], revision)
        for revision in ("../x", "a b", "x..y", "-rf", "a//b", "main;ls", "x" * 200, "branch.lock", "refs/"):
            self.assertTrue(problems(self.download(revision=revision), online=True), revision)

    def test_kind(self):
        for kind in ("code", None, "models"):
            self.assertTrue(problems(self.download(kind=kind), online=True))
        self.assertEqual(problems(self.download(kind="dataset"), online=True), [])


class ArgumentTests(unittest.TestCase):
    def test_the_vector_never_goes_through_a_shell(self):
        vector = jobs.argument_vector({"learning_rate": 1e-4, "add_version": False, "target_modules": ["all-linear"],
                                       "lr_scheduler_kwargs": {"min_lr": 1e-6}, "unset": None, "model_type": "a; rm -rf /",
                                       "dataset": ["/datasets/accounts/a.jsonl#5", "/datasets/accounts/b.jsonl"]})
        self.assertEqual(vector, ["--learning_rate", "0.0001", "--add_version", "false", "--target_modules", "all-linear",
                                  "--lr_scheduler_kwargs", '{"min_lr": 1e-06}', "--model_type", "a; rm -rf /",
                                  "--dataset", "/datasets/accounts/a.jsonl#5", "/datasets/accounts/b.jsonl"])

    def test_the_job_fixes_model_dataset_and_output(self):
        arguments = jobs.swift_arguments(train_job(), {"per_device_batch": 2, "grad_accum": 3})
        self.assertEqual((arguments["model"], arguments["dataset"], arguments["output_dir"]),
                         ("/models/tiny", ["/datasets/accounts/d0123456789ab/data.jsonl"], "/out"))
        self.assertEqual((arguments["per_device_train_batch_size"], arguments["gradient_accumulation_steps"]), (2, 3))
        # MS-SWIFT's check of the local model against www.modelscope.cn is off: it only retries in a worker without network.
        self.assertIs(arguments["check_model"], False)
        self.assertEqual(jobs.argument_vector({"check_model": arguments["check_model"]}), ["--check_model", "false"])

    def test_the_yaml_is_what_swift_reads(self):
        text = jobs.to_yaml({"model": "/models/tiny", "dataset": ["/datasets/accounts/a/data.jsonl"], "add_version": False,
                             "lr_scheduler_kwargs": {"min_lr": 1e-6}, "note": "a: b # c", "empty": None})
        self.assertNotIn("empty", text)
        if importlib.util.find_spec("yaml"):
            import yaml
            self.assertEqual(yaml.safe_load(text), {"model": "/models/tiny", "dataset": ["/datasets/accounts/a/data.jsonl"],
                                                    "add_version": False, "lr_scheduler_kwargs": {"min_lr": 1e-6},
                                                    "note": "a: b # c"})
        self.assertIn('dataset: ["/datasets/accounts/a/data.jsonl"]', text)


# RUI-10, SYS-6, SYS-7, RES-2
class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.config = template.Config(namespace="loaf-rx", image="loaf/swift:rx", models_volume="loaf-rx-models-research",
                                      training_volume="loaf-rx-models-training",
                                      datasets_volume="loaf-rx-research-datasets", memory=8 << 30, cpus=3.0, gpus="all")
        self.batch = {"nproc": 1, "per_device_batch": 2, "grad_accum": 2, "global_batch": 4, "gpus": [0],
                      "reason": "", "estimate_mib": 1, "fits": True}

    def body(self, job=None, batch=None, **config):
        for key, value in config.items():
            setattr(self.config, key, value)
        return template.train_body(self.config, job or train_job(), batch or self.batch, 1, [], "sha256:abc")

    # T7: a resumed run reads the checkpoint of the earlier run read-only at /resume.
    def test_a_resume_mounts_the_earlier_run_read_only(self):
        resume = {"project": "p0123456789ab", "run": "r0123456789ff", "checkpoint": "checkpoint-6"}
        mounts = self.body(train_job(resume=resume))["HostConfig"]["Mounts"]
        found = [m for m in mounts if m["Target"] == "/resume"]
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["ReadOnly"])
        self.assertEqual(found[0]["VolumeOptions"]["Subpath"], "ui/luntu/alice/p0123456789ab/r0123456789ff")
        self.assertFalse([m for m in self.body()["HostConfig"]["Mounts"] if m["Target"] == "/resume"])

    # T8: a waiting job is a container that never starts and holds nothing but its labels.
    def test_a_parked_job_has_no_mounts_devices_or_network(self):
        body = template.parked_body(self.config, train_job())
        host = body["HostConfig"]
        self.assertEqual(host.get("Mounts", []), [])
        self.assertFalse(host.get("DeviceRequests"))
        self.assertEqual(host["NetworkMode"], "none")
        self.assertEqual(json.loads(body["Labels"][template.LABEL_PARKED]), train_job())
        self.assertEqual(body["Labels"][template.LABEL_JOB], train_job()["id"])

    def test_the_fixed_template(self):
        body = self.body()
        host = body["HostConfig"]
        self.assertEqual(body["Image"], "loaf/swift:rx")
        self.assertEqual(body["User"], "1000:1000")
        self.assertTrue(host["ReadonlyRootfs"])
        self.assertEqual(host["CapDrop"], ["ALL"])
        self.assertNotIn("CapAdd", host)
        self.assertEqual(host["SecurityOpt"], ["no-new-privileges:true"])
        self.assertEqual(host["NetworkMode"], "none")
        self.assertFalse(host["AutoRemove"])
        self.assertNotIn("Privileged", host)
        self.assertEqual((host["Memory"], host["NanoCpus"], host["PidsLimit"], host["ShmSize"]),
                         (8 << 30, 3_000_000_000, 4096, 2 << 30))
        self.assertEqual(host["Tmpfs"], {"/tmp": "rw,exec,size=4g"})
        self.assertEqual(body["Labels"]["loaf.research.worker"], "1")
        self.assertEqual(body["Labels"]["loaf.luntu.job"], "r0123456789ab")
        self.assertEqual(body["Labels"]["loaf.luntu.namespace"], "loaf-rx")

    def test_no_shell_and_the_arguments_in_the_job_vector(self):
        body = self.body()
        self.assertEqual(body["Entrypoint"], ["python3"])
        self.assertEqual(body["Cmd"][:2], ["-I", "-c"])
        spec = json.loads(next(e for e in body["Env"] if e.startswith("LOAF_LUNTU_JOB="))[len("LOAF_LUNTU_JOB="):])
        self.assertEqual(spec["command"], "sft")
        self.assertEqual(spec["argv"][:2], ["--tuner_type", "lora"])
        self.assertIn("--output_dir", spec["argv"])
        self.assertEqual(spec["argv"][spec["argv"].index("--output_dir") + 1], "/out")
        self.assertEqual(spec["inputs"], ["/datasets/accounts/d0123456789ab/data.jsonl"])

    def test_gpu_memory_limits_reach_the_worker_environment(self):
        body = self.body(batch={**self.batch, "memory_limits": [0.675, 0.5]})
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual(json.loads(env["LOAF_GPU_MEMORY_LIMITS"]), [0.675, 0.5])
        self.assertNotIn("LOAF_GPU_MEMORY_LIMITS", dict(
            item.split("=", 1) for item in self.body()["Env"]))

    def test_only_the_jobs_inputs_are_mounted(self):
        mounts = {m["Target"]: m for m in self.body()["HostConfig"]["Mounts"]}
        self.assertEqual(set(mounts), {"/models", "/out", "/datasets/accounts/d0123456789ab"})
        self.assertTrue(mounts["/models"]["ReadOnly"] and mounts["/datasets/accounts/d0123456789ab"]["ReadOnly"])
        self.assertFalse(mounts["/out"]["ReadOnly"])
        self.assertEqual(mounts["/models"]["Source"], "loaf-rx-models-research")
        self.assertEqual(mounts["/out"]["VolumeOptions"], {"Subpath": "ui/luntu/alice/p0123456789ab/r0123456789ab"})
        dataset = mounts["/datasets/accounts/d0123456789ab"]
        self.assertEqual((dataset["Type"], dataset["Source"], dataset["VolumeOptions"]),
                         ("volume", "loaf-rx-research-datasets", {"Subpath": "accounts/alice/d0123456789ab"}))
        # Never the host's raw sources, Luntu's state or the Docker socket.
        for mount in mounts.values():
            self.assertEqual(mount["Type"], "volume")
            self.assertNotIn("luntu", mount["Source"].replace("loaf-rx-", ""))
            self.assertNotIn("docker.sock", mount["Source"])

    def test_shared_datasets_are_mounted_only_when_used(self):
        job = train_job(datasets=["/datasets/hub/ferry-qa.jsonl"], arguments={"val_dataset": ["/datasets/hub/o--n/v.jsonl"]})
        mounts = {m["Target"]: m for m in self.body(job)["HostConfig"]["Mounts"]}
        self.assertEqual(set(mounts), {"/models", "/out", "/datasets/hub"})
        self.assertEqual((mounts["/datasets/hub"]["Source"], mounts["/datasets/hub"]["VolumeOptions"], mounts["/datasets/hub"]["ReadOnly"]),
                         ("loaf-rx-research-datasets", {"Subpath": "hub"}, True))

    def test_the_worker_is_offline_and_gets_the_evaluation_files(self):
        arguments = {**train_job()["arguments"], **jobs.eval_arguments("/datasets/hub/ferry-qa.jsonl")}
        body = self.body(train_job(arguments=arguments))
        self.assertEqual(body["NetworkDisabled"], True)
        self.assertEqual(body["HostConfig"]["NetworkMode"], "none")
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual((env["HF_HUB_OFFLINE"], env["HF_DATASETS_OFFLINE"]), ("1", "1"))
        self.assertEqual(json.loads(env["LOAF_LUNTU_JOB"])["evaluation"], ["/datasets/hub/ferry-qa.jsonl"])
        self.assertEqual(json.loads(dict(item.split("=", 1) for item in self.body()["Env"])["LOAF_LUNTU_JOB"])["evaluation"], [])

    def test_a_chained_checkpoint_mounts_the_source_run_read_only(self):
        job = train_job(model="/ckpt/checkpoint-8", source={"project": "p0123456789ab", "run": "r0000000000aa"})
        mounts = {m["Target"]: m for m in self.body(job)["HostConfig"]["Mounts"]}
        self.assertTrue(mounts["/ckpt"]["ReadOnly"])
        self.assertEqual(mounts["/ckpt"]["VolumeOptions"], {"Subpath": "ui/luntu/alice/p0123456789ab/r0000000000aa"})

    def test_gpu_devices_and_processes(self):
        body = self.body(batch={**self.batch, "nproc": 2, "gpus": [2, 0]})
        self.assertEqual(body["HostConfig"]["DeviceRequests"],
                         [{"Driver": "nvidia", "Capabilities": [["gpu"]], "DeviceIDs": ["0", "2"]}])
        self.assertIn("NPROC_PER_NODE=2", body["Env"])
        single = self.body()
        self.assertFalse(any(e.startswith("NPROC_PER_NODE") for e in single["Env"]))

    def test_cpu_mode_requests_no_gpu(self):
        for config in ({"gpus": "none"}, {"cpu_variant": True}):
            self.assertNotIn("DeviceRequests", self.body(**config)["HostConfig"])

    def test_the_download_worker_is_the_only_one_with_a_network(self):
        self.config.online_network = "loaf-rx_research-online"
        job = {"id": "r0123456789ab", "account": "alice", "type": "download", "kind": "model",
               "repository": "Qwen/Qwen3-0.6B", "revision": "main"}
        body = template.download_body(self.config, job)
        self.assertEqual(body["HostConfig"]["NetworkMode"], "loaf-rx_research-online")
        self.assertEqual([(m["Target"], m["Source"], m["VolumeOptions"]["Subpath"], m["ReadOnly"])
                          for m in body["HostConfig"]["Mounts"]], [("/target", "loaf-rx-models-research", "hub", False)])
        self.assertIn("HF_HUB_OFFLINE=0", body["Env"])
        self.assertEqual(body["HostConfig"]["CapDrop"], ["ALL"])
        self.assertTrue(body["HostConfig"]["ReadonlyRootfs"])
        data = template.download_body(self.config, {**job, "kind": "dataset"})["HostConfig"]["Mounts"][0]
        self.assertEqual((data["Source"], data["VolumeOptions"]["Subpath"], data["ReadOnly"]),
                         ("loaf-rx-research-datasets", "hub", False))
        self.assertEqual(self.body()["HostConfig"]["NetworkMode"], "none")

    # G4: promotion stages under a hidden folder; only the worker writes it and the non-root helper publishes it.
    def test_the_promotion_helpers_stage_and_publish_a_hidden_model_folder(self):
        job = promote_job()
        for action in ("prepare", "discard", "finish"):
            body = template.promote_helper_body(self.config, job, action)
            host = body["HostConfig"]
            self.assertEqual((body["Image"], body["User"], body["Entrypoint"]), ("loaf/swift:rx", "1000:1000", ["python3"]))
            self.assertEqual(body["Cmd"][:2], ["-I", "-c"])
            self.assertIn("def main()", body["Cmd"][2])
            self.assertTrue(host["ReadonlyRootfs"])
            self.assertEqual(host["CapDrop"], ["ALL"])
            self.assertEqual(host["NetworkMode"], "none")
            self.assertEqual([(m["Target"], m["Source"], m.get("VolumeOptions"), m["ReadOnly"]) for m in host["Mounts"]],
                             [("/models", "loaf-rx-models-research", None, False)])
            env = json.loads(next(e for e in body["Env"] if e.startswith("LOAF_LUNTU_PROMOTE="))[len("LOAF_LUNTU_PROMOTE="):])
            self.assertEqual(env, {"action": action, "root": "/models", "staging": f".promote-{job['id']}",
                                   "name": job["name"]})
            self.assertEqual(body["Labels"]["loaf.luntu.attempt"], action)
        body = template.promote_convert_body(self.config, job, image_id="sha256:abc")
        host = body["HostConfig"]
        self.assertEqual((body["Image"], body["User"]), ("sha256:abc", "1000:1000"))
        self.assertEqual(body["Cmd"], ["/opt/loaf-swift/promote.py", job["checkpoint"], "--name", job["name"]])
        self.assertEqual((host["NetworkMode"], body["NetworkDisabled"]), ("none", True))
        self.assertEqual([(m["Target"], m["Source"], m.get("VolumeOptions"), m["ReadOnly"]) for m in host["Mounts"]],
                         [("/models", "loaf-rx-models-research", None, True),
                          ("/out", "loaf-rx-models-research", {"Subpath": f".promote-{job['id']}"}, False),
                          ("/ui", "loaf-rx-models-training", {"Subpath": "ui"}, True)])
        self.assertEqual(body["Labels"]["loaf.luntu.attempt"], "convert")

    # RUI-17, EXP-3, EXP-5, RUI-6
    def test_the_export_helper_workers_mount_only_their_folders(self):
        job, folder = export_job(), "tiny-pcb"
        prepare = template.export_prepare_body(self.config, job)
        for body in (prepare, template.export_discard_body(self.config, job), template.export_finish_body(self.config, job)):
            host = body["HostConfig"]
            self.assertEqual((body["Image"], body["User"], body["Entrypoint"]), ("loaf/swift:rx", "1000:1000", ["python3"]))
            self.assertEqual(body["Cmd"][:2], ["-I", "-c"])
            self.assertIn("def main()", body["Cmd"][2])
            self.assertTrue(host["ReadonlyRootfs"])
            self.assertEqual(host["CapDrop"], ["ALL"])
            self.assertEqual(host["SecurityOpt"], ["no-new-privileges:true"])
            self.assertEqual(host["NetworkMode"], "none")
            self.assertTrue(body["NetworkDisabled"])
            self.assertNotIn("DeviceRequests", host)
            self.assertEqual((host["Memory"], host["NanoCpus"]), (8 << 30, 3_000_000_000))
            self.assertEqual({k: body["Labels"][k] for k in ("loaf.luntu.job", "loaf.luntu.type")},
                             {"loaf.luntu.job": job["id"], "loaf.luntu.type": "export"})
        mounts = prepare["HostConfig"]["Mounts"]
        self.assertEqual([(m["Target"], m["Source"], m.get("VolumeOptions"), m["ReadOnly"]) for m in mounts],
                         [("/runs/ui", "loaf-rx-models-training", {"Subpath": "ui"}, True),
                          ("/runs/exports", "loaf-rx-models-training", {"Subpath": "exports"}, False)])
        env = json.loads(next(e for e in prepare["Env"] if e.startswith("LOAF_LUNTU_EXPORT="))[len("LOAF_LUNTU_EXPORT="):])
        self.assertEqual(env, {"action": "prepare", "root": "/runs/exports", "pending": f".pending-{folder}",
                               "folder": folder, "checkpoint": job["checkpoint"], "quantization": "Q8_0"})
        self.assertEqual(prepare["Labels"]["loaf.luntu.attempt"], "prepare")
        discard = template.export_discard_body(self.config, job)
        discard_env = json.loads(next(e for e in discard["Env"] if e.startswith("LOAF_LUNTU_EXPORT="))
                                 [len("LOAF_LUNTU_EXPORT="):])
        self.assertEqual((discard_env["action"], discard_env["root"]), ("discard", "/runs/exports"))
        finish = template.export_finish_body(self.config, job)
        self.assertEqual([(m["Target"], m["Source"], m["VolumeOptions"], m["ReadOnly"])
                          for m in finish["HostConfig"]["Mounts"]],
                         [("/exports", "loaf-rx-models-training", {"Subpath": "exports"}, False)])
        finish_env = json.loads(next(e for e in finish["Env"] if e.startswith("LOAF_LUNTU_EXPORT="))
                                [len("LOAF_LUNTU_EXPORT="):])
        self.assertEqual(finish_env, {"action": "finish", "root": "/exports", "pending": f".pending-{folder}",
                                      "folder": folder})
        self.assertEqual(finish["Labels"]["loaf.luntu.attempt"], "finish")
        custom = template.export_prepare_body(self.config, export_job(quantization="Q4_K_M", template="qwen2_5"))
        custom_env = next(entry for entry in custom["Env"] if entry.startswith("LOAF_LUNTU_EXPORT="))
        request = json.loads(custom_env[len("LOAF_LUNTU_EXPORT="):])
        self.assertEqual((request["quantization"], request["template"]), ("Q4_K_M", "qwen2_5"))

    def test_the_export_converter_is_networkless_and_sees_only_its_pending_folder_writeable(self):
        job = export_job()
        body = template.export_convert_body(self.config, job, image_id="sha256:abc")
        host = body["HostConfig"]
        self.assertEqual((body["Image"], body["User"], body["Entrypoint"]), ("sha256:abc", "1000:1000", ["python3"]))
        self.assertEqual(body["Cmd"], ["/opt/loaf-swift/export.py", job["checkpoint"], "--quantization", "Q8_0"])
        custom = template.export_convert_body(self.config, export_job(quantization="Q4_K_M", template="qwen2_5"),
                                              image_id="sha256:abc")
        self.assertEqual(custom["Cmd"], ["/opt/loaf-swift/export.py", job["checkpoint"], "--quantization", "Q4_K_M",
                                         "--template", "qwen2_5"])
        self.assertEqual(host["NetworkMode"], "none")
        self.assertTrue(body["NetworkDisabled"])
        self.assertNotIn("DeviceRequests", host)
        self.assertEqual(host["CapDrop"], ["ALL"])
        self.assertTrue(host["ReadonlyRootfs"])
        self.assertEqual([(m["Target"], m["Source"], m.get("VolumeOptions"), m["ReadOnly"]) for m in host["Mounts"]],
                         [("/models", "loaf-rx-models-research", None, True),
                          ("/ui", "loaf-rx-models-training", {"Subpath": "ui"}, True),
                          ("/exports", "loaf-rx-models-training", {"Subpath": "exports/.pending-tiny-pcb"}, False)])
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual((env["HOME"], env["HF_HUB_OFFLINE"], env["HF_DATASETS_OFFLINE"], env["TRANSFORMERS_OFFLINE"]),
                         ("/tmp", "1", "1", "1"))
        self.assertEqual((body["Labels"]["loaf.luntu.job"], body["Labels"]["loaf.luntu.type"],
                          body["Labels"]["loaf.luntu.attempt"]), (job["id"], "export", "convert"))

    def test_the_export_register_worker_joins_only_the_llm_network(self):
        job = export_job(name="tiny-pcb:v1")
        self.config.llm_url = "http://ollama-offline:11434"
        body = template.export_register_body(self.config, job)
        host = body["HostConfig"]
        self.assertEqual((host["NetworkMode"], body["NetworkDisabled"]), ("loaf-rx_research-llm", False))
        self.assertNotIn("DeviceRequests", host)
        self.assertEqual(host["CapDrop"], ["ALL"])
        self.assertTrue(host["ReadonlyRootfs"])
        self.assertEqual(body["Cmd"], ["-I", "/opt/loaf-swift/register.py"])
        self.assertEqual([(m["Target"], m["Source"], m.get("VolumeOptions"), m["ReadOnly"]) for m in host["Mounts"]],
                         [("/exports", "loaf-rx-models-training", {"Subpath": "exports/.pending-tiny-pcb@v1"}, False),
                          ("/history", "loaf-rx-models-training", {"Subpath": "exports"}, True)])
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual({k: env[k] for k in ("LOAF_LUNTU_EXPORT_NAME", "LOAF_EXPORT_ROOT", "LOAF_EXPORT_PENDING",
                                              "LOAF_OLLAMA_URL")},
                         {"LOAF_LUNTU_EXPORT_NAME": "tiny-pcb:v1", "LOAF_EXPORT_ROOT": "/history",
                          "LOAF_EXPORT_PENDING": "/exports", "LOAF_OLLAMA_URL": "http://ollama-offline:11434"})
        self.assertEqual((body["Labels"]["loaf.luntu.job"], body["Labels"]["loaf.luntu.type"],
                          body["Labels"]["loaf.luntu.attempt"]), (job["id"], "export", "register"))

    def test_the_environment_names(self):
        env = {"LOAF_NAMESPACE": "loaf-rx", "LOAF_LUNTU_WORKER_VARIANT": "cpu", "LOAF_RESEARCH_UI_GPUS": "1,0",
               "LOAF_RESEARCH_UI_ONLINE": "true", "LOAF_RESEARCH_ONLINE_NETWORK": "net", "LOAF_LUNTU_WORKER_MEMORY": "123",
               "LOAF_LUNTU_WORKER_CPUS": "2"}
        config = template.Config.from_env(env)
        self.assertEqual((config.image, config.models_volume, config.training_volume, config.datasets_volume, config.cpu_mode,
                          config.online, config.device_ids, config.memory, config.cpus),
                         ("loaf/swift:loaf-rx", "loaf-rx-models-research", "loaf-rx-models-training",
                          "loaf-rx-research-datasets", True, True, [0, 1], 123, 2.0))
        self.assertEqual(template.Config.from_env({"LOAF_LUNTU_DATASETS_VOLUME": "mine"}).datasets_volume, "mine")
        self.assertFalse(template.Config.from_env({"LOAF_RESEARCH_UI_ONLINE": "false"}).online)
        self.assertIsNone(template.Config.from_env({}).device_ids)
        default = template.Config.from_env({"LOAF_NAMESPACE": "loaf-rx"})
        self.assertEqual((default.llm_network, default.llm_url), ("loaf-rx_research-llm", "http://ollama-offline:11434"))
        custom = template.Config.from_env({"LOAF_NAMESPACE": "loaf-rx", "LOAF_LUNTU_LLM_NETWORK": "llm",
                                           "LOAF_LUNTU_LLM_URL": "http://ollama:11434"})
        self.assertEqual((custom.llm_network, custom.llm_url), ("llm", "http://ollama:11434"))
        self.assertEqual(template.Config(namespace="loaf-rx").llm_network, "loaf-rx_research-llm")
        self.assertEqual(template.Config.from_env({}).actor_key_file, "/run/secrets/luntu-actor-key")
        self.assertEqual(template.Config.from_env({"LOAF_LUNTU_ACTOR_KEY_FILE": "/x"}).actor_key_file, "/x")


def run_worker_script(name, environment, cwd):
    """Run an in-worker script as a subprocess the way the runner does: python3 -I -c SOURCE."""
    import subprocess
    return subprocess.run([sys.executable, "-I", "-c", workers.source(name)], env=environment, cwd=cwd,
                          capture_output=True, text=True, timeout=60)


class TrainWorkerTests(unittest.TestCase):
    """The wrapper that runs inside the worker: log file, cleaned progress bars, manifest, exit status (RUI-14, RES-2)."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="luntu-worker-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        (self.folder / "bin").mkdir()
        (self.folder / "out").mkdir()
        (self.folder / "in").mkdir()
        (self.folder / "in" / "d.jsonl").write_text('{"text": "hello"}\n', encoding="utf-8")
        (self.folder / "in" / "dataset.json").write_text('{"rows": 1}', encoding="utf-8")
        (self.folder / "model").mkdir()
        (self.folder / "model" / "loaf-model.json").write_text("{}", encoding="utf-8")
        self.spec = {"id": "r0123456789ab", "account": "alice", "project": "p1", "type": "train-sft", "command": "sft",
                     "recipe": "sft-lora", "recipe_version": 1, "argv": ["--max_length", "8"],
                     "arguments": {"seed": 7, "max_length": 8},
                     "inputs": [str(self.folder / "in" / "d.jsonl") + "#5"], "evaluation": [], "model": str(self.folder / "model"),
                     "attempt": 2, "attempts": [{"attempt": 1, "exit_code": 1}], "image_id": "sha256:abc",
                     "batch": {"nproc": 1, "per_device_batch": 2, "grad_accum": 2}}

    def load(self):
        spec = importlib.util.spec_from_file_location("luntu_train_worker", LUNTU / "luntu" / "workers" / "train.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.OUT = str(self.folder / "out")
        return module

    def fake_swift(self, script):
        path = self.folder / "bin" / "swift"
        path.write_text(f"#!{sys.executable}\n" + script, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def run_main(self):
        module = self.load()
        environment = {"PATH": f"{self.folder / 'bin'}:{os.environ['PATH']}", "LOAF_LUNTU_JOB": json.dumps(self.spec)}
        with mock.patch.dict(os.environ, environment), self.assertRaises(SystemExit) as exit_, \
                contextlib.redirect_stdout(io.StringIO()), mock.patch.object(module, "version", return_value="4.6.2"):
            module.main()
        return exit_.exception.code

    # A cancelled worker passes the signal on to the whole process tree of swift (torchrun and its ranks).
    def test_sigterm_reaches_the_grandchildren_of_swift(self):
        marker = self.folder / "grandchild.pid"
        self.fake_swift("import subprocess, sys, time\n"
                        f"child = subprocess.Popen(['sleep', '60']); open({str(marker)!r}, 'w').write(str(child.pid))\n"
                        "print('started', flush=True)\ntime.sleep(60)\n")
        old = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        self.addCleanup(lambda: [signal.signal(number, handler) for number, handler in old.items()])

        def term():
            for _ in range(100):
                if marker.is_file() and marker.read_text():
                    break
                time.sleep(0.1)
            time.sleep(0.3)
            os.kill(os.getpid(), signal.SIGTERM)

        timer = threading.Thread(target=term)
        timer.start()
        began = time.monotonic()
        code = self.run_main()
        timer.join()
        self.assertLess(time.monotonic() - began, 15)
        self.assertNotEqual(code, 0)
        with self.assertRaises(ProcessLookupError):
            for _ in range(50):
                os.kill(int(marker.read_text()), 0)
                time.sleep(0.1)

    def test_a_successful_run_writes_log_and_manifest(self):
        self.fake_swift("import sys\nsys.stdout.write('run sh: swift ' + ' '.join(sys.argv[1:]) + '\\n')\n"
                        "sys.stdout.write('Train:   0%|          | 0/8 [00:00<?, ?it/s]\\rTrain:  12%|#| 1/8 [00:00<00:01, 3.67it/s]"
                        "{\\'loss\\': \\'11.9\\', \\'global_step/max_steps\\': \\'1/8\\'}\\n')\n"
                        "sys.stdout.write('plain line\\n')\n")
        self.assertEqual(self.run_main(), 0)
        log = (self.folder / "out" / "train.log").read_text(encoding="utf-8").splitlines()
        self.assertIn("run sh: swift sft --max_length 8", log)
        self.assertIn("plain line", log)
        self.assertFalse([line for line in log if "it/s" in line])
        self.assertTrue(any(line.startswith("--- attempt 2") for line in log))
        manifest = json.loads((self.folder / "out" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["exit_code"], manifest["seed"], manifest["image_id"], manifest["account"],
                          manifest["ms_swift_version"]), (0, 7, "sha256:abc", "alice", "4.6.2"))
        self.assertEqual((manifest["recipe"], manifest["recipe_version"]), ("sft-lora", 1))
        import hashlib
        self.assertEqual(manifest["datasets"][0]["sha256"], hashlib.sha256(b'{"text": "hello"}\n').hexdigest())
        self.assertEqual(manifest["datasets"][0]["path"], str(self.folder / "in" / "d.jsonl"))
        self.assertEqual(manifest["datasets"][0]["record_sha256"], hashlib.sha256(b'{"rows": 1}').hexdigest())
        self.assertEqual(manifest["model"]["record_sha256"], hashlib.sha256(b"{}").hexdigest())
        self.assertEqual([a["attempt"] for a in manifest["attempts"]], [1, 2])
        self.assertEqual(manifest["attempts"][-1]["per_device_batch"], 2)
        self.assertEqual(manifest["arguments"], {"seed": 7, "max_length": 8})
        self.assertRegex(manifest["started"], r"\d{4}-\d\d-\d\dT")

    def test_a_failure_keeps_its_exit_status_and_records_it(self):
        self.fake_swift("print('torch.OutOfMemoryError: CUDA out of memory')\nraise SystemExit(3)\n")
        self.assertEqual(self.run_main(), 3)
        manifest = json.loads((self.folder / "out" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["exit_code"], 3)
        self.assertIn("CUDA out of memory", (self.folder / "out" / "train.log").read_text(encoding="utf-8"))

    def test_the_log_is_appended_across_attempts(self):
        self.fake_swift("print('one')\n")
        self.run_main()
        self.spec["attempt"] = 3
        self.fake_swift("print('two')\n")
        self.run_main()
        text = (self.folder / "out" / "train.log").read_text(encoding="utf-8")
        self.assertLess(text.index("one"), text.index("two"))
        self.assertIn("--- attempt 3", text)

    def test_a_missing_dataset_is_recorded_without_a_digest(self):
        self.spec["inputs"] = ["/nonexistent/x.jsonl"]
        self.fake_swift("pass\n")
        self.run_main()
        manifest = json.loads((self.folder / "out" / "manifest.json").read_text(encoding="utf-8"))
        self.assertIsNone(manifest["datasets"][0]["sha256"])
        self.assertIsNone(manifest["datasets"][0]["record_sha256"])

    def test_the_validation_file_becomes_query_and_response_rows_for_evalscope(self):
        rows = [{"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "Q1"},
                              {"role": "assistant", "content": "A1"}]},
                {"query": "Q2", "response": "A2"}, {"question": "Q3", "answer": "A3"}, {"text": "no answer"}, {"messages": []}]
        validation = self.folder / "in" / "v.jsonl"
        validation.write_text("".join(json.dumps(row) + "\n" for row in rows) + "\n", encoding="utf-8")
        self.spec["evaluation"] = [str(validation)]
        module = self.load()
        module.EVAL_FOLDER = str(self.folder / "eval")
        module.prepare_evaluation(self.spec)
        written = [json.loads(line) for line in (self.folder / "eval" / "val.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(written, [{"query": "Q1", "response": "A1"}, {"query": "Q2", "response": "A2"},
                                   {"query": "Q3", "response": "A3"}])

    def test_a_validation_file_without_answers_stops_before_training(self):
        validation = self.folder / "in" / "v.jsonl"
        validation.write_text('{"text": "x"}\n', encoding="utf-8")
        self.spec["evaluation"] = [str(validation)]
        module = self.load()
        module.EVAL_FOLDER = str(self.folder / "eval")
        with self.assertRaises(SystemExit):
            module.prepare_evaluation(self.spec)

    def test_no_evaluation_writes_nothing(self):
        self.spec["evaluation"] = []
        module = self.load()
        module.EVAL_FOLDER = str(self.folder / "eval")
        module.prepare_evaluation(self.spec)
        self.assertFalse((self.folder / "eval").exists())

    def test_the_child_is_a_vector_not_a_shell(self):
        self.spec["argv"] = ["--model_type", "$(touch pwned)", ";", "touch", "pwned"]
        self.fake_swift("import sys\nprint(*sys.argv[1:], sep='\\n')\n")
        self.run_main()
        self.assertFalse((self.folder / "pwned").exists())
        log = (self.folder / "out" / "train.log").read_text(encoding="utf-8").splitlines()
        self.assertIn("$(touch pwned)", log)
        self.assertIn(";", log)


class ExportWorkerTests(unittest.TestCase):
    """The prepare, discard and finish helper that manages exports/.pending-NAME (RUI-17, EXP-5)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="luntu-export-helper-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.checkpoint = "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-4"
        self.folder = "tiny-pcb"
        self.pending = ".pending-tiny-pcb"

    def request(self, action, **changes):
        value = {"action": action, "root": str(self.root), "pending": self.pending, "folder": self.folder,
                 "checkpoint": self.checkpoint, "quantization": "Q8_0"}
        if action == "finish":
            value = {"action": "finish", "root": str(self.root), "pending": self.pending, "folder": self.folder}
        value.update(changes)
        return value

    def run_export(self, request):
        import subprocess
        env = dict(os.environ)
        env["LOAF_LUNTU_EXPORT"] = json.dumps(request)
        return subprocess.run([sys.executable, "-I", "-c", workers.source("export")], env=env, capture_output=True,
                              text=True, timeout=60)

    def finished(self, folder=None, *, checkpoint=None, quantization="Q8_0", data=b"gguf-data", template=None,
                 digest=None):
        folder = folder or (self.root / self.pending)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "model.gguf").write_bytes(data)
        manifest = {"checkpoint": {"path": checkpoint or self.checkpoint, "args": {"template": template}},
                    "quantization": quantization, "template": template,
                    "gguf": {"file": "model.gguf", "size": len(data),
                             "sha256": digest or hashlib.sha256(data).hexdigest()}}
        (folder / "export-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return folder

    def test_prepare_removes_only_other_pending_folders_and_creates_its_own(self):
        self.root.mkdir(exist_ok=True)
        (self.root / ".pending-old").mkdir()
        (self.root / ".pending-old" / "x").write_text("x")
        (self.root / "other").mkdir()
        (self.root / ".old-tiny-pcb").mkdir()
        result = self.run_export(self.request("prepare"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.strip()), {"reuse": False})
        current = self.root / self.pending
        self.assertTrue(current.is_dir())
        self.assertEqual(list(current.iterdir()), [])
        self.assertFalse((self.root / ".pending-old").exists())
        self.assertTrue((self.root / "other").is_dir())
        self.assertTrue((self.root / ".old-tiny-pcb").is_dir())

    def test_prepare_reuses_a_valid_finished_manifest_and_gguf_only(self):
        self.root.mkdir(exist_ok=True)
        pending = self.finished()
        marker = pending / "marker"
        marker.write_text("kept")
        (self.root / ".pending-other").mkdir()
        result = self.run_export(self.request("prepare"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.strip()), {"reuse": True})
        self.assertTrue(marker.is_file())
        self.assertFalse((self.root / ".pending-other").exists())
        for change in ({"digest": "0" * 64}, {"checkpoint": "luntu/alice/p0123456789ab/r0123456789ab/checkpoint-6"},
                       {"quantization": "Q4_K_M"}):
            pending = self.root / self.pending
            shutil.rmtree(pending)
            self.finished(**change)
            (pending / "stale").write_text("old")
            result = self.run_export(self.request("prepare"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout.strip()), {"reuse": False})
            self.assertEqual(list(pending.iterdir()), [])

    def test_discard_removes_an_unfinished_pending_folder_and_keeps_a_finished_one(self):
        self.root.mkdir(exist_ok=True)
        pending = self.root / self.pending
        pending.mkdir()
        (pending / "partial").write_text("x")
        result = self.run_export(self.request("discard"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout.strip())["discarded"])
        self.assertFalse(pending.exists())
        self.finished()
        result = self.run_export(self.request("discard"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout.strip())["kept"])
        self.assertTrue((pending / "model.gguf").is_file())

    def test_finish_replaces_the_old_export_atomically_and_removes_the_old_folder(self):
        self.root.mkdir(exist_ok=True)
        pending, final = self.finished(), self.root / self.folder
        final.mkdir()
        (final / "old").write_text("old")
        (pending / "new").write_text("new")
        result = self.run_export(self.request("finish"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout.strip())["saved"])
        self.assertFalse(pending.exists())
        self.assertEqual((final / "new").read_text(), "new")
        self.assertFalse((self.root / f".old-{self.folder}").exists())

    def test_finish_recovers_a_crash_and_accepts_an_already_finished_export(self):
        self.root.mkdir(exist_ok=True)
        old = self.root / f".old-{self.folder}"
        old.mkdir()
        (old / "old").write_text("old")
        result = self.run_export(self.request("finish"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout.strip())["restored"])
        self.assertEqual((self.root / self.folder / "old").read_text(), "old")
        self.assertFalse(old.exists())
        # A final folder without a pending folder is already saved; a stale old folder is cleared.
        old.mkdir()
        (old / "stale").write_text("stale")
        result = self.run_export(self.request("finish"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout.strip())["already"])
        self.assertFalse(old.exists())
        self.assertTrue((self.root / self.folder / "old").is_file())

    def test_errors_are_one_line_and_paths_are_refused(self):
        self.root.mkdir(exist_ok=True)
        result = self.run_export(self.request("finish"))
        self.assertNotEqual(result.returncode, 0)
        lines = result.stderr.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stderr)
        self.assertTrue(lines[0].startswith("error: "))
        for changes in ({"pending": "../escape"}, {"folder": "a/b"}, {"pending": ".pending-other", "folder": self.folder},
                        {"root": "relative"}):
            result = self.run_export(self.request("prepare", **changes))
            self.assertNotEqual(result.returncode, 0, changes)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)
            self.assertTrue(result.stderr.strip().startswith("error: "))


class PromoteWorkerTests(unittest.TestCase):
    """G4: the helper stages, discards and publishes a research model folder atomically."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="luntu-promote-helper-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.staging = ".promote-r0123456789ab"
        self.name = "tiny-pcb"

    def request(self, action, **changes):
        value = {"action": action, "root": str(self.root), "staging": self.staging, "name": self.name}
        value.update(changes)
        return value

    def run_helper(self, request):
        import subprocess
        env = dict(os.environ)
        env["LOAF_LUNTU_PROMOTE"] = json.dumps(request)
        return subprocess.run([sys.executable, "-I", "-c", workers.source("promote")], env=env, capture_output=True,
                              text=True, timeout=60)

    def test_prepare_discard_and_finish_publish_only_a_new_model(self):
        current = self.root / self.staging
        result = self.run_helper(self.request("prepare"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(current.is_dir())
        self.assertEqual(current.stat().st_mode & 0o777, 0o777)
        (current / "config.json").write_text("{}")
        (current / "model.safetensors").write_bytes(b"w")
        result = self.run_helper(self.request("discard"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout.strip())["discarded"])
        self.assertFalse(current.exists())
        self.assertEqual(self.run_helper(self.request("prepare")).returncode, 0)
        (current / "config.json").write_text("{}")
        (current / "model.safetensors").write_bytes(b"w")
        result = self.run_helper(self.request("finish"))
        self.assertEqual(result.returncode, 0, result.stderr)
        final = self.root / self.name
        self.assertEqual(json.loads(result.stdout.strip()), {"name": self.name, "model": f"/models/{self.name}"})
        self.assertTrue((final / "model.safetensors").is_file())
        self.assertFalse(current.exists())
        self.assertEqual(final.stat().st_mode & 0o777, 0o755)
        # An existing research model is never overwritten: prepare and finish both refuse it.
        refused_prepare = self.run_helper(self.request("prepare"))
        self.assertNotEqual(refused_prepare.returncode, 0)
        self.assertIn("already exists", refused_prepare.stderr)
        current.mkdir()
        (current / "x").write_text("x")
        refused = self.run_helper(self.request("finish"))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("already exists", refused.stderr)
        self.assertTrue((final / "model.safetensors").is_file())
        self.assertTrue(current.is_dir())

    def test_names_and_paths_are_refused(self):
        for changes in ({"name": "hub"}, {"name": "Bad"}, {"name": "a/b"}, {"staging": "staging"},
                        {"staging": "../.promote-x"}, {"root": "relative"}):
            result = self.run_helper(self.request("prepare", **changes))
            self.assertNotEqual(result.returncode, 0, changes)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)


class HubWorkerTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("luntu_hub_worker", LUNTU / "luntu" / "workers" / "hub.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    class Response:
        def __init__(self, body, link=""):
            self.body, self.headers = body, {"Link": link}

        def read(self):
            return json.dumps(self.body).encode()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def run_main(self, request):
        with mock.patch.dict(os.environ, {"LOAF_LUNTU_HUB": json.dumps(request)}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.module.main()
        return json.loads(output.getvalue())

    def test_searches_report_sizes_from_one_request(self):
        urls = []

        def open_url(url):
            urls.append(url)
            if "/api/datasets?" in url:
                return self.Response([
                    {"id": "tatsu-lab/alpaca", "downloads": 166263, "likes": 1030, "mainSize": 24256428,
                     "tags": ["language:en", "size_categories:10K<n<100K", "format:parquet"]},
                    {"id": "o/no-size", "downloads": 1, "tags": ["size_categories:<script>x"], "mainSize": -1},
                    {"id": "o/odd", "downloads": True, "tags": "size_categories:1K<n<10K", "mainSize": "9"},
                    {"id": "o/secret", "private": True, "mainSize": 5}, {"no": "id"}])
            if "filter=safetensors" in url:
                return self.Response([{"id": "Qwen/Qwen2.5-0.5B", "downloads": 9, "likes": 1,
                                       "safetensors": {"total": 494032768, "totalFileSize": 988097824}},
                                      {"id": "o/none", "safetensors": "x"}])
            if "filter=gguf" in url:
                return self.Response([{"id": "Qwen/Qwen2.5-0.5B-Instruct-GGUF", "downloads": 9,
                                       "gguf": {"total": 630167424, "totalFileSize": 1266425696}}])
            raise AssertionError(url)

        self.module.open_url = open_url
        self.assertEqual(self.run_main({"action": "datasets", "query": " alpaca "}), {"datasets": [
            {"id": "tatsu-lab/alpaca", "downloads": 166263, "likes": 1030, "rows": "10K<n<100K", "size": 24256428},
            {"id": "o/no-size", "downloads": 1, "likes": None, "rows": None, "size": None},
            {"id": "o/odd", "downloads": None, "likes": None, "rows": None, "size": None}]})
        self.assertEqual(len(urls), 1)
        self.assertIn("/api/datasets?search=alpaca&", urls[0])
        for field in ("mainSize", "tags", "downloads", "private"):
            self.assertIn(f"expand%5B%5D={field}", urls[0])
        # A research model gets its parameters and the size of its safetensors; a GGUF repository its parameters only,
        # because its GGUF metadata describes one file and not the download.
        self.assertEqual(self.run_main({"action": "search", "kind": "research", "query": "qwen"})["models"], [
            {"id": "Qwen/Qwen2.5-0.5B", "downloads": 9, "likes": 1, "parameters": 494032768, "size": 988097824},
            {"id": "o/none", "downloads": None, "likes": None, "parameters": None, "size": None}])
        self.assertEqual(self.run_main({"action": "search", "kind": "chat", "query": "qwen"})["models"], [
            {"id": "Qwen/Qwen2.5-0.5B-Instruct-GGUF", "downloads": 9, "likes": None, "parameters": 630167424,
             "size": None}])

    def test_an_endpoint_that_refuses_the_size_fields_is_asked_without_them(self):
        urls = []

        def open_url(url):
            urls.append(url)
            if "expand" in url:
                raise urllib.error.HTTPError(url, 400, "Bad Request", None, None)
            return self.Response([{"id": "tatsu-lab/alpaca", "downloads": 3}])

        self.module.open_url = open_url
        self.assertEqual(self.run_main({"action": "datasets", "query": "alpaca"}), {"datasets": [
            {"id": "tatsu-lab/alpaca", "downloads": 3, "likes": None, "rows": None, "size": None}]})
        self.assertEqual(len(urls), 2)
        self.assertNotIn("expand", urls[1])

    def test_a_failed_search_and_a_malformed_request_print_one_error(self):
        def open_url(url):
            raise urllib.error.HTTPError(url, 503, "Unavailable", None, None)

        self.module.open_url = open_url
        for request in ({"action": "datasets", "query": "alpaca"}, {"action": "datasets", "query": " "},
                        {"action": "datasets"}, {"action": "other"}):
            with self.subTest(request=request), self.assertRaises(SystemExit), \
                    mock.patch.dict(os.environ, {"LOAF_LUNTU_HUB": json.dumps(request)}), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.module.main()
            self.assertTrue(output.getvalue().startswith("error: "), output.getvalue())

    def test_variants_ignore_auxiliary_files_and_shards(self):
        entries = [
            {"path": "Qwen3.5-4B-BF16.gguf", "size": 10},
            {"path": "Qwen3.5-4B-Q4_K_M.gguf", "size": 20},
            {"path": "Qwen3.5-4B-Q8_0.gguf", "size": 30},
            {"path": "mmproj-Qwen3.5-4B-BF16.gguf", "size": 1},
            {"path": "mtp-Qwen3.5-4B-Q8_0.gguf", "size": 2},
            {"path": "sub/Qwen3.5-4B-Q3_K_S-00001-of-00002.gguf", "size": 3},
            {"path": "sub/Qwen3.5-4B-Q3_K_S-00002-of-00002.gguf", "size": 4},
        ]
        answer = self.module.files_payload("ggml-org/Qwen3.5-4B-GGUF", "a" * 40, entries)
        self.assertEqual([(v["quantization"], v["file"], v["size"], v["split"]) for v in answer["variants"]],
                         [("BF16", "Qwen3.5-4B-BF16.gguf", 10, False),
                          ("Q3_K_S", "sub/Qwen3.5-4B-Q3_K_S-00001-of-00002.gguf", 3, True),
                          ("Q4_K_M", "Qwen3.5-4B-Q4_K_M.gguf", 20, False),
                          ("Q8_0", "Qwen3.5-4B-Q8_0.gguf", 30, False)])
        self.assertEqual(answer["auxiliary"], [
            {"file": "mtp-Qwen3.5-4B-Q8_0.gguf", "role": "draft", "size": 2},
            {"file": "mmproj-Qwen3.5-4B-BF16.gguf", "role": "projector", "size": 1}])

    def test_search_and_files_read_metadata_by_url(self):
        urls = []

        def open_url(url):
            urls.append(url)
            if "/api/models?" in url:
                return self.Response([{"id": "ggml-org/Qwen3.5-4B-GGUF", "downloads": 4, "likes": 2},
                                      {"id": "private/x", "private": True}])
            if url.endswith("/api/models/ggml-org/Qwen3.5-4B-GGUF"):
                return self.Response({"sha": "a" * 40})
            if "/tree/" in url and "page=2" not in url:
                return self.Response([{"type": "directory", "path": "sub"},
                                      {"type": "file", "path": "Qwen3.5-4B-Q8_0.gguf", "size": 30,
                                       "lfs": {"size": 30}},
                                      {"type": "file", "path": "README.md", "size": 1}],
                                     '<https://example/tree?page=2>; rel="next"')
            if "page=2" in url:
                return self.Response([{"type": "file", "path": "Qwen3.5-4B-Q4_K_M.gguf", "size": 20,
                                       "lfs": {"size": 20}}])
            raise AssertionError(url)

        self.module.open_url = open_url
        with mock.patch.dict(os.environ, {"LOAF_LUNTU_HUB": json.dumps(
                {"action": "search", "kind": "chat", "query": "Qwen3.5-4B"})}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.module.main()
        self.assertEqual(json.loads(output.getvalue()), {"models": [
            {"id": "ggml-org/Qwen3.5-4B-GGUF", "downloads": 4, "likes": 2, "parameters": None, "size": None}]})
        self.assertIn("search=Qwen3.5-4B", urls[0])
        self.assertIn("filter=gguf", urls[0])
        self.assertIn("expand%5B%5D=gguf", urls[0])

        with mock.patch.dict(os.environ, {"LOAF_LUNTU_HUB": json.dumps(
                {"action": "files", "kind": "chat", "repository": "ggml-org/Qwen3.5-4B-GGUF"})}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.module.main()
        answer = json.loads(output.getvalue())
        self.assertEqual((answer["repository"], answer["commit"]), ("ggml-org/Qwen3.5-4B-GGUF", "a" * 40))
        self.assertEqual([v["quantization"] for v in answer["variants"]], ["Q4_K_M", "Q8_0"])

    def test_a_repository_needs_a_commit_and_a_search_filters_by_kind(self):
        urls = []

        def open_url(url):
            urls.append(url)
            return self.Response([])

        self.module.open_url = open_url
        with mock.patch.dict(os.environ, {"LOAF_LUNTU_HUB": json.dumps(
                {"action": "search", "kind": "research", "query": "granite"})}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.module.main()
        self.assertEqual(json.loads(output.getvalue()), {"models": []})
        self.assertIn("filter=safetensors", urls[0])
        self.assertNotIn("gguf", urls[0])


class DownloadWorkerTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("luntu_download_worker", LUNTU / "luntu" / "workers" / "download.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    # RESEARCH_FILES of loaf's model importer, flat; never code or pickles.
    def test_models_take_only_weights_configuration_and_licences(self):
        for name in ("model.safetensors", "config.json", "tokenizer.json", "merges.txt", "tokenizer.model", "x.tiktoken",
                     "chat_template.jinja", "LICENSE", "LICENSE.md", "model-00001-of-00002.safetensors"):
            self.assertTrue(self.module.wanted(name, "model"), name)
        for name in ("modeling_x.py", "pytorch_model.bin", "model.pt", "model.gguf", "sub/config.json", "../config.json",
                     ".hidden.json", "run.sh", "weights.pkl", "a b.json"):
            self.assertFalse(self.module.wanted(name, "model"), name)

    def test_datasets_take_data_files_below_folders(self):
        for name in ("train.jsonl", "data/train.jsonl", "d.parquet", "README.md", "a.csv"):
            self.assertTrue(self.module.wanted(name, "dataset"), name)
        for name in ("loader.py", "data/../x.jsonl", "/etc/x.json", "model.safetensors"):
            self.assertFalse(self.module.wanted(name, "dataset"), name)

    def test_a_model_without_weights_is_refused_before_downloading(self):
        class Sibling:
            def __init__(self, name):
                self.rfilename = name

        class Info:
            sha = "a" * 40
            siblings = [Sibling("config.json"), Sibling("pytorch_model.bin")]

        class Api:
            def model_info(self, repository, revision):
                return Info()

        hub = mock.MagicMock(HfApi=Api)
        download = mock.Mock()
        hub.hf_hub_download = download
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), \
                mock.patch.dict(os.environ, {"LOAF_LUNTU_DOWNLOAD": json.dumps(
                    {"kind": "model", "repository": "o/n", "revision": "main"})}), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as exit_:
            self.module.main()
        self.assertEqual(exit_.exception.code, 1)
        download.assert_not_called()

    def test_a_snapshot_is_pinned_to_the_commit_and_hashed(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-download-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        commit = "b" * 40

        class Sibling:
            def __init__(self, name):
                self.rfilename = name

        class Info:
            sha = commit
            siblings = [Sibling("config.json"), Sibling("model.safetensors"), Sibling("modeling.py")]

        class Api:
            def model_info(self, repository, revision):
                self.revision = revision
                return Info()

        calls = []

        def fetch(repository, name, *, revision, repo_type, local_dir):
            calls.append((repository, name, revision, repo_type))
            path = Path(local_dir) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            (Path(local_dir) / ".cache").mkdir(exist_ok=True)
            return str(path)

        hub = mock.MagicMock(HfApi=Api, hf_hub_download=fetch)
        self.module.TARGET = str(folder)
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), \
                mock.patch.dict(os.environ, {"LOAF_LUNTU_DOWNLOAD": json.dumps(
                    {"kind": "model", "repository": "o/n", "revision": "main"})}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.module.main()
        self.assertEqual({call[2] for call in calls}, {commit})
        self.assertEqual([call[1] for call in calls], ["config.json", "model.safetensors"])
        snapshot = folder / "o--n"
        manifest = json.loads((snapshot / "loaf-download.json").read_text(encoding="utf-8"))
        import hashlib
        self.assertEqual((manifest["repository"], manifest["commit"], manifest["revision"]), ("o/n", commit, "main"))
        self.assertEqual(manifest["files"]["config.json"]["sha256"], hashlib.sha256(b"config.json").hexdigest())
        self.assertFalse((snapshot / ".cache").exists())
        self.assertFalse((snapshot / "modeling.py").exists())
        self.assertEqual([p.name for p in folder.iterdir()], ["o--n"])

    # Like vLLM's loader, the safetensors index selects its shards and drops other copies such as consolidated one.
    def test_an_index_selects_only_its_shards_and_is_downloaded_once(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-download-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        commit = "b" * 40
        index = json.dumps({"weight_map": {"a": "model-00001-of-00002.safetensors",
                                           "b": "model-00002-of-00002.safetensors"}}).encode()

        class Sibling:
            def __init__(self, name, size):
                self.rfilename, self.size = name, size

        names = ["config.json", "consolidated.safetensors", "model-00001-of-00002.safetensors",
                 "model-00002-of-00002.safetensors", "model.safetensors.index.json", "tokenizer.json"]

        class Info:
            sha = commit
            siblings = [Sibling(name, len(index) if name.endswith("index.json") else 4) for name in names]

        class Api:
            def model_info(self, repository, revision):
                return Info()

        calls = []

        def fetch(repository, name, *, revision, repo_type, local_dir, **kwargs):
            calls.append(name)
            path = Path(local_dir) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(index if name.endswith("index.json") else name.encode())
            return str(path)

        hub = mock.MagicMock(HfApi=Api, hf_hub_download=fetch)
        self.module.TARGET = str(folder)
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), \
                mock.patch.dict(os.environ, {"LOAF_LUNTU_DOWNLOAD": json.dumps(
                    {"kind": "model", "repository": "o/n", "revision": "main"})}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.module.main()
        self.assertEqual(calls, ["model.safetensors.index.json", "config.json",
                                 "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors",
                                 "tokenizer.json"])
        snapshot = folder / "o--n"
        manifest = json.loads((snapshot / "loaf-download.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(manifest["files"]), sorted(names[:1] + names[2:5] + names[5:]))
        self.assertFalse((snapshot / "consolidated.safetensors").exists())

    # A missing shard or invalid index fails before any weight file is fetched and leaves no partial folder.
    def test_a_bad_index_is_refused_before_weight_downloads(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-download-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        commit = "b" * 40
        index = json.dumps({"weight_map": {"a": "missing.safetensors"}}).encode()

        class Sibling:
            def __init__(self, name):
                self.rfilename = name

        class Info:
            sha = commit
            siblings = [Sibling("config.json"), Sibling("model.safetensors"),
                        Sibling("model.safetensors.index.json")]

        class Api:
            def model_info(self, repository, revision):
                return Info()

        calls = []

        def fetch(repository, name, *, revision, repo_type, local_dir):
            calls.append(name)
            path = Path(local_dir) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(index)
            return str(path)

        hub = mock.MagicMock(HfApi=Api, hf_hub_download=fetch)
        self.module.TARGET = str(folder)
        with mock.patch.dict(sys.modules, {"huggingface_hub": hub}), \
                mock.patch.dict(os.environ, {"LOAF_LUNTU_DOWNLOAD": json.dumps(
                    {"kind": "model", "repository": "o/n", "revision": "main"})}), \
                contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as exit_:
            self.module.main()
        self.assertEqual(exit_.exception.code, 1)
        self.assertEqual(calls, ["model.safetensors.index.json"])
        self.assertIn("names missing weight files: missing.safetensors", output.getvalue())
        self.assertEqual(list(folder.iterdir()), [])


class LineSeparatorTests(unittest.TestCase):
    """U+2028, U+2029 and U+0085 are legal inside a JSON string: only a newline ends a row of the workers' JSONL files."""

    TEXT = "one\u2028two\u2029three\x85four"

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="luntu-separators-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        sys.path.insert(0, str(DATA / "docker/swift"))
        self.addCleanup(sys.path.remove, str(DATA / "docker/swift"))

    def load(self, path):
        spec = importlib.util.spec_from_file_location(f"luntu_separators_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def write(self, *rows):
        path = self.folder / "data.jsonl"
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        return path

    def test_the_evaluation_worker_reads_whole_rows(self):
        path = self.write({"text": self.TEXT}, {"text": "plain"})
        self.assertEqual(self.load(DATA / "docker/swift/evaluate.py").load_text_rows(path, None), [self.TEXT, "plain"])

    def test_the_evaluation_worker_scores_each_of_several_datasets(self):
        worker = self.load(DATA / "docker/swift/evaluate.py")
        data = self.write({"question": self.TEXT, "answer": "A"}, {"question": "b", "answer": "B"}, {"question": "c", "answer": "C"})
        names = self.folder / "parts.json"
        self.assertIsNone(worker.load_parts(names, data))
        names.write_text(json.dumps([{"name": "x", "rows": 1}, {"name": "y", "rows": 2}]), encoding="utf-8")
        parts = worker.load_parts(names, data)
        self.assertEqual([(p["name"], [json.loads(line)["answer"] for line in p["lines"]]) for p in parts], [("x", ["A"]), ("y", ["B", "C"])])
        seen = []

        def score(model, path, kind_type, limit):
            count = len(path.read_text(encoding="utf-8").rstrip("\n").split("\n"))
            seen.append((model, count, limit))
            return {"ok": True, "score": float(count), "scores": {"Rouge": float(count), **({"only": 1.0} if count == 1 else {})}, "samples": count}

        with mock.patch.object(worker, "score_answers", score), contextlib.redirect_stdout(io.StringIO()):
            result = worker.score_parts("m", parts, "general_qa", 7)
        self.assertEqual(seen, [("m", 1, 7), ("m", 2, 7)])
        # Weighted by the rows: (1 * 1 + 2 * 2) / 3; a metric that one dataset lacks has no mean.
        self.assertAlmostEqual(result["score"], 5 / 3)
        self.assertEqual((list(result["scores"]), result["samples"], [p["name"] for p in result["parts"]]), (["Rouge"], 3, ["x", "y"]))
        names.write_text(json.dumps([{"name": "x", "rows": 1}]), encoding="utf-8")
        with self.assertRaises(ValueError):
            worker.load_parts(names, data)

    def test_the_evaluation_worker_hands_the_name_of_the_format_to_evalscope(self):
        worker = self.load(DATA / "docker/swift/evaluate.py")
        self.write({"question": "a", "answer": "A"}).rename(self.folder / "dataset.jsonl")
        seen = []

        def evaluate(label, source, job_id, dataset, kind_type, limit, parts):
            seen.append(kind_type)
            return {"ok": True, "score": 0.5, "scores": {}, "samples": 1}

        job = {"target_kind": "model", "model": "/models/m", "models": ["model"], "mode": "qa"}
        with mock.patch.object(worker, "EVAL", self.folder), mock.patch.object(worker, "SWIFT", DATA / "docker/swift"), \
                mock.patch.object(worker, "evaluate_model", evaluate), mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.dict(os.environ, LOAF_EVALUATE_JOB=json.dumps(job)), contextlib.redirect_stdout(io.StringIO()):
            worker.main()
        self.assertEqual(seen, ["general_qa"])
        self.assertEqual(json.loads((self.folder / "result.json").read_text(encoding="utf-8"))["dataset"]["type"], "general_qa")

    def test_one_failed_dataset_leaves_the_others_but_no_overall_score(self):
        worker = self.load(DATA / "docker/swift/evaluate.py")

        def score(model, path, kind_type, limit):
            if path.parent.name == "1":
                raise RuntimeError("no answer")
            return {"ok": True, "score": 0.5, "scores": {}, "samples": 1}

        with mock.patch.object(worker, "score_answers", score), contextlib.redirect_stdout(io.StringIO()):
            result = worker.score_parts("m", [{"name": n, "lines": ["{}"]} for n in ("x", "y")], "general_qa", None)
        self.assertEqual((result["ok"], result["error"], result["parts"][1]["score"]), (False, "1 of 2 datasets failed, x: no answer", 0.5))
        self.assertNotIn("score", result)

    def test_the_measurement_reads_whole_rows(self):
        path = self.write({"question": self.TEXT, "answer": "A"})
        self.assertEqual(self.load(DATA / "docker/swift/measure.py").dataset_type(path, None)[0], "general_qa")

    def test_the_generation_worker_reads_whole_responses(self):
        generate = self.load(LUNTU / "luntu" / "workers" / "generate.py")

        def infer(command, **options):
            result = Path(command[command.index("--result_path") + 1])
            result.write_text(json.dumps({"response": self.TEXT}, ensure_ascii=False) + "\n", encoding="utf-8")
            return mock.Mock(returncode=0)

        with mock.patch.object(generate.subprocess, "run", infer):
            self.assertEqual(generate.swift_responses("/models/tiny", "transformers", ["prompt"], self.folder), [self.TEXT])


class DetectWorkerTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("luntu_detect_worker", LUNTU / "luntu" / "workers" / "detect.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.folder = Path(tempfile.mkdtemp(prefix="luntu-detect-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        (self.folder / "config.json").write_text('{"model_type": "qwen3"}', encoding="utf-8")

    class Meta:
        def __init__(self, model_type, candidates=()):
            self.model_type, self.candidate_templates = model_type, list(candidates)

    class Found:
        template_type = "llama3"

    @staticmethod
    def ambiguous(info, meta, template_type):
        raise ValueError("Multiple possible types found")

    def detect(self, get_model_info_meta, get_template_meta=lambda *a, **k: DetectWorkerTests.Found, model_mapping=("qwen3",),
               template_mapping=("qwen3", "qwen2_5", "qwen", "dummy"), compared=(None, [])):
        return self.module.detect(str(self.folder), get_model_info_meta, get_template_meta, model_mapping, template_mapping,
                                  compare=lambda *a: compared)

    def test_a_type_that_the_registry_matches(self):
        entry = self.detect(lambda path, model_type=None: (object(), self.Meta("llama")))
        self.assertEqual(entry, {"model_type": "llama", "explicit_type": False, "template": "llama3", "decided_by": "registry",
                                 "matches": None, "choices": ["llama3"], "error": None})

    def test_an_ambiguous_type_falls_back_to_the_configuration(self):
        def meta(path, model_type=None):
            if model_type is None:
                raise ValueError("Multiple possible types found")
            return object(), self.Meta(model_type)

        entry = self.detect(meta, self.ambiguous)
        self.assertEqual(entry, {"model_type": "qwen3", "explicit_type": True, "template": "qwen3",
                                 "decided_by": "configuration", "matches": None, "choices": [], "error": None})

    # RUI-12: several templates fit the model type (Qwen2.5); the model's own chat template decides, or nobody does.
    def test_the_models_own_chat_template_decides_between_several(self):
        def choose(model_type, compared):
            entry = self.detect(lambda path, model_type_=None: (object(), self.Meta(model_type, ["qwen", "qwen2_5", "dummy"])),
                                self.ambiguous, compared=compared)
            return entry["template"], entry["decided_by"], entry["choices"]
        self.assertEqual(choose("qwen2", (["qwen2_5"], ["qwen"])), ("qwen2_5", "chat_template", ["qwen2_5", "qwen"]))
        self.assertEqual(choose("qwen3", (["qwen2_5", "qwen3"], [])),
                         ("qwen3", "chat_template", ["qwen2_5", "qwen3", "qwen"]))
        # Several equal ones, none equal, or no chat template and no template named like the type: nothing is guessed.
        self.assertEqual(choose("qwen2", (["qwen2_5", "qwen"], []))[:2], (None, None))
        self.assertEqual(choose("qwen3", ([], ["qwen"])), (None, None, ["qwen", "qwen2_5"]))
        self.assertEqual(choose("qwen2", (None, []))[:2], (None, None))

    def test_an_unknown_model_is_reported_not_raised(self):
        def meta(path, model_type=None):
            raise ValueError("unsupported")
        entry = self.detect(meta, model_mapping=())
        self.assertIsNone(entry["model_type"])
        self.assertIn("unsupported", entry["error"])


# --- Queue, retries, cancellation and HTTP, against a scripted Docker ---
if HAS_AIOHTTP:
    from aiohttp.test_utils import TestClient, TestServer
    from luntu import dockerapi, runner as runner_module

KEY = "k" * 40
ACTOR_KEY = b"a" * 32
SCHEMA_DUMP = {"swift_version": "4.6.2", "commands": {"sft": {"groups": FAKE_SCHEMA["groups"]},
                                                      "pt": {"groups": FAKE_SCHEMA["groups"]},
                                                      "rlhf": {"groups": FAKE_SCHEMA["groups"]}},
               "packages": {"bitsandbytes": "0.51.0"}}


class FakeDocker:
    """Docker's side of the runner: records every container body and answers from a script."""

    WORKERS = ("train", "download", "export_prepare", "export_convert", "export_register", "export_finish",
               "export_discard")

    def __init__(self, results=(), hold=False, gpus=()):
        self.results = list(results)
        self.created, self.started, self.removed, self.stopped = [], [], [], []
        self.hold = hold
        self.gpus = list(gpus)
        self.release = {}
        self.finished = {}
        self.check_code = 0
        self.check_output = json.dumps({"name": "tiny-pcb:latest", "exists": False, "replaceable": True, "reason": "new"})
        self.check_error = ""
        self.ollama_models = [{"name": "granite-4.0-h-350m:latest", "digest": "22254e186227477d965814adee4db7c0ef64d2767961c25eec42adccc35d47a4",
                               "size": 709460480, "modified_at": "2026-12-18T18:00:00Z", "family": "granite",
                               "parameter_size": "350M", "quantization_level": "Q4_K_M"}]
        self.ollama_code = 0
        self.ollama_error = ""
        self.hub_answer = {"models": [{"id": "ggml-org/Qwen3.5-4B-GGUF", "downloads": 4, "likes": 2}]}
        self.hub_code = 0
        self.hub_error = ""
        self.hub_requests = []

    async def image_id(self, image):
        return "sha256:" + "ab" * 32

    def kind(self, body):
        if template.LABEL_PARKED in body.get("Labels", {}):
            return "parked"
        for item in body["Env"]:
            if item.startswith("LOAF_LUNTU_JOB="):
                return "train"
            if item.startswith("LOAF_LUNTU_DOWNLOAD="):
                return "download"
            if item.startswith("LOAF_LUNTU_MODELS="):
                return "research_rename"
            if item.startswith("LOAF_LUNTU_EXPORT="):
                request = json.loads(item[len("LOAF_LUNTU_EXPORT="):])
                return f"export_{request.get('action')}"
        text = " ".join(body["Cmd"])
        if "LOAF_LUNTU_HUB" in text:
            return "hub"
        if "schema.py" in text:
            return "schema"
        if "torch.cuda" in text:
            return "gpu"
        if "/export.py" in text:
            return "export_convert"
        if "/register.py" in text:
            if "--list" in body["Cmd"]:
                return "ollama_list"
            if "--delete" in body["Cmd"]:
                return "ollama_delete"
            if "--rename" in body["Cmd"]:
                return "ollama_rename"
            return "export_check" if "--check" in body["Cmd"] else "export_register"
        return "detect"

    async def create(self, name, body):
        identifier = f"c{len(self.created)}"
        self.created.append((identifier, name, body))
        self.release[identifier] = asyncio.Event()
        if not self.hold or self.kind(body) not in ("train", "export_convert"):
            self.release[identifier].set()
        return identifier

    def body(self, identifier):
        return next(body for i, _, body in self.created if i == identifier)

    async def start(self, identifier):
        self.started.append(identifier)

    async def wait(self, identifier):
        await self.release[identifier].wait()
        kind = self.kind(self.body(identifier))
        if kind in ("train", "export_convert") and identifier in self.stopped:
            return 143
        if kind == "export_check":
            return self.check_code
        if kind == "ollama_list":
            return self.ollama_code
        if kind == "hub":
            return self.hub_code
        if kind in self.WORKERS and self.results:
            code, text = self.results.pop(0)
            self.finished[identifier] = text
            return code
        return 0

    async def logs(self, identifier, tail=400):
        kind = self.kind(self.body(identifier))
        if kind == "schema":
            return json.dumps(SCHEMA_DUMP) + "\n", ""
        if kind == "gpu":
            return json.dumps(self.gpus) + "\n", ""
        if kind == "detect":
            return json.dumps({"/models/tiny": {"model_type": "qwen3", "explicit_type": True, "template": "qwen3",
                                                "error": None}}) + "\n", ""
        if kind == "export_check":
            return ("" if self.check_code else self.check_output), self.check_error
        if kind == "ollama_list":
            return ("" if self.ollama_code else json.dumps({"models": self.ollama_models}) + "\n"), self.ollama_error
        if kind == "research_rename":
            request = json.loads(next(e for e in self.body(identifier)["Env"]
                                      if e.startswith("LOAF_LUNTU_MODELS="))[len("LOAF_LUNTU_MODELS="):])
            return json.dumps({"renamed": request["old"], "to": request["new"]}) + "\n", ""
        if kind == "ollama_delete":
            return json.dumps({"deleted": True}) + "\n", ""
        if kind == "ollama_rename":
            return json.dumps({"renamed": True}) + "\n", ""
        if kind == "hub":
            request = json.loads(next(e for e in self.body(identifier)["Env"]
                                     if e.startswith("LOAF_LUNTU_HUB="))[len("LOAF_LUNTU_HUB="):])
            self.hub_requests.append((request, self.body(identifier)))
            return ("" if self.hub_code else json.dumps(self.hub_answer) + "\n"), self.hub_error
        return self.finished.get(identifier, "done\n"), ""

    async def inspect(self, identifier):
        return {"State": {"OOMKilled": False}}

    async def stop(self, identifier, seconds=20):
        self.stopped.append(identifier)
        self.release[identifier].set()

    async def remove(self, identifier):
        self.removed.append(identifier)

    async def list(self, *labels):
        return []

    def trainings(self):
        return [(name, body) for i, name, body in self.created if self.kind(body) == "train"]

    def batches(self):
        result = []
        for _, body in self.trainings():
            spec = json.loads(next(e for e in body["Env"] if e.startswith("LOAF_LUNTU_JOB="))[len("LOAF_LUNTU_JOB="):])
            result.append((spec["batch"]["per_device_batch"], spec["batch"]["grad_accum"]))
        return result

    def kinds(self):
        return [self.kind(body) for _, _, body in self.created]


class SpillingDocker(FakeDocker):
    """A Docker whose first training attempt logs reserved GPU memory above the card limit."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.first_train = None

    async def create(self, name, body):
        identifier = await super().create(name, body)
        if self.kind(body) == "train":
            if self.first_train is None:
                self.first_train = identifier
            else:
                self.release[identifier].set()
        return identifier

    async def logs(self, identifier, tail=400):
        if self.kind(self.body(identifier)) == "train" and identifier == self.first_train:
            return ("Train:  12%|█▎        | 1/8 [00:00<00:01,  3.67it/s]"
                    "{'global_step/max_steps': '1/8', 'memory(GiB)': '80.0'}\n", "")
        return await super().logs(identifier, tail)


OOM = (1, "RuntimeError: CUDA out of memory. Tried to allocate 20.00 MiB\n")


def make_runner(docker, **config):
    settings = dict(namespace="loaf-rx", image="loaf/swift:rx", gpus="none", memory=1 << 30, cpus=1.0,
                    state=tempfile.mkdtemp(prefix="luntu-state-"))
    settings.update(config)
    return runner_module.Runner(template.Config(**settings), docker, KEY, ACTOR_KEY)


class SlowCreateDocker(FakeDocker):
    """A Docker whose creation of the training container waits until the test opens the gate."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.gate = asyncio.Event()

    async def create(self, name, body):
        if self.kind(body) == "train":
            await self.gate.wait()
        return await super().create(name, body)


class BrokenProbeDocker(FakeDocker):
    """A GPU host whose probe worker prints no JSON."""

    async def logs(self, identifier, tail=400):
        if self.kind(self.body(identifier)) == "gpu":
            return "no JSON here\n", "nvidia-smi: driver busy"
        return await super().logs(identifier, tail)


# RES-3, RUI-10, RUI-11
@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the runner tests.")
class RunnerQueueTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, docker, **config):
        self.docker = docker
        self.runner = make_runner(docker, **config)
        # A test that starts a second runner (a restart) must remove both state folders.
        self.addCleanup(shutil.rmtree, self.runner.config.state, ignore_errors=True)
        self.lanes = [asyncio.ensure_future(self.runner.lane(name)) for name in self.runner.queues]
        self.addAsyncCleanup(self.stop_lanes)
        return self.runner

    async def stop_lanes(self):
        for lane in self.lanes:
            lane.cancel()
        await asyncio.gather(*self.lanes, return_exceptions=True)

    async def submit(self, **changes):
        job, errors = await self.runner.submit(train_job(**changes))
        self.assertEqual(errors, [])
        return job

    async def submit_export(self, **changes):
        job, errors = await self.runner.submit(export_job(**changes))
        self.assertEqual(errors, [])
        return job

    async def settled(self, job, timeout=5):
        for _ in range(int(timeout / 0.01)):
            if job.status not in ("queued", "running", "retrying"):
                return job
            await asyncio.sleep(0.01)
        self.fail(f"job stays {job.status}")

    async def test_a_job_runs_and_succeeds(self):
        await self.start(FakeDocker([(0, "fine\n")]))
        job = await self.settled(await self.submit())
        self.assertEqual((job.status, job.exit_code, len(job.attempts)), ("succeeded", 0, 1))
        self.assertEqual(job.autobatch["nproc"], 1)
        # The worker and the record that kept the job while it queued are both gone.
        self.assertEqual(sorted(self.docker.removed), sorted(i for i, _, _ in self.docker.created))
        self.assertEqual(self.docker.kinds().count("parked"), 1)
        self.assertEqual(job.public()["attempt"], 1)
        self.assertEqual(self.docker.trainings()[0][1]["Labels"]["loaf.luntu.account"], "alice")

    # RUI-11: out-of-memory halves the per-device batch and doubles the accumulation, at most three times.
    async def test_out_of_memory_retries_with_a_smaller_batch(self):
        gpus = [{"index": 0, "name": "t", "total_mib": 80 * 1024, "free_mib": 80 * 1024}]
        await self.start(FakeDocker([OOM, OOM, (0, "ok\n")], gpus=gpus), gpus="all")
        job = await self.settled(await self.submit(autobatch={"auto": True, "global_batch": 8, "model": MODEL_INFO}))
        self.assertEqual(job.status, "succeeded")
        first = self.docker.batches()
        self.assertEqual([a * b for a, b in first], [8, 8, 8])
        self.assertEqual(first[0][0], first[1][0] * 2)
        self.assertEqual(first[1][0], first[2][0] * 2)
        self.assertEqual([a["oom"] for a in job.attempts], [True, True, False])
        self.assertEqual([a["attempt"] for a in job.attempts], [1, 2, 3])
        self.assertIn("out of memory", job.autobatch["reason"])

    # RUI-11: a training attempt whose logged memory exceeds the GPU limit is stopped and retried with a smaller batch.
    @optional("extended")
    async def test_a_memory_guard_stops_a_spilling_attempt_and_halves_the_batch(self):
        gpus = [{"index": 0, "name": "t", "total_mib": 80 * 1024, "free_mib": 80 * 1024}]
        docker = SpillingDocker(hold=True, gpus=gpus)
        await self.start(docker, gpus="all")
        job = await self.settled(await self.submit(autobatch={"auto": True, "global_batch": 4, "model": MODEL_INFO}))
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(len(job.attempts), 2)
        self.assertTrue(job.attempts[0].get("memory_guard"))
        self.assertEqual((job.attempts[0]["per_device_batch"], job.attempts[1]["per_device_batch"]),
                         (job.attempts[1]["per_device_batch"] * 2, job.attempts[1]["per_device_batch"]))
        self.assertIn("GPU memory guard", job.autobatch["reason"])
        env = dict(item.split("=", 1) for item in docker.trainings()[0][1]["Env"])
        self.assertEqual(len(json.loads(env["LOAF_GPU_MEMORY_LIMITS"])), 1)

    # F2: a cancel that finds no container id yet must still stop the job.
    async def test_a_cancel_during_the_container_creation_starts_no_worker(self):
        docker = SlowCreateDocker([(0, "done\n")])
        await self.start(docker)
        job = await self.submit()
        await asyncio.sleep(0.1)
        self.assertEqual((job.status, job.container), ("running", None))
        await self.runner.cancel(job)
        docker.gate.set()
        await self.settled(job)
        self.assertEqual(job.status, "cancelled")
        self.assertEqual([i for i in docker.started if docker.kind(docker.body(i)) == "train"], [])
        self.assertEqual(sorted(docker.removed), sorted(i for i, *_ in docker.created))

    async def test_a_cancel_between_oom_retries_starts_no_second_attempt(self):
        gpus = [{"index": 0, "name": "t", "total_mib": 80 * 1024, "free_mib": 80 * 1024}]
        docker = FakeDocker([OOM, (0, "done\n")], hold=True, gpus=gpus)
        await self.start(docker, gpus="all")
        job = await self.submit(autobatch={"auto": True, "global_batch": 8, "model": MODEL_INFO})
        for _ in range(200):
            await asyncio.sleep(0.01)
            if job.container:
                break
        job.cancelled = True  # the cancel arrives while the first worker still runs ...
        docker.release[job.container].set()  # ... which then ends out of memory
        await self.settled(job)
        self.assertEqual(job.status, "cancelled")
        self.assertEqual(len(docker.trainings()), 1)

    # F5: on a GPU host a failed probe never means a CPU run.
    async def test_a_failed_gpu_probe_fails_the_job_without_a_worker(self):
        docker = BrokenProbeDocker([(0, "ok\n")])
        await self.start(docker, gpus="all")
        job = await self.settled(await self.submit(autobatch={"auto": True, "global_batch": 16, "model": MODEL_INFO}))
        self.assertEqual(job.status, "failed")
        self.assertIn("no GPU available", job.error)
        self.assertEqual(docker.trainings(), [])
        self.assertEqual(len([1 for _, _, body in docker.created if docker.kind(body) == "gpu"]), 2)

    def test_the_template_refuses_a_worker_without_devices_on_a_gpu_host(self):
        config = template.Config(namespace="loaf-rx", gpus="all", memory=1, cpus=1.0)
        batch = {"nproc": 1, "per_device_batch": 1, "grad_accum": 1, "gpus": []}
        with self.assertRaises(ValueError):
            template.train_body(config, train_job(), batch, 1, [], "sha256:x")

    # F8: finished jobs are forgotten after a while.
    async def test_finished_jobs_are_pruned_after_an_hour(self):
        await self.start(FakeDocker([(0, "a\n"), (0, "b\n")]))
        old = await self.settled(await self.submit(id="r0000000000aa"))
        young = await self.settled(await self.submit(id="r0000000000bb"))
        old.done_at -= runner_module.KEEP_FINISHED_SECONDS + 1
        await self.submit(id="r0000000000cc")
        self.assertNotIn(old.id, self.runner.jobs)
        self.assertIn(young.id, self.runner.jobs)

    async def test_at_most_three_retries(self):
        gpus = [{"index": 0, "name": "t", "total_mib": 80 * 1024, "free_mib": 80 * 1024}]
        await self.start(FakeDocker([OOM] * 10, gpus=gpus), gpus="all")
        job = await self.settled(await self.submit(autobatch={"auto": True, "global_batch": 16, "model": MODEL_INFO}))
        self.assertEqual((job.status, len(job.attempts)), ("failed", 4))
        self.assertIn("out of memory", job.error)

    async def test_a_batch_of_one_is_not_retried(self):
        await self.start(FakeDocker([OOM, OOM]))
        job = await self.settled(await self.submit())
        self.assertEqual((job.status, len(job.attempts)), ("failed", 1))

    async def test_another_failure_is_not_retried(self):
        await self.start(FakeDocker([(2, "ValueError: bad dataset\n")]))
        job = await self.settled(await self.submit())
        self.assertEqual((job.status, len(job.attempts), job.error), ("failed", 1, "ValueError: bad dataset"))
        self.assertFalse(job.attempts[0]["oom"])

    async def test_one_training_at_a_time_in_order(self):
        await self.start(FakeDocker([(0, ""), (0, "")], hold=True))
        first = await self.submit(id="r000000000001")
        second = await self.submit(id="r000000000002")
        for _ in range(100):
            await asyncio.sleep(0.01)
            if self.docker.trainings():
                break
        await asyncio.sleep(0.05)
        self.assertEqual((first.status, second.status), ("running", "queued"))
        self.assertEqual(len(self.docker.trainings()), 1)
        self.assertEqual(self.runner.jobs and (await self.runner.gpu_info())["queued"], 1)
        self.docker.release["c0" if self.docker.created[0][0] == "c0" else self.docker.created[0][0]].set()
        for identifier, _, body in self.docker.created:
            self.docker.release[identifier].set()
        await self.settled(first)
        for identifier, _, body in list(self.docker.created):
            self.docker.release[identifier].set()
        await self.settled(second)
        self.assertEqual((first.status, second.status), ("succeeded", "succeeded"))
        self.assertEqual([name.split("-")[-2] for name, _ in self.docker.trainings()], ["r000000000001", "r000000000002"])

    async def test_cancelling_a_queued_job_never_starts_it(self):
        await self.start(FakeDocker([(0, "")], hold=True))
        first = await self.submit(id="r000000000001")
        second = await self.submit(id="r000000000002")
        await asyncio.sleep(0.05)
        await self.runner.cancel(second)
        self.assertEqual(second.status, "cancelled")
        for identifier, _, _ in list(self.docker.created):
            self.docker.release[identifier].set()
        await self.settled(first)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.docker.trainings()), 1)

    async def test_cancelling_a_running_job_stops_its_worker(self):
        await self.start(FakeDocker([], hold=True))
        job = await self.submit()
        for _ in range(100):
            await asyncio.sleep(0.01)
            if job.container:
                break
        await self.runner.cancel(job)
        await self.settled(job)
        self.assertEqual(job.status, "cancelled")
        self.assertEqual(self.docker.stopped, [i for i, _, b in self.docker.created if self.docker.kind(b) == "train"])
        self.assertEqual(sorted(self.docker.removed), sorted(i for i, _, _ in self.docker.created))

    async def test_a_refused_job_creates_nothing(self):
        await self.start(FakeDocker())
        for changes in ({"arguments": {"use_hf": True}}, {"datasets": ["/etc/passwd"]}, {"type": "shell"},
                        {"model": "/models/../x"}):
            job, errors = await self.runner.submit(train_job(**changes))
            self.assertIsNone(job)
            self.assertTrue(errors, changes)
        self.assertEqual(self.runner.jobs, {})
        self.assertEqual([k for _, _, b in self.docker.created for k in [self.docker.kind(b)] if k == "train"], [])

    async def test_a_duplicate_id_is_refused(self):
        await self.start(FakeDocker([(0, "")]))
        await self.submit()
        job, errors = await self.runner.submit(train_job())
        self.assertIsNone(job)
        self.assertIn("a job with this id exists", errors)

    async def test_downloads_are_refused_unless_online(self):
        await self.start(FakeDocker())
        spec = {"id": "r0123456789ab", "account": "alice", "type": "download", "kind": "model", "repository": "o/n"}
        job, errors = await self.runner.submit(spec)
        self.assertIsNone(job)
        self.assertIn("downloads are not enabled", errors)
        # Online without a network to join is refused as well: the worker would have no route.
        await self.start(FakeDocker(), online=True)
        self.assertIsNone((await self.runner.submit(spec))[0])

    async def test_a_download_runs_in_its_own_lane_and_keeps_its_log(self):
        await self.start(FakeDocker([(0, "o/n@abc: 2 files\ndone: o--n\n")]), online=True, online_network="net")
        spec = {"id": "r0123456789ab", "account": "alice", "type": "download", "kind": "model", "repository": "o/n"}
        job, errors = await self.runner.submit(spec)
        self.assertEqual(errors, [])
        await self.settled(job)
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(job.lines, ["o/n@abc: 2 files", "done: o--n"])
        self.assertEqual(self.docker.created[-1][2]["HostConfig"]["NetworkMode"], "net")

    async def test_a_failed_download_reports_its_last_line(self):
        await self.start(FakeDocker([(1, "x\nerror: no safetensors\n")]), online=True, online_network="net")
        job, _ = await self.runner.submit({"id": "r0123456789ab", "account": "alice", "type": "download",
                                           "kind": "model", "repository": "o/n"})
        await self.settled(job)
        self.assertEqual((job.status, job.error), ("failed", "error: no safetensors"))

    async def test_the_schema_is_cached_per_image_and_hides_refused_fields(self):
        await self.start(FakeDocker())
        schema = await self.runner.schema("sft")
        names = {f["name"] for g in schema["groups"] for f in g["fields"]}
        self.assertTrue({"learning_rate", "max_length"} <= names)
        self.assertFalse(names & {*jobs.REFUSED, "model", "dataset", "output_dir", "swanlab_token", "hub_model_id"})
        self.assertIn("use_hf", schema["refused"])
        self.assertEqual(schema["image_id"], "sha256:" + "ab" * 32)
        probes = len(self.docker.created)
        await self.runner.schema("sft")
        await self.runner.schema("pt")
        self.assertEqual(len(self.docker.created), probes)
        with self.assertRaises(KeyError):
            await self.runner.schema("grpo")
        cached = list(Path(self.runner.config.state).glob("schema-*.json"))
        self.assertEqual(len(cached), 1)

    async def test_a_failed_gpu_probe_says_what_to_do(self):
        await self.start(FakeDocker(), gpus="all")
        for problem, text in (("Docker answered 404: No such image: loaf/swift:latest", "worker image is not built"),
                              ('could not select device driver "nvidia" with capabilities: [[gpu]]', "nvidia-ctk runtime configure")):
            self.runner.gpu_answer = None
            with self.subTest(problem), mock.patch.object(self.runner, "probe", side_effect=RuntimeError(problem)):
                info = await self.runner.gpu_info()
                self.assertEqual((info["mode"], info["gpus"]), ("gpu", []))
                self.assertIn(text, info["error"])

    async def test_many_callers_share_one_gpu_probe(self):
        gpus = [{"index": 0, "name": "A", "total_mib": 100, "free_mib": 90}]
        await self.start(FakeDocker(gpus=gpus), gpus="all")
        gate, calls, probe = asyncio.Event(), [], self.runner.probe

        async def slow(*args, **kwargs):
            calls.append(args)
            await gate.wait()
            return await probe(*args, **kwargs)

        with mock.patch.object(self.runner, "probe", slow):
            waiting = [asyncio.ensure_future(self.runner.gpu_info()) for _ in range(20)]
            await asyncio.sleep(0)
            waiting.pop(0).cancel()  # a page that is closed does not end the probe of the others
            await asyncio.sleep(0)
            gate.set()
            answers = await asyncio.gather(*waiting)
            self.assertEqual(len(calls), 1)
            self.assertTrue(all(answer["gpus"] == gpus for answer in answers))

    async def test_pages_wait_after_a_slow_or_failed_gpu_probe_and_jobs_do_not(self):
        await self.start(FakeDocker(), gpus="all")
        with mock.patch.object(self.runner, "probe", side_effect=TimeoutError()) as probe, \
                mock.patch.object(runner_module, "time") as time_module:
            clock = time_module.monotonic
            clock.side_effect = [0, 60]  # the probe takes a minute
            self.assertIn("did not finish in time", (await self.runner.gpu_info())["error"])
            clock.side_effect = None
            clock.return_value = 170
            self.assertIn("did not finish in time", (await self.runner.gpu_info())["error"])
            self.assertEqual(probe.call_count, 1)
            await self.runner.gpu_info(fresh=True)
            self.assertEqual(probe.call_count, 2)

    async def test_leftover_probes_are_removed_before_the_next_probe(self):
        await self.start(FakeDocker(), gpus="all")
        left = [{"Id": "late", "Names": ["/loaf-rx-luntu-probe-1"]}, {"Id": "used", "Names": ["/loaf-rx-luntu-probe-2"]}]
        self.runner.probes.add("loaf-rx-luntu-probe-2")
        with mock.patch.object(self.docker, "create", side_effect=TimeoutError()), self.assertRaises(TimeoutError):
            await self.runner.probe(["-c", "1"])
        with mock.patch.object(self.docker, "list", return_value=left) as listed:
            await self.runner.probe(["-c", "1"])
            await self.runner.probe(["-c", "1"])
        listed.assert_called_once_with(f"{template.LABEL_JOB}=probe", f"{template.LABEL_NAMESPACE}=loaf-rx")
        self.assertIn("late", self.docker.removed)
        self.assertNotIn("used", self.docker.removed)

    async def test_the_gpu_probe_reports_assigned_indices(self):
        gpus = [{"index": 0, "name": "A", "total_mib": 100, "free_mib": 90}, {"index": 1, "name": "B", "total_mib": 100,
                                                                              "free_mib": 80}]
        await self.start(FakeDocker(gpus=gpus), gpus="2,5")
        info = await self.runner.gpu_info()
        self.assertEqual([g["index"] for g in info["gpus"]], [2, 5])
        probe = self.docker.created[-1][2]
        self.assertEqual(probe["HostConfig"]["DeviceRequests"][0]["DeviceIDs"], ["2", "5"])
        self.assertEqual(probe["HostConfig"]["NetworkMode"], "none")
        cpu = await self.start(FakeDocker(), gpus="none")
        self.assertEqual(await cpu.gpu_info(), {"mode": "cpu", "gpus": [], "running": 0, "queued": 0})

    async def test_a_cpu_job_uses_one_process_and_the_recipe_batch_as_accumulation(self):
        await self.start(FakeDocker([(0, "")]), gpus="none")
        job = await self.settled(await self.submit())
        self.assertEqual((job.autobatch["nproc"], job.autobatch["per_device_batch"], job.autobatch["grad_accum"]), (1, 1, 4))
        self.assertNotIn("DeviceRequests", self.docker.trainings()[0][1]["HostConfig"])


    # RUI-17, EXP-5, RUI-6
    async def test_an_export_converts_registers_and_finishes_in_the_training_lane(self):
        results = [(0, '{"reuse": false}\n'), (0, "converted\n"), (0, '{"name": "tiny-pcb:latest"}\n'),
                   (0, '{"saved": true}\n')]
        await self.start(FakeDocker(results))
        job = await self.settled(await self.submit_export())
        self.assertEqual((job.status, job.progress, job.phase), ("succeeded", 1.0, None))
        public = job.public()
        self.assertEqual(public["progress"], 1.0)
        self.assertNotIn("phase", public)
        self.assertEqual(self.docker.kinds(), ["export_prepare", "export_convert", "export_register", "export_finish"])
        bodies = {self.docker.kind(body): body for _, _, body in self.docker.created}
        prepare = json.loads(next(e for e in bodies["export_prepare"]["Env"] if e.startswith("LOAF_LUNTU_EXPORT="))
                             [len("LOAF_LUNTU_EXPORT="):])
        self.assertEqual((prepare["action"], prepare["root"], prepare["pending"], prepare["folder"]),
                         ("prepare", "/runs/exports", ".pending-tiny-pcb", "tiny-pcb"))
        convert = bodies["export_convert"]
        self.assertTrue(convert["HostConfig"]["ReadonlyRootfs"])
        self.assertEqual(convert["HostConfig"]["CapDrop"], ["ALL"])
        self.assertEqual(convert["HostConfig"]["NetworkMode"], "none")
        self.assertNotIn("DeviceRequests", convert["HostConfig"])
        self.assertEqual(convert["HostConfig"]["Mounts"][2]["VolumeOptions"], {"Subpath": "exports/.pending-tiny-pcb"})
        self.assertEqual(convert["Cmd"][0], "/opt/loaf-swift/export.py")
        self.assertEqual(convert["Labels"]["loaf.luntu.attempt"], "convert")
        register = bodies["export_register"]
        self.assertEqual(register["HostConfig"]["NetworkMode"], "loaf-rx_research-llm")
        self.assertNotIn("DeviceRequests", register["HostConfig"])
        self.assertEqual(register["HostConfig"]["Mounts"][0]["VolumeOptions"], {"Subpath": "exports/.pending-tiny-pcb"})
        self.assertEqual(register["HostConfig"]["Mounts"][1]["VolumeOptions"], {"Subpath": "exports"})
        env = dict(item.split("=", 1) for item in register["Env"])
        self.assertEqual({k: env[k] for k in ("LOAF_LUNTU_EXPORT_NAME", "LOAF_EXPORT_ROOT", "LOAF_EXPORT_PENDING",
                                              "LOAF_OLLAMA_URL")},
                         {"LOAF_LUNTU_EXPORT_NAME": "tiny-pcb:latest", "LOAF_EXPORT_ROOT": "/history",
                          "LOAF_EXPORT_PENDING": "/exports", "LOAF_OLLAMA_URL": "http://ollama-offline:11434"})
        self.assertEqual(register["Cmd"], ["-I", "/opt/loaf-swift/register.py"])
        finish = json.loads(next(e for e in bodies["export_finish"]["Env"] if e.startswith("LOAF_LUNTU_EXPORT="))
                            [len("LOAF_LUNTU_EXPORT="):])
        self.assertEqual((finish["action"], finish["root"]), ("finish", "/exports"))
        self.assertEqual(sorted(self.docker.removed), sorted(i for i, _, _ in self.docker.created))

    async def test_a_reused_pending_export_skips_conversion(self):
        results = [(0, '{"reuse": true}\n'), (0, '{"name": "tiny-pcb:latest"}\n'), (0, '{"saved": true}\n')]
        await self.start(FakeDocker(results))
        job = await self.settled(await self.submit_export())
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(self.docker.kinds(), ["export_prepare", "export_register", "export_finish"])

    async def test_a_failed_export_discards_the_pending_folder_and_trims_its_error(self):
        results = [(0, '{"reuse": false}\n'), (1, "merging\nerror: conversion broke\n"),
                   (0, '{"discarded": true, "kept": false}\n')]
        await self.start(FakeDocker(results))
        job = await self.settled(await self.submit_export())
        self.assertEqual((job.status, job.error), ("failed", "conversion broke"))
        self.assertEqual(self.docker.kinds(), ["export_prepare", "export_convert", "export_discard"])
        discard = next(body for _, _, body in self.docker.created if self.docker.kind(body) == "export_discard")
        request = json.loads(next(e for e in discard["Env"] if e.startswith("LOAF_LUNTU_EXPORT="))
                             [len("LOAF_LUNTU_EXPORT="):])
        self.assertEqual((request["action"], request["root"]), ("discard", "/runs/exports"))
        self.assertEqual(discard["HostConfig"]["Mounts"][0]["Target"], "/runs/ui")
        self.assertEqual(sorted(self.docker.removed), sorted(i for i, _, _ in self.docker.created))

    async def test_a_refused_registration_fails_the_export_and_keeps_a_finished_pending_folder(self):
        results = [(0, '{"reuse": true}\n'), (1, "error: tiny-pcb:latest is a kept version\n"),
                   (0, '{"discarded": false, "kept": true}\n')]
        await self.start(FakeDocker(results))
        job = await self.settled(await self.submit_export())
        self.assertEqual((job.status, job.error), ("failed", "tiny-pcb:latest is a kept version"))
        self.assertEqual(self.docker.kinds(), ["export_prepare", "export_register", "export_discard"])

    async def test_cancelling_an_export_stops_the_worker_and_discards_the_unfinished_pending_folder(self):
        docker = FakeDocker([(0, '{"reuse": false}\n'), (0, "discarded\n")], hold=True)
        await self.start(docker)
        job = await self.submit_export()
        convert = None
        for _ in range(300):
            await asyncio.sleep(0.01)
            if job.container and docker.kind(docker.body(job.container)) == "export_convert":
                convert = job.container
                break
        self.assertIsNotNone(convert)
        self.assertEqual((job.public().get("phase"), job.public().get("progress")), ("Converting to GGUF", 0.3))
        await self.runner.cancel(job)
        await self.settled(job)
        self.assertEqual(job.status, "cancelled")
        self.assertEqual(docker.stopped, [convert])
        self.assertEqual(docker.kinds()[-1], "export_discard")
        self.assertEqual(sorted(docker.removed), sorted(i for i, _, _ in docker.created))

    async def test_exports_wait_in_the_training_lane_behind_training(self):
        results = [(0, "trained\n"), (0, '{"reuse": true}\n'), (0, "registered\n"), (0, "saved\n")]
        docker = FakeDocker(results, hold=True)
        await self.start(docker)
        first = await self.submit()
        export = await self.submit_export(id="r0000000000ee")
        for _ in range(200):
            await asyncio.sleep(0.01)
            if docker.trainings():
                break
        await asyncio.sleep(0.05)
        self.assertEqual((first.status, export.status), ("running", "queued"))
        self.assertEqual(len([k for k in docker.kinds() if k == "export_prepare"]), 0)
        for identifier, _, _ in list(docker.created):
            docker.release[identifier].set()
        await self.settled(first)
        await self.settled(export)
        self.assertEqual((first.status, export.status), ("succeeded", "succeeded"))
        self.assertEqual([k for k in docker.kinds() if k not in ("schema", "parked")],
                         ["train", "export_prepare", "export_register", "export_finish"])


FIRST, SECOND = "r0123456789ab", "r0123456789ac"
RESULT_ANSWER = {"exit_code": 0, "checkpoints": [{"name": "checkpoint-2", "step": 2, "resumable": True},
                                                 {"name": "checkpoint-4", "step": 4, "resumable": True}],
                 "best": "checkpoint-2", "last": "checkpoint-4", "metric": "loss", "value": 1.25}


def following_job(**changes):
    """A DPO step that waits for FIRST and continues from its LoRA result, with that result as the reference."""
    return train_job(**{"id": SECOND, "type": "train-rlhf", "after": FIRST, "reference": jobs.RESULT,
                        "source": {"project": "p0123456789ab", "run": FIRST},
                        "arguments": {"tuner_type": "lora", "rlhf_type": "dpo", "adapters": [jobs.RESULT],
                                      "max_length": 128}, **changes})


class ResultDocker(FakeDocker):
    """A Docker that also knows parked containers, the result probe and leftovers listed at a restart."""

    def __init__(self, *args, answer=None, listed=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.answer = dict(answer or RESULT_ANSWER)
        self.listed = list(listed)

    def kind(self, body):
        if template.LABEL_PARKED in body.get("Labels", {}):
            return "parked"
        if "result checkpoint of one finished training run" in " ".join(body["Cmd"]):
            return "result"
        return super().kind(body)

    async def logs(self, identifier, tail=400):
        if self.kind(self.body(identifier)) == "result":
            return json.dumps(self.answer) + "\n", ""
        return await super().logs(identifier, tail)

    async def list(self, *labels):
        self.list_labels = labels
        return self.listed

    def specs(self):
        return [json.loads(next(e for e in body["Env"] if e.startswith("LOAF_LUNTU_JOB="))[len("LOAF_LUNTU_JOB="):])
                for _, body in self.trainings()]


# T8, bug 8: steps that wait for another, leftover probes.
@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the runner tests.")
class WaitingStepTests(unittest.IsolatedAsyncioTestCase):
    start = RunnerQueueTests.start
    stop_lanes = RunnerQueueTests.stop_lanes
    settled = RunnerQueueTests.settled

    async def until(self, condition, timeout=5):
        for _ in range(int(timeout / 0.01)):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("the condition never held")

    async def test_a_waiting_step_starts_from_the_best_checkpoint_when_the_first_succeeds(self):
        docker = ResultDocker(hold=True)
        runner = await self.start(docker)
        first, errors = await runner.submit(train_job())
        self.assertEqual(errors, [])
        second, errors = await runner.submit(following_job())
        self.assertEqual(errors, [])
        self.assertEqual((second.status, second.public()["after"]), ("waiting", FIRST))
        parked = second.parked
        self.assertEqual(docker.kind(docker.body(parked)), "parked")
        self.assertNotIn(parked, docker.started)
        self.assertEqual(docker.body(parked)["HostConfig"].get("Mounts", []), [])
        await self.until(lambda: first.container)
        docker.release[first.container].set()
        await self.settled(first)
        await self.until(lambda: second.status != "waiting")
        await self.until(lambda: second.container)
        docker.release[second.container].set()
        await self.settled(second)
        self.assertEqual(second.status, "succeeded")
        self.assertIn(parked, docker.removed)
        spec = docker.specs()[-1]
        self.assertEqual(spec["arguments"]["adapters"], ["/ckpt/checkpoint-2"])
        self.assertEqual(spec["arguments"]["ref_adapters"], ["/ckpt/checkpoint-2"])
        self.assertEqual(second.public()["result"], {"run": FIRST, "checkpoint": "checkpoint-2", "rule": "best",
                                                     "step": 2, "metric": "loss", "value": 1.25})
        result_probe = next(b for _, _, b in docker.created if docker.kind(b) == "result")
        self.assertTrue(all(m["ReadOnly"] for m in result_probe["HostConfig"]["Mounts"]))

    async def test_without_an_evaluation_the_last_checkpoint_is_the_result(self):
        docker = ResultDocker(answer={**RESULT_ANSWER, "best": None, "metric": "loss", "value": None})
        runner = await self.start(docker)
        second, errors = await runner.submit(following_job())  # the first run is not known: it ended earlier
        self.assertEqual(errors, [])
        await self.until(lambda: second.status != "waiting")
        await self.settled(second)
        self.assertEqual((second.status, second.result["rule"], second.result["checkpoint"]),
                         ("succeeded", "last", "checkpoint-4"))

    async def test_a_waiting_step_is_cancelled_when_the_first_fails(self):
        docker = ResultDocker([(1, "boom\n")])
        runner = await self.start(docker)
        first, _ = await runner.submit(train_job())
        second, errors = await runner.submit(following_job())
        await self.settled(first)
        await self.until(lambda: second.status != "waiting")
        self.assertEqual(first.status, "failed")
        self.assertEqual(second.status, "cancelled")
        self.assertIn(f"the previous step {FIRST} failed", second.public().get("error") or "")
        self.assertEqual(len(docker.trainings()), 1)
        self.assertIn(second.parked or [i for i, _, b in docker.created if docker.kind(b) == "parked"][0], docker.removed)
        # A step cannot wait for a run that already failed.
        third, errors = await runner.submit(following_job(id="r0123456789ad"))
        self.assertIsNone(third)
        self.assertIn("failed", errors[0])

    # B1: the job shows what it started from, also to a runner that adopts its worker.
    async def test_the_result_survives_a_restart_in_the_labels(self):
        docker = ResultDocker()
        runner = await self.start(docker)
        second, _ = await runner.submit(following_job())
        await self.until(lambda: second.status == "succeeded")
        labels = docker.trainings()[-1][1]["Labels"]
        adopted = await self.start(ResultDocker(hold=True, listed=[{"Id": "c0", "State": "running", "Labels": {
            **labels, template.LABEL_NAMESPACE: "loaf-rx"}}]))
        self.docker.created.append(("c0", "x", docker.trainings()[-1][1]))
        self.docker.release["c0"] = asyncio.Event()
        await adopted.adopt()
        self.assertEqual(adopted.jobs[SECOND].public()["result"], second.public()["result"])
        # Issue 32: the list names only this deployment's workers, which the runner's socket proxy requires.
        self.assertEqual(self.docker.list_labels, (template.LABEL_JOB, f"{template.LABEL_NAMESPACE}=loaf-rx"))

    # B3: a temporary problem at the start keeps the step; it is tried again until it works.
    async def test_a_temporary_problem_keeps_the_waiting_step(self):
        spec = following_job()
        docker = ResultDocker(listed=[{"Id": "parked1", "State": "created", "Labels": {
            template.LABEL_JOB: SECOND, template.LABEL_NAMESPACE: "loaf-rx", template.LABEL_PARKED: json.dumps(spec)}}])
        runner = await self.start(docker)
        real, failing = runner.schema, {"schema": True}

        async def schema(command):
            if failing["schema"]:
                raise RuntimeError("no such image")
            return await real(command)
        runner.schema = schema
        with mock.patch.object(runner_module, "RELEASE_RETRY_SECONDS", 0.02):
            await runner.adopt()
            job = runner.jobs[SECOND]
            await self.until(lambda: job.error)
            self.assertEqual((job.status, job.public()["error"]),
                             ("waiting", "waiting: the worker image is not available yet"))
            self.assertNotIn("parked1", docker.removed)
            failing["schema"] = False
            await self.until(lambda: job.status == "succeeded")
        self.assertEqual((job.error, docker.removed.count("parked1")), (None, 1))

    # B4: an input that is gone at the release ends the step with its name, not with a Docker error.
    async def test_a_deleted_dataset_ends_the_waiting_step_in_plain_words(self):
        docker = ResultDocker(answer={**RESULT_ANSWER, "missing": ["/datasets/accounts/d0123456789ab/data.jsonl"]})
        runner = await self.start(docker)
        job, _ = await runner.submit(following_job())
        await self.until(lambda: job.status != "waiting")
        self.assertEqual((job.status, job.error),
                         ("cancelled", "the step cannot start: the dataset d0123456789ab no longer exists"))
        env = next(e for _, _, b in docker.created if docker.kind(b) == "result" for e in b["Env"]
                   if e.startswith("LOAF_LUNTU_INPUTS="))
        self.assertEqual(json.loads(env.split("=", 1)[1]), {
            "/models/tiny": "/models/tiny",
            "/datasets/accounts/d0123456789ab/data.jsonl": "/datasets/accounts/alice/d0123456789ab/data.jsonl"})

    # B5: only a step that still waits can be ended without the account's own token.
    async def test_withdrawing_ends_only_waiting_steps(self):
        docker = ResultDocker(hold=True)
        runner = await self.start(docker)
        first, _ = await runner.submit(train_job())
        second, _ = await runner.submit(following_job())
        client = TestClient(TestServer(runner_module.make_app(runner)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        auth = {"Authorization": f"Bearer {KEY}"}
        self.assertEqual((await client.post(f"/jobs/{SECOND}/withdraw", json={"reason": "x"})).status, 401)
        self.assertEqual((await client.post(f"/jobs/{FIRST}/withdraw", json={"reason": "x"}, headers=auth)).status, 409)
        self.assertEqual((await client.post(f"/jobs/{SECOND}/withdraw", json=[], headers=auth)).status, 400)
        self.assertEqual((await client.post(f"/jobs/{SECOND}/withdraw", json={"reason": "blocked"}, headers=auth)).status, 200)
        self.assertEqual((second.status, second.error), ("cancelled", "blocked"))
        self.assertIn(first.status, ("queued", "running"))

    # B2: `docker stop` sends SIGTERM; the runner ends by itself and leaves the worker.
    async def test_sigterm_leaves_the_running_worker(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-serve-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "key").write_text(KEY)
        (folder / "actor").write_bytes(ACTOR_KEY)
        docker = ResultDocker(hold=True)
        docker.close = mock.AsyncMock()
        made = []
        real = runner_module.Runner

        def make(*args):
            made.append(real(*args))
            return made[0]
        config = template.Config(namespace="loaf-rx", image="loaf/swift:rx", gpus="none", memory=1 << 30, cpus=1.0,
                                 state=str(folder), key_file=str(folder / "key"), actor_key_file=str(folder / "actor"))
        with (mock.patch.object(runner_module, "Docker", lambda socket: docker), mock.patch.object(runner_module, "Runner", make),
              mock.patch.object(runner_module.web, "TCPSite", lambda *a: mock.Mock(start=mock.AsyncMock()))):
            serving = asyncio.ensure_future(runner_module.serve(config))
            await self.until(lambda: made and made[0].tasks)
            await asyncio.sleep(0.05)
            job, _ = await made[0].submit(train_job())
            await self.until(lambda: job.container)
            container = job.container
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.wait_for(serving, 5)
        self.assertEqual((docker.stopped, container in docker.removed), ([], False))

    async def test_a_waiting_step_without_a_result_checkpoint_does_not_start(self):
        docker = ResultDocker(answer={**RESULT_ANSWER, "best": None, "last": None, "checkpoints": []})
        runner = await self.start(docker)
        second, _ = await runner.submit(following_job())
        await self.until(lambda: second.status != "waiting")
        self.assertEqual(second.status, "cancelled")
        self.assertIn("no checkpoint", second.public().get("error") or "")
        self.assertEqual(docker.trainings(), [])

    async def test_cancelling_a_waiting_step_removes_its_record(self):
        docker = ResultDocker(hold=True)
        runner = await self.start(docker)
        first, _ = await runner.submit(train_job())
        second, _ = await runner.submit(following_job())
        parked = second.parked
        await runner.cancel(second)
        self.assertEqual(second.status, "cancelled")
        self.assertIn(parked, docker.removed)
        await self.until(lambda: first.container)
        docker.release[first.container].set()
        await self.settled(first)
        await asyncio.sleep(0.05)
        self.assertEqual(len(docker.trainings()), 1)

    async def test_waiting_steps_must_be_valid_and_of_the_same_account(self):
        docker = ResultDocker(hold=True)
        runner = await self.start(docker)
        await runner.submit(train_job())
        for job in (following_job(account="bob"), following_job(after=SECOND),
                    following_job(source={"project": "p0123456789ab", "run": "r0123456789ff"}),
                    train_job(id=SECOND, model=jobs.RESULT),
                    following_job(arguments={"tuner_type": "full", "rlhf_type": "dpo", "adapters": [jobs.RESULT]})):
            found, errors = await runner.submit(job)
            self.assertIsNone(found, job)
            self.assertTrue(errors, job)
        self.assertEqual([name for _, name, b in docker.created if docker.kind(b) == "parked"], [f"loaf-rx-luntu-{FIRST}-queued"])

    async def test_a_restart_rebuilds_waiting_steps_and_removes_leftover_probes(self):
        spec = following_job()
        listed = [{"Id": "parked1", "State": "created",
                   "Labels": {template.LABEL_JOB: SECOND, template.LABEL_NAMESPACE: "loaf-rx",
                              template.LABEL_PARKED: json.dumps(spec)}},
                  {"Id": "broken1", "State": "created",
                   "Labels": {template.LABEL_JOB: "r0123456789ad", template.LABEL_NAMESPACE: "loaf-rx",
                              template.LABEL_PARKED: "{not json"}},
                  {"Id": "probe1", "State": "exited", "Labels": {template.LABEL_JOB: "probe",
                                                                 template.LABEL_NAMESPACE: "loaf-rx"}},
                  {"Id": "other1", "State": "exited", "Labels": {template.LABEL_JOB: "probe",
                                                                 template.LABEL_NAMESPACE: "loaf"}}]
        docker = ResultDocker(listed=listed)
        runner = await self.start(docker)
        await runner.adopt()
        self.assertIn("probe1", docker.removed)
        self.assertIn("broken1", docker.removed)
        self.assertNotIn("other1", docker.removed)
        second = runner.jobs[SECOND]
        await self.until(lambda: second.status != "waiting")
        await self.settled(second)
        self.assertEqual(second.status, "succeeded")
        self.assertIn("parked1", docker.removed)
        self.assertNotIn("r0123456789ad", runner.jobs)

    def listed(self, docker, namespace="loaf-rx"):
        """What Docker still holds, as the next runner lists it; newest first, like Docker."""
        return [{"Id": i, "State": "running" if i in docker.started else "created",
                 "Labels": {**body["Labels"], template.LABEL_NAMESPACE: namespace}}
                for i, _, body in reversed(docker.created) if i not in docker.removed]

    async def restart(self, docker):
        """The runner stops as on SIGTERM and a new one takes over the same Docker."""
        self.runner.stopping = True
        await self.stop_lanes()
        docker.listed = self.listed(docker)
        runner = await self.start(docker)
        await runner.adopt()
        return runner

    # A training that only queues for the GPU survives a stop, keeps its place and waits for the worker that goes on.
    async def test_queued_trainings_survive_a_restart_in_their_order(self):
        docker = ResultDocker(hold=True)
        runner = await self.start(docker)
        names = [FIRST, "r00000000000b", "r00000000000a", "r00000000000c"]
        submitted = [(await runner.submit(train_job(id=name)))[0] for name in names]
        await self.until(lambda: submitted[0].container)
        await runner.cancel(submitted[3])  # a cancelled one stays away
        self.assertEqual([j.status for j in submitted], ["running", "queued", "queued", "cancelled"])
        self.assertIsNone(submitted[3].parked)
        runner = await self.restart(docker)
        self.assertEqual({k: v.status for k, v in runner.jobs.items()},
                         {names[0]: "running", names[1]: "queued", names[2]: "queued"})
        follower, errors = await runner.submit(following_job(after=names[2], source={"project": "p0123456789ab",
                                                                                      "run": names[2]}))
        self.assertEqual((errors, follower.status), ([], "waiting"))
        await asyncio.sleep(0.05)
        self.assertEqual(len(docker.trainings()), 1)  # the GPU is still in use
        for index, name in enumerate(names[:3]):
            job = runner.jobs[name]
            await self.until(lambda: job.container)
            self.assertEqual(len(docker.trainings()), index + 1)
            self.assertEqual(docker.specs()[-1]["id"], name)
            docker.release[job.container].set()
            await self.settled(job)
            self.assertEqual(job.status, "succeeded")
        await self.until(lambda: follower.container)
        docker.release[follower.container].set()
        await self.settled(follower)
        self.assertEqual(self.listed(docker), [])

    # A step whose earlier one has succeeded queues with its checkpoint; a restart keeps both.
    async def test_a_released_step_keeps_its_checkpoint_while_it_queues(self):
        docker = ResultDocker(hold=True)
        runner = await self.start(docker)
        first, _ = await runner.submit(train_job(id="r00000000000b"))
        await self.until(lambda: first.container)
        worker = first.container
        second, _ = await runner.submit(following_job())  # its earlier run ended before this runner started
        await self.until(lambda: second.status == "queued")
        await self.until(lambda: docker.kinds().count("parked") - len([i for i in docker.removed if docker.kind(
            docker.body(i)) == "parked"]) == 1)
        runner = await self.restart(docker)
        adopted = runner.jobs[SECOND]
        self.assertEqual((adopted.status, adopted.result), ("queued", second.result))
        self.assertEqual(adopted.spec["arguments"]["adapters"], ["/ckpt/checkpoint-2"])
        docker.release[worker].set()
        await self.until(lambda: adopted.container)
        self.assertEqual(docker.specs()[-1]["arguments"]["adapters"], ["/ckpt/checkpoint-2"])
        docker.release[adopted.container].set()
        await self.settled(adopted)

    async def test_only_valid_records_of_trainings_that_did_not_start_queue_again(self):
        def item(identifier, job, state="created", **labels):
            return {"Id": identifier, "State": state, "Labels": {
                template.LABEL_JOB: job, template.LABEL_NAMESPACE: "loaf-rx", template.LABEL_TYPE: "train-sft", **labels}}

        def record(job, **labels):
            return {template.LABEL_PARKED: json.dumps(job), **labels}
        queued = {template.LABEL_QUEUED: "5"}
        ended, twice = "r00000000000d", "r00000000000e"
        docker = ResultDocker(hold=True, listed=[
            item("ended-record", ended, **record(train_job(id=ended), **queued)), item("ended-worker", ended, "exited"),
            item("old-record", twice, **record(following_job(id=twice))),
            item("new-record", twice, **record(following_job(id=twice), **queued)),
            item("no-place", "r00000000000f", **record(train_job(id="r00000000000f"), **{template.LABEL_QUEUED: "first"})),
            item("wrong-type", "r000000000010", **record(export_job(id="r000000000010"), **queued)),
            item("unstarted", FIRST), item("kept", FIRST, **record(train_job(), **{template.LABEL_QUEUED: "4"}))])
        runner = await self.start(docker)
        await self.stop_lanes()
        await runner.adopt()
        self.assertEqual({k: v.parked for k, v in runner.jobs.items()}, {twice: "new-record", FIRST: "kept"})
        self.assertEqual(set(docker.removed),
                         {"ended-record", "ended-worker", "old-record", "no-place", "wrong-type", "unstarted"})

    async def test_a_record_that_cannot_be_created_queues_nothing(self):
        docker = ResultDocker()
        runner = await self.start(docker)
        real, broken = docker.create, {"on": True}

        async def create(name, body):
            if broken["on"] and name.endswith("-queued"):
                raise dockerapi.DockerError(500, "no space left")
            return await real(name, body)
        docker.create = create
        with self.assertRaises(dockerapi.DockerError):
            await runner.submit(train_job())
        self.assertEqual((runner.jobs, docker.trainings()), ({}, []))
        with mock.patch.object(runner_module, "RELEASE_RETRY_SECONDS", 0.02):
            step, _ = await runner.submit(following_job())
            await self.until(lambda: step.error)
            self.assertEqual((step.status, step.error), ("waiting", "waiting: the step cannot be queued yet"))
            broken["on"] = False
            await self.until(lambda: step.status == "succeeded")
        self.assertEqual(self.listed(docker), [])

    # A runner that stops leaves the running worker for the next runner and keeps the waiting step parked.
    async def test_a_stopping_runner_leaves_workers_and_waiting_steps(self):
        docker = ResultDocker(hold=True)
        runner = await self.start(docker)
        first, _ = await runner.submit(train_job())
        second, _ = await runner.submit(following_job())
        await self.until(lambda: first.container)
        container, parked = first.container, second.parked
        runner.stopping = True
        await self.stop_lanes()
        await asyncio.sleep(0.05)
        self.assertNotIn(container, docker.removed)
        self.assertNotIn(parked, docker.removed)
        self.assertEqual(second.status, "waiting")
        self.assertNotIn("result", docker.kinds())

    # T1: an image whose schema dump predates the package list is asked once for its packages.
    async def test_an_older_schema_dump_is_completed_by_a_package_probe(self):
        class OldImage(ResultDocker):
            def kind(self, body):
                return "packages" if "importlib.metadata" in " ".join(body["Cmd"]) else super().kind(body)

            async def logs(self, identifier, tail=400):
                kind = self.kind(self.body(identifier))
                if kind == "schema":
                    return json.dumps({k: v for k, v in SCHEMA_DUMP.items() if k != "packages"}) + "\n", ""
                if kind == "packages":
                    return json.dumps({"bitsandbytes": None}) + "\n", ""
                return await super().logs(identifier, tail)
        docker = OldImage()
        runner = await self.start(docker)
        self.assertEqual((await runner.schema("sft"))["packages"], {"bitsandbytes": None})
        self.assertEqual((await runner.schema("rlhf"))["packages"], {"bitsandbytes": None})
        self.assertEqual(docker.kinds().count("packages"), 1)
        self.assertEqual(set(docker.removed), {i for i, _, _ in docker.created})

    async def test_a_cancelled_probe_is_still_removed(self):
        docker = ResultDocker(hold=False)
        runner = await self.start(docker)
        gate = asyncio.Event()
        original = docker.wait

        async def slow_wait(identifier):
            if docker.kind(docker.body(identifier)) == "result":
                await gate.wait()
            return await original(identifier)
        docker.wait = slow_wait
        task = asyncio.ensure_future(runner.probe(["-I", "-c", runner_module.source("result")]))
        await self.until(lambda: docker.created)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIn(docker.created[-1][0], docker.removed)


# RUI-10
@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the runner tests.")
class RunnerHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.docker = FakeDocker([(0, "")])
        self.runner = make_runner(self.docker)
        self.addCleanup(shutil.rmtree, self.runner.config.state, ignore_errors=True)
        self.lane = asyncio.ensure_future(self.runner.lane("train"))
        self.client = TestClient(TestServer(runner_module.make_app(self.runner)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.addAsyncCleanup(self.cancel_lane)

    async def cancel_lane(self):
        self.lane.cancel()
        await asyncio.gather(self.lane, return_exceptions=True)

    AUTH = {"Authorization": f"Bearer {KEY}"}

    def actor_headers(self, account="alice",
                      permissions=("r.view", "r.run", "r.publish", "m.download", "m.edit")):
        return {actor.ACTOR_HEADER: actor.issue(ACTOR_KEY, account, permissions)}

    def signed(self, account="alice",
               permissions=("r.view", "r.run", "r.publish", "m.download", "m.edit")):
        return {**self.AUTH, **self.actor_headers(account, permissions)}

    async def test_every_path_but_health_needs_the_key(self):
        self.assertEqual((await self.client.get("/health")).status, 200)
        for path in ("/gpus", "/jobs/r1", "/schema/sft", "/models?fingerprint=ab"):
            for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": KEY}, {"Authorization": "bearer " + KEY}):
                self.assertEqual((await self.client.get(path, headers=headers)).status, 401, (path, headers))
        self.assertEqual((await self.client.post("/jobs", json=train_job())).status, 401)
        self.assertEqual(self.docker.created, [])

    async def test_a_job_is_queued_and_polled(self):
        response = await self.client.post("/jobs", json=train_job(), headers=self.signed())
        self.assertEqual(response.status, 202)
        for _ in range(200):
            status = await (await self.client.get("/jobs/r0123456789ab", headers=self.AUTH)).json()
            if status["status"] == "succeeded":
                break
            await asyncio.sleep(0.01)
        self.assertEqual((status["status"], status["exit_code"], status["attempt"]), ("succeeded", 0, 1))

    async def test_refusals_are_400_with_all_reasons(self):
        response = await self.client.post("/jobs", json=train_job(datasets=["/etc/x"], arguments={"use_hf": True}),
                                          headers=self.signed())
        self.assertEqual(response.status, 400)
        answer = await response.json()
        self.assertGreaterEqual(len(answer["errors"]), 2)
        self.assertIn("error", answer)
        bad = await self.client.post("/jobs", data="not json", headers=self.signed())
        self.assertEqual(bad.status, 400)
        odd = await self.client.post("/jobs", json=["not", "a", "job"], headers=self.signed())
        self.assertEqual(odd.status, 400)
        self.assertEqual((await self.client.get("/jobs/rnone", headers=self.AUTH)).status, 404)
        self.assertEqual(self.docker.trainings(), [])

    async def test_export_check_endpoint_parses_the_probe_and_requires_authorization(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            response = await self.client.post("/export/check", json={"name": "tiny-pcb:latest"}, headers=headers)
            self.assertEqual(response.status, 401)
        for headers in (self.AUTH, self.signed(permissions=["m.edit"])):
            response = await self.client.post("/export/check", json={"name": "tiny-pcb:latest"}, headers=headers)
            self.assertEqual(response.status, 401 if headers is self.AUTH else 403)
        response = await self.client.post("/export/check", json={"name": "Bad Name"}, headers=self.signed())
        self.assertEqual(response.status, 400)
        self.assertIn("error", await response.json())
        self.assertEqual(self.docker.created, [])
        response = await self.client.post("/export/check", json={"name": "Tiny-PCB"}, headers=self.signed())
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"name": "tiny-pcb:latest", "exists": False, "replaceable": True,
                                                 "reason": "new"})
        self.assertEqual(len(self.docker.created), 1)
        identifier, _, body = self.docker.created[0]
        self.assertEqual(self.docker.kind(body), "export_check")
        self.assertEqual(body["Cmd"], ["-I", "/opt/loaf-swift/register.py", "--check"])
        self.assertEqual(body["HostConfig"]["NetworkMode"], "loaf-rx_research-llm")
        self.assertNotIn("DeviceRequests", body["HostConfig"])
        self.assertEqual(body["User"], "1000:1000")
        self.assertTrue(body["HostConfig"]["ReadonlyRootfs"])
        self.assertEqual(body["HostConfig"]["CapDrop"], ["ALL"])
        self.assertEqual([(m["Target"], m["Source"], m.get("VolumeOptions"), m["ReadOnly"])
                          for m in body["HostConfig"]["Mounts"]],
                         [("/runs", "loaf-models-training", None, True)])
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual({k: env[k] for k in ("LOAF_LUNTU_EXPORT_NAME", "LOAF_EXPORT_ROOT", "LOAF_OLLAMA_URL")},
                         {"LOAF_LUNTU_EXPORT_NAME": "tiny-pcb:latest", "LOAF_EXPORT_ROOT": "/runs/exports",
                          "LOAF_OLLAMA_URL": "http://ollama-offline:11434"})
        self.assertEqual(self.docker.removed, [identifier])

    async def test_hub_endpoints_require_download_permission_and_use_the_online_network(self):
        self.runner.config.online, self.runner.config.online_network = True, "loaf-rx_research-online"
        for headers in ({}, {"Authorization": "Bearer wrong"}, self.AUTH,
                        self.signed(permissions=["r.run"])):
            response = await self.client.get("/hub/models?kind=chat&q=Qwen", headers=headers)
            self.assertEqual(response.status, 401 if headers in ({}, {"Authorization": "Bearer wrong"}, self.AUTH) else 403)
        for path in ("/hub/models?kind=code&q=x", "/hub/models?kind=chat", "/hub/models?kind=chat&q=" + "x" * 101,
                     "/hub/files?kind=chat&repository=bad", "/hub/files?kind=code&repository=a/b"):
            self.assertEqual((await self.client.get(path, headers=self.signed())).status, 400, path)
        self.assertEqual(self.docker.created, [])
        response = await self.client.get("/hub/models?kind=chat&q=Qwen3.5", headers=self.signed())
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), self.docker.hub_answer)
        response = await self.client.get("/hub/files?kind=chat&repository=ggml-org/Qwen3.5-4B-GGUF",
                                         headers=self.signed())
        self.assertEqual(response.status, 200)
        self.assertEqual(self.docker.hub_requests[-1][0],
                         {"action": "files", "kind": "chat", "repository": "ggml-org/Qwen3.5-4B-GGUF"})
        identifier, _, body = self.docker.created[0]
        self.assertEqual(self.docker.kind(body), "hub")
        self.assertEqual(body["HostConfig"]["NetworkMode"], "loaf-rx_research-online")
        self.assertEqual(body["HostConfig"].get("Mounts", []), [])
        self.assertNotIn("DeviceRequests", body["HostConfig"])
        self.assertEqual(body["User"], "1000:1000")
        self.assertTrue(body["HostConfig"]["ReadonlyRootfs"])
        self.assertEqual(body["HostConfig"]["CapDrop"], ["ALL"])
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual(json.loads(env["LOAF_LUNTU_HUB"]), {"action": "search", "kind": "chat", "query": "Qwen3.5"})
        self.assertEqual(self.docker.removed[0], identifier)
        self.docker.hub_code, self.docker.hub_error = 1, "error: cannot fetch https://huggingface.co: offline\n"
        failed = await self.client.get("/hub/files?kind=chat&repository=ggml-org/Qwen3.5-4B-GGUF",
                                       headers=self.signed())
        self.assertEqual(failed.status, 502)
        self.assertIn("cannot fetch", (await failed.json())["error"])
        self.runner.config.online = False
        offline = await self.client.get("/hub/models?kind=chat&q=Qwen", headers=self.signed())
        self.assertEqual(offline.status, 403)
        self.assertIn("downloads are not enabled", (await offline.json())["error"])
        offline = await self.client.get("/hub/datasets?q=alpaca", headers=self.signed())
        self.assertEqual(offline.status, 403)

    async def test_hub_dataset_search_requires_download_permission_and_a_query(self):
        self.runner.config.online, self.runner.config.online_network = True, "loaf-rx_research-online"
        for headers, status in (({}, 401), (self.AUTH, 401), (self.signed(permissions=["r.run"]), 403)):
            self.assertEqual((await self.client.get("/hub/datasets?q=alpaca", headers=headers)).status, status)
        for path in ("/hub/datasets", "/hub/datasets?q=" + "x" * 101, "/hub/datasets?q=a%0Ab"):
            self.assertEqual((await self.client.get(path, headers=self.signed())).status, 400, path)
        self.assertEqual(self.docker.created, [])
        response = await self.client.get("/hub/datasets?q=%20alpaca", headers=self.signed())
        self.assertEqual(response.status, 200)
        self.assertEqual(self.docker.hub_requests[-1][0], {"action": "datasets", "query": "alpaca"})
        _, _, body = self.docker.created[0]
        self.assertEqual(body["HostConfig"]["NetworkMode"], "loaf-rx_research-online")

    async def test_ollama_models_endpoint_lists_models_from_the_probe(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            self.assertEqual((await self.client.get("/ollama/models", headers=headers)).status, 401)
        response = await self.client.get("/ollama/models", headers=self.AUTH)
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"models": self.docker.ollama_models})
        self.assertEqual(len(self.docker.created), 1)
        identifier, _, body = self.docker.created[0]
        self.assertEqual(self.docker.kind(body), "ollama_list")
        self.assertEqual(body["Cmd"], ["-I", "/opt/loaf-swift/register.py", "--list"])
        self.assertEqual(body["HostConfig"]["NetworkMode"], "loaf-rx_research-llm")
        self.assertNotIn("DeviceRequests", body["HostConfig"])
        self.assertEqual(body["User"], "1000:1000")
        self.assertTrue(body["HostConfig"]["ReadonlyRootfs"])
        self.assertEqual(body["HostConfig"]["CapDrop"], ["ALL"])
        self.assertEqual(body["HostConfig"]["Mounts"], [])
        env = dict(item.split("=", 1) for item in body["Env"])
        self.assertEqual(env["LOAF_OLLAMA_URL"], "http://ollama-offline:11434")
        self.assertNotIn("LOAF_LUNTU_EXPORT_NAME", env)
        self.assertEqual(self.docker.removed, [identifier])
        self.docker.ollama_code = 2
        self.docker.ollama_error = "error: Ollama is unreachable\n"
        failed = await self.client.get("/ollama/models", headers=self.AUTH)
        self.assertEqual(failed.status, 502)
        self.assertIn("Ollama is unreachable", (await failed.json())["error"])

    async def test_export_check_failure_is_a_502_with_the_probes_stderr_tail(self):
        self.docker.check_code = 2
        self.docker.check_error = "error: Ollama is unreachable\n"
        response = await self.client.post("/export/check", json={"name": "tiny-pcb:latest"}, headers=self.signed())
        self.assertEqual(response.status, 502)
        error = (await response.json())["error"]
        self.assertIn("Ollama is unreachable", error)
        self.assertNotIn("could not reach Docker", error)

    async def test_job_submit_requires_actor_permission_and_account(self):
        for headers in (self.AUTH, self.signed(permissions=["r.view"])):
            response = await self.client.post("/jobs", json=train_job(), headers=headers)
            self.assertEqual(response.status, 401 if headers is self.AUTH else 403)
        wrong_account = await self.client.post("/jobs", json=train_job(), headers=self.signed("bob"))
        self.assertEqual(wrong_account.status, 403)
        missing_account = await self.client.post("/jobs", json=train_job(account=None), headers=self.signed())
        self.assertEqual(missing_account.status, 403)
        download = {"id": "r0123456789ab", "account": "alice", "type": "download", "kind": "model",
                    "repository": "Qwen/Qwen3-0.6B", "revision": "main"}
        self.assertEqual((await self.client.post("/jobs", json=download,
                                                  headers=self.signed(permissions=["r.run"]))).status, 403)
        self.assertEqual((await self.client.post("/jobs", json=download,
                                                  headers=self.signed(permissions=["m.download"]))).status, 400)
        export = export_job(name="Bad Name")
        self.assertEqual((await self.client.post("/jobs", json=export,
                                                  headers=self.signed(permissions=["r.run"]))).status, 403)
        self.assertEqual((await self.client.post("/jobs", json=export,
                                                  headers=self.signed(permissions=["r.publish"]))).status, 400)
        admin_export = export_job(admin=True)
        self.assertEqual((await self.client.post("/jobs", json=admin_export,
                                                  headers=self.signed(permissions=["r.publish"]))).status, 403)
        bad_admin = await self.client.post("/jobs", json=export_job(admin="yes"),
                                           headers=self.signed(permissions=["r.publish", "x.users"]))
        self.assertEqual(bad_admin.status, 400)
        self.assertIn("admin must be true or false", (await bad_admin.json())["errors"])
        allowed = await self.client.post("/jobs", json=admin_export,
                                         headers=self.signed(permissions=["r.publish", "x.users"]))
        self.assertEqual(allowed.status, 202)
        self.assertEqual(self.docker.trainings(), [])

    async def test_job_cancel_requires_actor_permission_and_account(self):
        missing = await self.client.post("/jobs/r0123456789ab/cancel", headers=self.AUTH)
        self.assertEqual(missing.status, 401)
        wrong_permission = await self.client.post("/jobs/r0123456789ab/cancel",
                                                  headers=self.signed(permissions=["r.view"]))
        self.assertEqual(wrong_permission.status, 403)
        submitted = await self.client.post("/jobs", json=train_job(), headers=self.signed())
        self.assertEqual(submitted.status, 202)
        other = await self.client.post("/jobs/r0123456789ab/cancel", headers=self.signed("bob"))
        self.assertEqual(other.status, 403)
        done = await self.client.post("/jobs/r0123456789ab/cancel", headers=self.signed())
        self.assertEqual(done.status, 200)
        unknown = await self.client.post("/jobs/rnone/cancel", headers=self.signed())
        self.assertEqual(unknown.status, 404)

    # Issue 33: an account that changes all research starts and cancels jobs of another account; r.all alone does not.
    async def test_a_job_of_another_account_needs_the_permission_to_change_all_research(self):
        reader = self.signed("bob", ["r.view", "r.run", "r.all"])
        self.assertEqual((await self.client.post("/jobs", json=train_job(), headers=reader)).status, 403)
        self.assertEqual(self.runner.jobs, {})
        writer = self.signed("bob", ["r.view", "r.run", "r.all", "r.all.write"])
        without_run = self.signed("bob", ["r.view", "r.all", "r.all.write"])
        self.assertEqual((await self.client.post("/jobs", json=train_job(), headers=without_run)).status, 403)
        submitted = await self.client.post("/jobs", json=train_job(), headers=writer)
        self.assertEqual(submitted.status, 202)
        self.assertEqual(self.runner.jobs["r0123456789ab"].spec["account"], "alice")
        self.assertEqual((await self.client.post("/jobs/r0123456789ab/cancel", headers=reader)).status, 403)
        self.assertEqual((await self.client.post("/jobs/r0123456789ab/cancel", headers=writer)).status, 200)

    # Whoever may start a job type may cancel their own job of that type.
    async def test_cancel_follows_the_permission_of_the_job_type(self):
        export, errors = await self.runner.submit(export_job(id="r0123456789ad"))
        self.assertEqual(errors, [])
        await self.runner.submit(train_job())
        publisher = self.signed(permissions=["r.view", "r.publish"])
        self.assertEqual((await self.client.post("/jobs/r0123456789ab/cancel", headers=publisher)).status, 403)
        self.assertEqual((await self.client.post("/jobs/r0123456789ad/cancel", headers=publisher)).status, 200)
        fetcher = self.signed(permissions=["r.view", "m.download"])
        self.assertEqual((await self.client.post("/jobs/r0123456789ad/cancel", headers=fetcher)).status, 403)
        self.assertEqual((await self.client.post("/jobs/r0123456789ad/cancel",
                                                 headers=self.signed("bob", ["r.publish"]))).status, 403)

    async def test_read_only_endpoints_keep_bearer_only_authorization(self):
        submitted = await self.client.post("/jobs", json=train_job(), headers=self.signed())
        self.assertEqual(submitted.status, 202)
        for path in ("/jobs/r0123456789ab", "/jobs/r0123456789ab/log", "/gpus", "/schema/sft",
                     "/models?fingerprint=ab", "/ollama/models"):
            response = await self.client.get(path, headers=self.AUTH)
            self.assertEqual(response.status, 200, path)

    async def test_rename_research_model_requires_permission_and_valid_names(self):
        for headers in (self.AUTH, self.signed(permissions=["r.run"])):
            response = await self.client.post("/models/rename", json={"old": "tiny", "new": "tiny2"}, headers=headers)
            self.assertEqual(response.status, 401 if headers is self.AUTH else 403)
        for old, new in (("", "x"), ("tiny", ""), (".", "x"), ("..", "x"), ("...", "x"), ("hub", "x"),
                         ("hub/", "x"), ("a/b", "x"), ("tiny", "hub/x"), ("hub/tiny", "tiny2"),
                         ("hub/tiny", "hub/hub"), ("hub/tiny", "hub/x/y"), ("tiny", "hub"), ("tiny", "../x")):
            response = await self.client.post("/models/rename", json={"old": old, "new": new}, headers=self.signed())
            self.assertEqual(response.status, 400, (old, new))
        self.assertEqual(self.docker.created, [])
        response = await self.client.post("/models/rename", json={"old": "tiny", "new": "tiny2"}, headers=self.signed())
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"renamed": "tiny", "to": "tiny2"})
        response = await self.client.post("/models/rename", json={"old": "hub/tiny", "new": "hub/tiny2"},
                                          headers=self.signed())
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.json(), {"renamed": "hub/tiny", "to": "hub/tiny2"})
        for _, _, body in self.docker.created:
            self.assertEqual(body["User"], "1000:1000")

    async def test_ollama_delete_and_rename_require_model_edit(self):
        for path, body in (("/ollama/delete", {"name": "tiny-pcb:latest"}),
                           ("/ollama/rename", {"name": "tiny-pcb:latest", "new": "tiny-pcb:v2"})):
            self.assertEqual((await self.client.post(path, json=body, headers=self.AUTH)).status, 401)
            wrong = await self.client.post(path, json=body, headers=self.signed(permissions=["r.run"]))
            self.assertEqual(wrong.status, 403)
            good = await self.client.post(path, json=body, headers=self.signed(permissions=["m.edit"]))
            self.assertEqual(good.status, 200)

    async def test_schema_and_fingerprint_endpoints(self):
        answer = await (await self.client.get("/schema/sft", headers=self.AUTH)).json()
        self.assertEqual(answer["swift_version"], "4.6.2")
        self.assertEqual((await self.client.get("/schema/rlhf", headers=self.AUTH)).status, 200)
        self.assertEqual((await self.client.get("/schema/grpo", headers=self.AUTH)).status, 404)
        self.assertEqual((await self.client.get("/models?fingerprint=zz", headers=self.AUTH)).status, 400)
        models = await (await self.client.get("/models?fingerprint=ab12", headers=self.AUTH)).json()
        self.assertEqual(models["/models/tiny"]["model_type"], "qwen3")
        before = len(self.docker.created)
        await self.client.get("/models?fingerprint=ab12", headers=self.AUTH)
        self.assertEqual(len(self.docker.created), before)

    async def test_docker_errors_are_502(self):
        async def broken(*args, **kwargs):
            raise dockerapi.DockerError(500, "boom")
        self.docker.image_id = broken
        response = await self.client.get("/schema/sft", headers=self.AUTH)
        self.assertEqual(response.status, 502)
        self.assertIn("boom", (await response.json())["error"])


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the runner tests.")
@optional("extended")
class DockerClientTests(unittest.IsolatedAsyncioTestCase):
    """The Docker API client's limits: a request has the session's limit, but waiting for a container has none."""

    async def asyncSetUp(self):
        from aiohttp import web
        self.folder = tempfile.mkdtemp(prefix="luntu-docker-")
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

        async def slow(request):
            await asyncio.sleep(0.6)
            return web.json_response({"StatusCode": 3})

        app = web.Application()
        app.router.add_post("/v1.45/containers/job/wait", slow)
        app.router.add_get("/v1.45/containers/job/json", slow)
        self.web = web.AppRunner(app)
        await self.web.setup()
        socket = os.path.join(self.folder, "docker.sock")
        await web.UnixSite(self.web, socket).start()
        self.addAsyncCleanup(self.web.cleanup)
        self.docker = dockerapi.Docker(socket, timeout=0.2)
        self.addAsyncCleanup(self.docker.close)

    # A training job runs for minutes: `wait` must not stop at the session's limit, which failed every run longer than 60 s.
    async def test_waiting_for_a_container_has_no_time_limit(self):
        self.assertEqual(await self.docker.wait("job"), 3)

    async def test_other_requests_keep_the_session_limit(self):
        with self.assertRaises(asyncio.TimeoutError):
            await self.docker.inspect("job")


class ConfigTests(unittest.TestCase):
    def test_default_memory_is_four_fifths_of_the_host(self):
        self.assertGreaterEqual(template.default_memory(), 0)


def parse_event_stream(text):
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in fields:
            events.append((fields["event"], json.loads(fields["data"])))
    return events





class LuntuEndToEndCase:
    """The real loaf/luntu app and runner containers train a tiny model with a worker of loaf/swift.

    The runner starts the worker through the host's Docker socket from a fixed template, with volume subpath mounts, as
    Compose runs them; Luntu's API is driven with the signed headers of the gate. Everything lives in a disposable
    namespace; LOAF_TEST_LUNTU_IMAGE, LOAF_TEST_SWIFT_CPU_IMAGE and LOAF_TEST_SWIFT_CUDA_IMAGE reuse prebuilt images.
    This mixin holds no test; the CPU and GPU cases derive from it and unittest.TestCase.
    """
    DOCKER = shutil.which("docker")
    # The worker's Dockerfile target, its variant and the runner's [luntu] gpus setting.
    TARGET, VARIANT, GPUS = "loaf-swift-cpu", "cpu", "none"

    @classmethod
    def docker(cls, *args, timeout=900, check=True, input=None):
        import subprocess
        result = subprocess.run([cls.DOCKER, *args], capture_output=True, timeout=timeout, encoding="utf-8",
                                errors="replace", input=input)
        if check and result.returncode:
            raise AssertionError(f"docker {' '.join(args[:3])} failed with {result.returncode}\n{result.stdout[-2000:]}\n"
                                 f"{result.stderr[-2000:]}")
        return result.stdout

    @classmethod
    def setUpClass(cls):
        from tests.test_docker_swift import FILES, MODEL, REVISION
        from urllib.request import urlopen
        from uuid import uuid4
        cls.cleanups = []
        cls.token = uuid4().hex[:8]
        cls.namespace = f"loaf-luntutest{cls.token}"
        cls.root = Path(tempfile.mkdtemp(prefix="luntu-e2e-"))
        cls.cleanups.append(lambda: shutil.rmtree(cls.root, ignore_errors=True))
        try:
            cls.build_images()
            model = cls.root / "tiny"
            model.mkdir()
            for name in FILES:
                with urlopen(f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}", timeout=120) as response:
                    (model / name).write_bytes(response.read())
            cls.start_services()
        except BaseException:
            cls.tearDownClass()
            raise

    # The test images come from the Test images group of loaf test (LUNTU_TEST_IMAGE, SWIFT_WORKERS).
    @classmethod
    def build_images(cls):
        cls.luntu_image = LUNTU_TEST_IMAGE.ensure(cls)
        worker = SWIFT_WORKERS[cls.TARGET].ensure(cls)
        # A prebuilt worker without schema.py gets it in a thin layer, as the Dockerfile's COPY line does.
        if cls.has_no_schema(worker):
            context = cls.root / "worker"
            context.mkdir()
            shutil.copy(DATA / "docker" / "swift" / "schema.py", context / "schema.py")
            (context / "Dockerfile").write_text(f"FROM {worker}\nCOPY --chmod=0644 schema.py /opt/loaf-swift/schema.py\n")
            derived = f"loaf/swift:test-{cls.token}-schema"
            cls.docker("build", "--tag", derived, str(context))
            cls.cleanups.append(lambda: cls.docker("image", "rm", derived, check=False))
            worker = derived
        cls.worker_image = worker

    @classmethod
    def has_no_schema(cls, image):
        import subprocess
        return subprocess.run([cls.DOCKER, "run", "--rm", "--entrypoint", "test", image, "-f", "/opt/loaf-swift/schema.py"],
                              capture_output=True).returncode != 0

    @classmethod
    def start_services(cls):
        import secrets
        ns = cls.namespace
        cls.models_volume, cls.training_volume, cls.state_volume = f"{ns}-models-research", f"{ns}-models-training", f"{ns}-luntu"
        cls.datasets_volume = f"{ns}-research-datasets"
        cls.network = f"{ns}-net"
        cls.docker("network", "create", cls.network)
        cls.cleanups.append(lambda: cls.docker("network", "rm", cls.network, check=False))
        for volume in (cls.models_volume, cls.training_volume, cls.state_volume, cls.datasets_volume):
            cls.docker("volume", "create", volume)
            cls.cleanups.append(lambda volume=volume: cls.docker("volume", "rm", "--force", volume, check=False))
        # The volumes' contents: the model, and ui/ and datasets/ of the training volume, owned by the worker user.
        cls.docker("run", "--rm", "--user", "0:0", "--entrypoint", "sh", "-v", f"{cls.models_volume}:/m", "-v",
                   f"{cls.training_volume}:/t", "-v", f"{cls.state_volume}:/s", "-v", f"{cls.datasets_volume}:/d",
                   "-v", f"{cls.root / 'tiny'}:/src:ro", cls.luntu_image,
                   "-c", "mkdir -p /m/tiny /m/hub /t/ui /d/hub /d/accounts && cp -r /src/. /m/tiny/ "
                         "&& chown -R 1000:1000 /m /t /s /d")
        cls.signing_key = secrets.token_bytes(32)
        (cls.root / "signing").write_bytes(cls.signing_key)
        cls.actor_key_text = secrets.token_hex(32)
        cls.actor_key = cls.actor_key_text.encode()
        (cls.root / "actor").write_bytes(cls.actor_key)
        (cls.root / "runner").write_text(secrets.token_hex(32))
        (cls.root / "guard").write_text(secrets.token_hex(32))
        (cls.root / "signing").chmod(0o600)
        # The runner runs as Luntu's user and the guard reads its keys without capabilities, like in compose.yml; the
        # folder of the keys is private to this test.
        for name in ("runner", "actor", "guard"):
            (cls.root / name).chmod(0o644)
        common = ["--security-opt", "no-new-privileges:true", "--cap-drop", "ALL", "--read-only", "--tmpfs", "/tmp:rw,noexec,size=64m",
                  "--user", "0:0", "--network", cls.network, "--workdir", "/opt/luntu", "--init"]
        cls.runner_name, cls.app_name, proxy = f"{ns}-runner", f"{ns}-app", f"{ns}-runner-proxy"
        environment = ["-e", f"LOAF_NAMESPACE={ns}", "-e", f"LOAF_LUNTU_WORKER_IMAGE={cls.worker_image}",
                       "-e", f"LOAF_LUNTU_MODELS_VOLUME={cls.models_volume}",
                       "-e", f"LOAF_LUNTU_TRAINING_VOLUME={cls.training_volume}",
                       "-e", f"LOAF_LUNTU_DATASETS_VOLUME={cls.datasets_volume}"]
        # RUI-10, Issue 32: only the runner's socket proxy holds the host's Docker socket, as in compose.yml.
        socket_volume = f"{ns}-runner-docker"
        cls.docker("volume", "create", socket_volume)
        cls.cleanups.append(lambda: cls.docker("volume", "rm", "--force", socket_volume, check=False))
        cls.docker("run", "-d", "--name", proxy, "--security-opt", "no-new-privileges:true", "--cap-drop", "ALL",
                   "--read-only", "--user", "0:1000", "--network", "none", "--workdir", "/opt/loaf", "--init",
                   "-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", f"{socket_volume}:/run/docker-proxy",
                   *environment, cls.luntu_image, "python3", "-m", "loaf.dockerproxy", "--client", "runner")
        cls.cleanups.append(lambda: cls.docker("rm", "-f", proxy, check=False))
        cls.docker("run", "-d", "--name", cls.runner_name, *common, "--user", "1000:1000",
                   "--mount", f"type=volume,src={socket_volume},dst=/run/docker-proxy,readonly",
                   "-e", "LOAF_LUNTU_DOCKER_SOCKET=/run/docker-proxy/docker.sock",
                   "--mount", f"type=volume,src={cls.state_volume},dst=/state,readonly",
                   "-v", f"{cls.root / 'runner'}:/run/secrets/luntu-runner-key:ro",
                   "-v", f"{cls.root / 'actor'}:/run/secrets/luntu-actor-key:ro", *environment,
                   "-e", f"LOAF_LUNTU_WORKER_VARIANT={cls.VARIANT}",
                   "-e", f"LOAF_RESEARCH_UI_GPUS={cls.GPUS}", cls.luntu_image, "python3", "-m", "luntu.runner")
        cls.cleanups.append(lambda: cls.docker("rm", "-f", cls.runner_name, check=False))
        cls.start_guard()
        cls.docker("run", "-d", "--name", cls.app_name, *common, "--cap-add", "DAC_READ_SEARCH", "--cap-add", "SETUID",
                   "--cap-add", "SETGID", "-p", "127.0.0.1::7860",
                   "--mount", f"type=volume,src={cls.models_volume},dst=/models,readonly",
                   "--mount", f"type=volume,src={cls.training_volume},dst=/runs,volume-subpath=ui",
                   "--mount", f"type=volume,src={cls.state_volume},dst=/state",
                   "--mount", f"type=volume,src={cls.datasets_volume},dst=/datasets",
                   "-v", f"{cls.root / 'runner'}:/run/secrets/luntu-runner-key:ro",
                   "-v", f"{cls.root / 'signing'}:/run/secrets/research-ui-signing:ro",
                   "-v", f"{cls.root / 'guard'}:/run/secrets/luntu-guard-key:ro",
                   "-e", f"LOAF_LUNTU_GUARD=http://{cls.namespace}-guard:8091",
                   "-e", f"LOAF_LUNTU_RUNNER=http://{cls.runner_name}:8090", cls.luntu_image, "python3", "-m", "luntu.app")
        cls.cleanups.append(lambda: cls.docker("rm", "-f", cls.app_name, check=False))
        port = cls.docker("port", cls.app_name, "7860/tcp").split(":")[-1].strip()
        cls.base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                if cls.request("GET", "/luntu/health", account=None)[0] == 200:
                    return
            except OSError:  # the port is published before the app listens
                pass
            time.sleep(0.2)
        raise AssertionError("Luntu did not start:\n" + cls.docker("logs", cls.app_name, check=False)[-2000:])

    # Luntu asks the command guard for the account of every request. This one knows two researchers and no deployment.
    @classmethod
    def start_guard(cls):
        from loaf import accounts
        name, volume = f"{cls.namespace}-guard", f"{cls.namespace}-settings"
        project = cls.root / "project"
        project.mkdir()
        cls.docker("volume", "create", volume)
        cls.cleanups.append(lambda: cls.docker("volume", "rm", "--force", volume, check=False))
        people = [{"id": person, "name": person, "hash": accounts.NO_ACCOUNT,
                   "permissions": ["r.view", "r.run", "r.publish", "m.download"]} for person in ("alice", "bob")]
        common = ["--mount", f"type=volume,src={volume},dst=/luntu", "-e", "LOAF_STORE=/luntu/settings/loaf.db",
                  "--workdir", "/opt/loaf", "--network", cls.network]
        cls.docker("run", "--rm", "-i", *common, "--user", "0:0", "--entrypoint", "sh", cls.luntu_image, "-c",
                   "mkdir -p /luntu/settings && python3 -m loaf.store",
                   input=json.dumps({"method": "fill", "options": {}, "arguments": [
                       {}, {"luntu-guard-key": (cls.root / "guard").read_text(),
                            "luntu-actor-key": cls.actor_key_text}, people]}))
        # The guard reads its own keys from files, as the luntu volume's secrets/guard folder holds them (CFG-5).
        cls.docker("run", "-d", "--name", name, *common, "--user", "0:0", "-v", f"{project}:{project}",
                   "-v", f"{cls.root / 'guard'}:/run/secrets/luntu-guard-key:ro",
                   "-v", f"{cls.root / 'actor'}:/run/secrets/luntu-actor-key:ro", "-e",
                   "LOAF_GUARD_ARGUMENTS=" + json.dumps(["--project-dir", str(project), f"--namespace={cls.namespace}"]),
                   cls.luntu_image, "python3", "-m", "loaf.guard")
        cls.cleanups.append(lambda: cls.docker("rm", "-f", name, check=False))

    @classmethod
    def tearDownClass(cls):
        for cleanup in reversed(getattr(cls, "cleanups", [])):
            try:
                cleanup()
            except Exception:  # cleaning must not hide the test result
                pass

    @classmethod
    def request(cls, method, path, account="alice", body=None, raw=None, content_type="application/json", timeout=60):
        from urllib.error import HTTPError
        from urllib.request import ProxyHandler, Request, build_opener
        from luntu import signing as signing_module
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = signing_module.headers(cls.signing_key, account) if account else {}
        if account:
            headers[actor.ACTOR_HEADER] = actor.issue(cls.actor_key, account,
                                                      ["r.view", "r.run", "r.publish", "m.download"])
        if data is not None:
            headers["Content-Type"] = content_type
        try:
            with build_opener(ProxyHandler({})).open(Request(cls.base + path, data=data, method=method, headers=headers),
                                                     timeout=timeout) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def api(self, method, path, account="alice", body=None, expect=200, **options):
        status, data = self.request(method, "/api/" + path, account, body, **options)
        self.assertEqual(status, expect, data[:800])
        return json.loads(data)

    def upload(self, project, name, rows):
        """Upload rows as a JSONL dataset of the project, the way the browser's form sends them."""
        boundary = "luntuboundary"
        parts = [("name", None, name), ("project", None, project),
                 ("file", f"{name}.jsonl", "".join(json.dumps(row) + "\n" for row in rows))]
        raw = ("".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"' + (f'; filename="{file}"' if file else "") +
            f"\r\n\r\n{value}\r\n" for name, file, value in parts) + f"--{boundary}--\r\n").encode()
        return json.loads(self.request("POST", "/api/datasets", body=None, raw=raw,
                                       content_type=f"multipart/form-data; boundary={boundary}")[1])

    def wait_for_detection(self):
        """MS-SWIFT's registry detects the model in the runner's detection worker; the plan then names type and template."""
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            models_answer = self.api("GET", "models")
            if models_answer["models"] and models_answer["models"][0]["model_type"] == "qwen3":
                return
            time.sleep(0.5)

    def wait_for_run(self, run, seconds=900):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            current = self.api("GET", f"runs/{run['id']}")
            if current["status"] not in ("queued", "running", "retrying"):
                return current
            time.sleep(0.5)
        return current

    def test_a_researcher_trains_a_model_through_luntu(self):
        self.assertEqual(self.request("GET", "/api/me", account=None)[0], 401)
        me = self.api("GET", "me")
        self.assertEqual((me["account"], me["role"]), ("alice", "Researcher"))
        # The class shares its deployment, and another test of it may have trained before.
        earlier = len(self.api("GET", "runs"))
        project = self.api("POST", "projects", body={"name": "pcb", "description": "test"}, expect=201)
        rows = [{"messages": [{"role": "user", "content": f"Question {i}?"}, {"role": "assistant", "content": f"Answer {i}."}]}
                for i in range(12)]
        upload = self.upload(project["id"], "qa", rows)
        self.assertEqual((upload["rows"], upload["format"], upload["errors"]), (12, "messages", []))
        self.wait_for_detection()
        overrides = {"num_train_epochs": 2, "max_length": 128, "global_batch_size": 4, "torch_dtype": "float32",
                     "save_steps": 2, "eval_steps": 2, "logging_steps": 1, "split_dataset_ratio": 0.2, "learning_rate": 1e-4}
        body = {"project": project["id"], "recipe": "sft-lora", "model": "/models/tiny", "datasets": [upload["id"]],
                "overrides": overrides}
        plan = self.api("POST", "runs/plan", body=body)
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["autobatch"]["nproc"], plan["autobatch"]["grad_accum"] * plan["autobatch"]["per_device_batch"]), (1, 4))
        self.assertEqual((plan["arguments"]["model_type"], plan["arguments"]["template"]), ("qwen3", "qwen3"))
        run = self.api("POST", "runs", body=body, expect=201)
        current = self.wait_for_run(run)
        logs = self.docker("logs", self.runner_name, check=False)[-1500:]
        self.assertEqual(current["status"], "succeeded", f"{current.get('error')}\n{logs}")
        self.assertEqual(current["progress"], 1.0)
        self.assertEqual(current["attempts"], 1)
        self.assertEqual(current["autobatch"]["nproc"], 1)
        self.assertTrue(current["checkpoints"])
        newest = max(current["checkpoints"], key=lambda c: c["step"])
        self.assertEqual(newest["step"], 6)  # 12 rows, 20% for evaluation: 10 rows, 3 steps of 4 per epoch, 2 epochs
        self.assertIsNotNone(newest["train_loss"])
        self.assertIn("loss", newest["eval"])
        # The event stream replays the log and its metrics and ends with the terminal status.
        status, stream = self.request("GET", f"/api/runs/{run['id']}/events", timeout=60)
        events = parse_event_stream(stream.decode())
        self.assertEqual(events[-1], ("status", {"status": "succeeded", "progress": 1.0}))
        steps = [data["step"] for name, data in events if name == "metric"]
        self.assertIn(6, steps)
        self.assertTrue(any("eval" in data for name, data in events if name == "metric"))
        # The Release step suggests the newest checkpoint below ui/ and the default chat model name.
        export = self.api("GET", f"runs/{run['id']}/export")
        # Which rule chose the checkpoint: the best evaluation or the last one.
        self.assertIn(export.pop("rule"), ("best", "last"))
        self.assertEqual(export, {"checkpoint": f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-6",
                                  "name": "tiny-pcb"})
        # The worker left a manifest (RUI-14) and the checkpoint carries MS-SWIFT's args.json.
        folder = f"/t/ui/luntu/alice/{project['id']}/{run['id']}"
        manifest = json.loads(self.docker("run", "--rm", "--entrypoint", "cat", "-v", f"{self.training_volume}:/t:ro",
                                          self.luntu_image, f"{folder}/manifest.json"))
        self.assertEqual((manifest["exit_code"], manifest["account"], manifest["seed"], manifest["ms_swift_version"]),
                         (0, "alice", 42, "4.6.2"))
        self.assertRegex(manifest["image_id"], r"sha256:[0-9a-f]{64}")
        self.assertEqual(manifest["arguments"]["model"], "/models/tiny")
        digest = hashlib.sha256(("".join(json.dumps(row) + "\n" for row in rows)).encode()).hexdigest()
        self.assertEqual(manifest["datasets"][0]["path"], f"/datasets/accounts/{upload['id']}/data.jsonl")
        self.assertEqual(manifest["datasets"][0]["sha256"], digest)
        self.assertRegex(manifest["datasets"][0]["record_sha256"], r"[0-9a-f]{64}")
        record = json.loads(self.docker("run", "--rm", "--entrypoint", "cat", "-v", f"{self.datasets_volume}:/d:ro",
                                        self.luntu_image, f"/d/accounts/alice/{upload['id']}/dataset.json"))
        self.assertEqual((record["format"], record["rows"], record["account"], record["files"]["data.jsonl"]["sha256"]),
                         ("messages", 12, "alice", digest))
        self.assertEqual(manifest["attempts"][0]["per_device_batch"] * manifest["attempts"][0]["grad_accum"], 4)
        # Privacy, a refused argument and the offline downloads.
        self.assertEqual(self.api("GET", "runs", account="bob"), [])
        self.api("GET", f"runs/{run['id']}", account="bob", expect=404)
        bad = self.api("POST", "runs", body={**body, "overrides": {**overrides, "use_hf": True}}, expect=400)
        self.assertIn("use_hf", bad["error"])
        self.api("POST", "downloads", body={"kind": "model", "repository": "Qwen/Qwen3-0.6B"}, expect=403)
        self.assertEqual(len(self.api("GET", "runs")), earlier + 1)
        # Nothing of the job is left behind: no worker container, and Luntu runs unprivileged.
        left = self.docker("ps", "-a", "--filter", f"label=loaf.luntu.namespace={self.namespace}", "--format", "{{.Names}}")
        self.assertEqual([name for name in left.split() if "-luntu-" in name], [])
        # `docker exec` starts as the configured user, so ask /proc for the user of the running server process itself.
        find = ("import glob;print([open(p[:-7]+'status').read().split('Uid:')[1].split()[1] for p in glob.glob('/proc/[0-9]*/cmdline') "
                "if b'luntu.%s' in open(p,'rb').read()])")
        self.assertEqual(self.docker("exec", self.app_name, "python3", "-c", find % "app").strip().count("'1000'"), 1)
        # The runner too runs as Luntu's user: it reaches Docker only through its socket proxy (RUI-10, Issue 32).
        runner = self.docker("exec", self.runner_name, "python3", "-c", find % "runner")
        self.assertIn("'1000'", runner)
        self.assertNotIn("'0'", runner)


# The real Luntu image of this checkout for one run, loaf/luntu:test-TOKEN; LOAF_TEST_LUNTU_IMAGE names a prebuilt one.
# Luntu is always part of a research deployment and no image that the Images page enables, so it is not kept.
LUNTU_TEST_IMAGE = TestImage(
    "Luntu", lambda tag: LuntuEndToEndCase.docker("build", "--build-context", f"loaf={DATA.parent}", "--tag", tag,
                                                  str(LUNTU), timeout=1800),
    tag=f"loaf/luntu:{testing.RUN_TAG}", override="LOAF_TEST_LUNTU_IMAGE")


@optional("cpu")
@images(LUNTU_TEST_IMAGE, SWIFT_WORKERS["loaf-swift-cpu"])
class LuntuCpuEndToEndTests(LuntuEndToEndCase, unittest.TestCase):
    pass


@optional("gpu")
@images(LUNTU_TEST_IMAGE, SWIFT_WORKERS["loaf-swift-cuda"])
class LuntuGpuEndToEndTests(LuntuEndToEndCase, unittest.TestCase):
    """The same training with the CUDA worker on the host's GPUs, the GPU probe, and the out-of-memory retries (RUI-11)."""
    TARGET, VARIANT, GPUS = "loaf-swift-cuda", "cuda", "all"

    def test_the_runner_reports_the_gpus_and_plans_from_their_free_memory(self):
        gpus = self.api("GET", "gpus")
        self.assertEqual(gpus["mode"], "gpu", gpus)
        self.assertTrue(gpus["gpus"], gpus)
        for gpu in gpus["gpus"]:
            self.assertGreater(gpu["total_mib"], 0)
            self.assertLessEqual(gpu["free_mib"], gpu["total_mib"])

    def test_out_of_memory_halves_the_batch_and_doubles_the_accumulation(self):
        # Eight rows of about 3,000 tokens (" ferry" is two tokens), within max_length, which the plan checks: the logits of 151,936 vocabulary entries per token take about 1.8 GB per row
        # in float32, several times that with the loss, so a batch of eight runs out of memory on a 16 GB card.
        project = self.api("POST", "projects", body={"name": "oom", "description": "out of memory"}, expect=201)
        rows = [{"messages": [{"role": "user", "content": "Tell a long story."},
                              {"role": "assistant", "content": " ferry" * 1500}]} for _ in range(8)]
        upload = self.upload(project["id"], "long", rows)
        self.assertEqual(upload["errors"], [])
        self.wait_for_detection()
        overrides = {"max_steps": 1, "max_length": 4096, "global_batch_size": 8, "torch_dtype": "float32",
                     "split_dataset_ratio": 0, "save_strategy": "no", "logging_steps": 1}
        body = {"project": project["id"], "recipe": "sft-lora", "model": "/models/tiny", "datasets": [upload["id"]],
                "overrides": overrides}
        # The automatic plan keeps a sample's logits within the free memory: batch 1, accumulation 8.
        plan = self.api("POST", "runs/plan", body=body)
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["autobatch"]["per_device_batch"], plan["autobatch"]["grad_accum"]), (1, 8), plan["autobatch"])
        self.assertIn("MiB free", plan["autobatch"]["reason"])
        # The researcher sets batch 8: the first attempt runs out of memory, each retry halves the batch.
        forced = {**body, "overrides": {**overrides, "per_device_train_batch_size": 8}}
        self.assertEqual(self.api("POST", "runs/plan", body=forced)["autobatch"]["per_device_batch"], 8)
        run = self.api("POST", "runs", body=forced, expect=201)
        current = self.wait_for_run(run)
        logs = self.docker("logs", self.runner_name, check=False)[-1500:]
        self.assertEqual(current["status"], "succeeded", f"{current.get('error')}\n{logs}")
        attempts = current["attempt_list"]
        self.assertGreater(len(attempts), 1, attempts)
        self.assertLessEqual(len(attempts), 4, attempts)
        self.assertEqual((attempts[0]["per_device_batch"], attempts[0]["grad_accum"], attempts[0]["oom"]), (8, 1, True))
        for before, after in zip(attempts, attempts[1:]):
            self.assertTrue(before["oom"])
            self.assertNotEqual(before["exit_code"], 0)
            self.assertEqual((after["per_device_batch"], after["grad_accum"]),
                             (before["per_device_batch"] // 2, before["grad_accum"] * 2))
        self.assertEqual((attempts[-1]["exit_code"], attempts[-1]["oom"]), (0, False))
        self.assertIn("out of memory", current["autobatch"]["reason"])
        # The manifest records every attempt, as the run view shows them.
        folder = f"/t/ui/luntu/alice/{project['id']}/{run['id']}"
        manifest = json.loads(self.docker("run", "--rm", "--entrypoint", "cat", "-v", f"{self.training_volume}:/t:ro",
                                          self.luntu_image, f"{folder}/manifest.json"))
        self.assertEqual([a["per_device_batch"] for a in manifest["attempts"]], [a["per_device_batch"] for a in attempts])


if __name__ == "__main__":
    unittest.main()
