# tests/test_luntu_autobatch.py - Luntu's automatic batch size, accumulation and process count (RUI-11), and MS-SWIFT's log metrics.
"""Pure tests of luntu.autobatch and luntu.metrics: simulated GPU readings, no Docker and no aiohttp."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

from tests import DATA

sys.path.insert(0, str(DATA / "docker" / "luntu"))
from luntu import autobatch, metrics, recipes  # noqa: E402

# A 7B-class model: 32 layers of 4096 wide, 14336 intermediate, 128k vocabulary, bfloat16 weights.
SEVEN_B = autobatch.ModelInfo(params=7_000_000_000, hidden_size=4096, layers=32, vocab_size=128256,
                              intermediate_size=14336, dtype="bfloat16")
TINY = autobatch.ModelInfo(params=1_200_000, hidden_size=64, layers=2, vocab_size=1000, intermediate_size=128,
                           dtype="float32")


def gpus(*free_gib):
    return [{"index": index, "name": "test", "total_mib": gib * 1024, "free_mib": gib * 1024}
            for index, gib in enumerate(free_gib)]


def plan(info=SEVEN_B, *, method="lora", free=(80,), global_batch=16, max_length=2048, **options):
    return autobatch.plan(info, method=method, dtype="bfloat16", max_length=max_length, checkpointing=True,
                          global_batch=global_batch, gpus=gpus(*free), **options)


class PlanTests(unittest.TestCase):
    # The recipe's global batch size survives every split into processes, per-device batch and accumulation.
    def test_the_global_batch_is_kept(self):
        for free in ((80,), (24,), (40, 40), (80, 80, 80), (24, 24, 24, 24)):
            for method in ("lora", "full"):
                result = plan(method=method, free=free)
                self.assertEqual(result["nproc"] * result["per_device_batch"] * result["grad_accum"], 16, (free, method))
                self.assertEqual(result["global_batch"], 16)

    def test_a_bigger_gpu_takes_a_bigger_batch(self):
        small, large = plan(free=(24,)), plan(free=(80,))
        self.assertLessEqual(small["per_device_batch"], large["per_device_batch"])
        self.assertGreater(large["per_device_batch"], 1)
        self.assertTrue(large["fits"])
        self.assertLessEqual(large["estimate_mib"], 80 * 1024 * autobatch.BUDGET)

    def test_full_training_needs_more_memory_than_lora(self):
        self.assertGreater(plan(method="full")["estimate_mib"], plan(method="lora")["estimate_mib"])
        impossible = plan(method="full", free=(24,))
        self.assertFalse(impossible["fits"])
        self.assertEqual(impossible["per_device_batch"], 1)
        self.assertIn("does not fit", impossible["reason"])

    def test_one_process_per_gpu_when_the_batch_divides(self):
        self.assertEqual(plan(free=(80, 80))["nproc"], 2)
        self.assertEqual(plan(free=(80, 80, 80, 80))["nproc"], 4)
        # Three GPUs cannot split 16 evenly: two are used, with the largest free memory.
        three = plan(free=(40, 80, 60))
        self.assertEqual(three["nproc"], 2)
        self.assertEqual(sorted(three["gpus"]), [1, 2])
        self.assertEqual(plan(global_batch=2, free=(80, 80, 80, 80))["nproc"], 2)

    # The GPU with the least free memory among the chosen ones limits the batch.
    def test_the_fullest_chosen_gpu_decides(self):
        result = plan(free=(80, 24))
        self.assertEqual(result["nproc"], 2)
        self.assertLessEqual(result["estimate_mib"], 24 * 1024 * autobatch.BUDGET)

    def test_cpu_mode_without_gpus(self):
        result = autobatch.plan(TINY, method="lora", dtype="float32", max_length=128, checkpointing=True,
                                global_batch=8, gpus=[])
        self.assertEqual((result["nproc"], result["per_device_batch"], result["grad_accum"]), (1, 1, 8))
        self.assertIn("CPU", result["reason"])
        self.assertEqual(result["gpus"], [])

    def test_overrides_win(self):
        both = plan(overrides={"per_device_batch": 2, "grad_accum": 3})
        self.assertEqual((both["per_device_batch"], both["grad_accum"], both["global_batch"]), (2, 3, 6))
        self.assertIn("set by you", both["reason"])
        batch_only = plan(overrides={"per_device_batch": 4})
        self.assertEqual((batch_only["per_device_batch"], batch_only["grad_accum"]), (4, 4))
        accum_only = plan(overrides={"grad_accum": 8})
        self.assertEqual((accum_only["grad_accum"], accum_only["per_device_batch"]), (8, 2))
        forced = plan(free=(80, 80, 80, 80), overrides={"nproc": 1})
        self.assertEqual(forced["nproc"], 1)
        self.assertEqual(forced["gpus"], [0])

    def test_the_estimate_covers_measured_peaks(self):
        # Qwen2.5-0.5B-Instruct, bfloat16, 2048-token samples, gradient checkpointing, on an RTX 4070 Ti SUPER
        # (2026-12-18): the peak GPU memory of swift sft over its idle use, in MiB, per method and per-device batch.
        qwen = autobatch.ModelInfo(params=494_048_912, hidden_size=896, layers=24, vocab_size=151936,
                                   intermediate_size=4864, dtype="bfloat16")
        measured = {("lora", 1): 5160, ("lora", 2): 9064, ("full", 1): 7028, ("full", 2): 11902}
        for (method, batch), peak in measured.items():
            with self.subTest(method=method, batch=batch):
                self.assertGreaterEqual(autobatch.estimate_mib(qwen, method, "bfloat16", 2048, True, batch), peak)
        # 14270 MiB free on the card: LoRA plans batch 2, which ran; full plans batch 1.
        self.assertEqual(plan(qwen, free=(14270 / 1024,))["per_device_batch"], 2)
        self.assertEqual(plan(qwen, method="full", free=(14270 / 1024,))["per_device_batch"], 1)

    def test_the_memory_of_the_recipe_picker_is_where_the_plan_starts_to_fit(self):
        for recipe in recipes.RECIPES:
            defaults = recipe["defaults"]
            for size in recipes.MODEL_SIZES:
                need = recipes.memory(recipe, size)
                with self.subTest(recipe=recipe["id"], size=size):
                    kind = autobatch.profile(recipe["command"], defaults)
                    fits = [autobatch.plan(recipes.example_model(size), method=recipe["method"], dtype="bfloat16",
                                           max_length=defaults["max_length"], checkpointing=True,
                                           global_batch=defaults["global_batch_size"], gpus=[{"index": 0, "free_mib": free}],
                                           lora_rank=defaults.get("lora_rank", 8),
                                           quant_bits=autobatch.quantization_bits(defaults), **kind)["fits"]
                            for free in (need - 2, need)]
                    self.assertEqual(fits, [False, True])
        for command in ("pt", "sft", "dpo"):
            light, lora, full = (recipes.memory(recipes.get(f"{command}-{m}"), 8) for m in ("qlora", "lora", "full"))
            self.assertTrue(light < lora < full, command)

    def test_short_rows_shrink_the_estimate_and_a_manual_batch_is_judged(self):
        full = plan(free=(24,), global_batch=8)
        short = plan(free=(24,), global_batch=8, row_tokens=100)
        self.assertLess(short["estimate_mib"], full["estimate_mib"])
        self.assertGreaterEqual(short["per_device_batch"], full["per_device_batch"])
        # A row longer than max_length is capped, no row length keeps the old estimate.
        self.assertEqual(plan(free=(24,), global_batch=8, row_tokens=10**6)["estimate_mib"], full["estimate_mib"])
        manual = plan(free=(24,), global_batch=64, overrides={"per_device_batch": 64})
        self.assertFalse(manual["fits"])
        self.assertIn("may not fit", manual["reason"])
        self.assertTrue(plan(free=(24,), global_batch=8, overrides={"per_device_batch": 1})["fits"])
        self.assertNotIn("may not fit", plan(free=(24,), global_batch=8, overrides={"per_device_batch": 1})["reason"])
        self.assertFalse(plan(free=(24,), global_batch=64, overrides={"grad_accum": 1})["fits"])

    def test_row_tokens_bound_the_longest_row(self):
        from luntu import datasets
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "d.jsonl"
            path.write_text('{"text": "' + "a" * 288 + '"}\n{"text": "b"}\n\n', encoding="utf-8")
            self.assertEqual(datasets.row_tokens(path), -(-300 // 3) + datasets.TEMPLATE_TOKENS)
            path.write_text("", encoding="utf-8")
            self.assertIsNone(datasets.row_tokens(path))
            self.assertIsNone(datasets.row_tokens(Path(folder) / "missing.jsonl"))

    def test_quantized_base_lowers_static_memory_and_fits_a_larger_batch(self):
        qwen = autobatch.ModelInfo(params=494_048_912, hidden_size=896, layers=24, vocab_size=151936,
                                   intermediate_size=4864, dtype="bfloat16")
        plain = autobatch.estimate_mib(qwen, "lora", "bfloat16", 2048, True, 1, 8)
        quantized = autobatch.estimate_mib(qwen, "lora", "bfloat16", 2048, True, 1, 8, quant_bits=4)
        self.assertLess(quantized, plain)
        self.assertGreaterEqual(quantized, 5160, "the conservative estimate stays above the measured peak")
        self.assertEqual(autobatch.quantization_bits({"quant_method": "bnb", "quant_bits": "4"}), 4)
        self.assertEqual(autobatch.quantization_bits({"quant_method": "bnb", "quant_bits": 8}), 8)
        for arguments in ({"quant_method": "bnb", "quant_bits": "3"}, {"quant_method": "hqq", "quant_bits": "4"},
                          {"quant_method": "bnb", "quant_bits": "float8"}, {}):
            self.assertIsNone(autobatch.quantization_bits(arguments), arguments)

    def test_packing_ignores_the_shortest_row_bound(self):
        short = plan(free=(24,), global_batch=8, row_tokens=100)
        packed = plan(free=(24,), global_batch=8, row_tokens=100, packing=True)
        full = plan(free=(24,), global_batch=8)
        self.assertLess(short["estimate_mib"], packed["estimate_mib"])
        self.assertEqual(packed["estimate_mib"], full["estimate_mib"])
        self.assertIn("packed samples", packed["reason"])

    def test_memory_limits_follow_the_free_memory_of_each_chosen_gpu(self):
        gpus_info = [{"index": 1, "total_mib": 16384, "free_mib": 12288},
                     {"index": 2, "total_mib": 16384, "free_mib": 8192}]
        limits = autobatch.memory_limits(gpus_info, [2, 1])
        self.assertEqual(len(limits), 2)
        self.assertAlmostEqual(limits[0], 12288 * autobatch.BUDGET / 16384, places=3)
        self.assertAlmostEqual(limits[1], 8192 * autobatch.BUDGET / 16384, places=3)
        self.assertTrue(all(0 < value <= 1 for value in limits))
        self.assertEqual(autobatch.memory_limits([], []), [])
        self.assertEqual(autobatch.memory_limits([{"index": 0, "total_mib": 0, "free_mib": 0}], [0]), [0.05])

    def test_unknown_method_is_refused(self):
        with self.assertRaises(ValueError):
            plan(method="qlora")

    def test_every_value_comes_with_a_reason(self):
        reason = plan()["reason"]
        self.assertRegex(reason, r"\d+ x \d+ x \d+ = 16 samples per step")
        self.assertIn("GPU", reason)


# T4, bug 7: preference methods train two sequences per sample; full DPO and KTO hold a frozen reference copy.
class MethodProfileTests(unittest.TestCase):
    def test_profiles(self):
        self.assertEqual(autobatch.profile("sft", {"tuner_type": "full"}), {"pairs": False, "reference": None, "min_global": 1})
        self.assertEqual(autobatch.profile("rlhf", {"rlhf_type": "dpo", "tuner_type": "full"})["reference"], "copy")
        self.assertEqual(autobatch.profile("rlhf", {"rlhf_type": "dpo"})["reference"], "base")
        self.assertEqual(autobatch.profile("rlhf", {"rlhf_type": "kto", "ref_adapters": ["/ckpt/checkpoint-1"]}),
                         {"pairs": True, "reference": "adapter", "min_global": 2})
        for kind in ("orpo", "simpo", "cpo"):
            self.assertEqual(autobatch.profile("rlhf", {"rlhf_type": kind}), {"pairs": True, "reference": None,
                                                                              "min_global": 1}, kind)

    def test_pairs_and_the_reference_cost_memory(self):
        sft = plan(method="full", global_batch=1, overrides={"per_device_batch": 1})
        pairs = plan(method="full", global_batch=1, overrides={"per_device_batch": 1}, pairs=True)
        copy = plan(method="full", global_batch=1, overrides={"per_device_batch": 1}, pairs=True, reference="copy")
        self.assertLess(sft["estimate_mib"], pairs["estimate_mib"])
        self.assertLess(pairs["estimate_mib"], copy["estimate_mib"])
        lora = plan(global_batch=1, overrides={"per_device_batch": 1}, pairs=True, reference="base")
        adapter = plan(global_batch=1, overrides={"per_device_batch": 1}, pairs=True, reference="adapter")
        self.assertLessEqual(lora["estimate_mib"], adapter["estimate_mib"])
        self.assertLess(adapter["estimate_mib"], copy["estimate_mib"])

    def test_kto_below_its_minimum_global_batch_does_not_fit(self):
        refused = plan(global_batch=1, min_global=2)
        self.assertFalse(refused["fits"])
        self.assertEqual(refused["min_global"], 2)
        self.assertTrue(plan(global_batch=2, min_global=2)["fits"])


class OutOfMemoryTests(unittest.TestCase):
    def test_the_log_markers(self):
        self.assertTrue(autobatch.is_oom("RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB"))
        self.assertTrue(autobatch.is_oom("torch.OutOfMemoryError: CUDA error"))
        self.assertFalse(autobatch.is_oom("ValueError: bad dataset"))

    # Each retry halves the per-device batch and doubles the accumulation, three times at most; then the batch is 1.
    def test_the_batch_halves_and_accumulation_doubles(self):
        batch = plan(free=(80,))
        batch.update(per_device_batch=8, grad_accum=2, nproc=1)
        history = [(batch["per_device_batch"], batch["grad_accum"])]
        while (batch := autobatch.after_oom(batch)):
            history.append((batch["per_device_batch"], batch["grad_accum"]))
            self.assertIn("out of memory", batch["reason"])
        self.assertEqual(history, [(8, 2), (4, 4), (2, 8), (1, 16)])
        self.assertEqual(len(history) - 1, autobatch.MAX_OOM_RETRIES)

    def test_an_odd_batch_keeps_the_global_batch(self):
        smaller = autobatch.after_oom({"per_device_batch": 3, "grad_accum": 2, "nproc": 2, "gpus": [0, 1]})
        self.assertEqual((smaller["per_device_batch"], smaller["grad_accum"]), (1, 6))
        self.assertEqual(smaller["global_batch"], 12)

    def test_after_oom_can_name_a_memory_guard_cause(self):
        smaller = autobatch.after_oom({"per_device_batch": 4, "grad_accum": 1, "nproc": 1, "gpus": [0]},
                                      cause="GPU memory guard")
        self.assertIn("GPU memory guard", smaller["reason"])
        self.assertEqual((smaller["per_device_batch"], smaller["grad_accum"]), (2, 2))

    def test_a_batch_of_one_cannot_shrink(self):
        self.assertIsNone(autobatch.after_oom({"per_device_batch": 1, "grad_accum": 16, "nproc": 1}))


class ModelInfoTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="luntu-model-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder, ignore_errors=True))

    def config(self, **extra):
        (self.folder / "config.json").write_text(json.dumps({
            "hidden_size": 64, "num_hidden_layers": 2, "vocab_size": 1000, "intermediate_size": 128,
            "torch_dtype": "bfloat16", **extra}), encoding="utf-8")

    def test_parameters_from_the_safetensors_size(self):
        self.config()
        (self.folder / "model.safetensors").write_bytes(b"\0" * 4000)
        info = autobatch.read_model_info(self.folder)
        self.assertEqual((info.params, info.hidden_size, info.layers, info.dtype), (2000, 64, 2, "bfloat16"))

    def test_parameters_from_the_shape_without_weights(self):
        self.config()
        self.assertEqual(autobatch.read_model_info(self.folder).params, 2 * (4 * 64 * 64 + 3 * 64 * 128) + 1000 * 64)

    def test_the_text_part_of_a_multimodal_config(self):
        (self.folder / "config.json").write_text(json.dumps({"text_config": {
            "hidden_size": 32, "num_hidden_layers": 1, "vocab_size": 100}, "torch_dtype": "float16"}), encoding="utf-8")
        info = autobatch.read_model_info(self.folder)
        self.assertEqual((info.hidden_size, info.dtype, info.intermediate_size), (32, "float16", 128))

    def test_unreadable_models_raise(self):
        with self.assertRaises(ValueError):
            autobatch.read_model_info(self.folder)
        (self.folder / "config.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            autobatch.read_model_info(self.folder)

    def test_the_round_trip_through_a_job(self):
        self.assertEqual(autobatch.ModelInfo.from_dict(SEVEN_B.to_dict()), SEVEN_B)


# What MS-SWIFT 4.6.2 prints, with a progress bar in front of the dict (verified in loaf/swift:rx-cpu).
TRAIN_LINE = ("Train:  12%|█▎        | 1/8 [00:00<00:01,  3.67it/s]{'loss': '11.93', 'grad_norm': '0.1831', "
              "'learning_rate': '9.619e-05', 'token_acc': '0', 'epoch': '0.25', 'global_step/max_steps': '1/8', "
              "'elapsed_time': '0s', 'remaining_time': '2s', 'train_speed(s/it)': '0.274'}")
EVAL_LINE = ("Val:   0%|          | 0/2 [00:00<?, ?it/s]{'eval_loss': '11.93', 'eval_runtime': '0.0657', "
             "'eval_token_acc': '0', 'epoch': '0.5', 'global_step/max_steps': '2/8', 'elapsed_time': '0s'}")


class MetricTests(unittest.TestCase):
    def test_a_training_step(self):
        self.assertEqual(metrics.parse_metric(TRAIN_LINE), {
            "step": 1, "max_steps": 8, "progress": 0.125, "epoch": 0.25, "loss": 11.93, "lr": 9.619e-05,
            "grad_norm": 0.1831, "token_acc": 0.0, "speed": 3.6496})

    def test_the_other_swift_plots_are_metrics(self):
        line = ("{'loss': '1.60', 'grad_norm': '3.1', 'learning_rate': '5.87e-06', 'token_acc': '0.69', 'epoch': '0.52', "
                "'global_step/max_steps': '5/10', 'percentage': '50.00%', 'memory(GiB)': '19.15', 'train_speed(s/it)': '6.25'}")
        self.assertEqual(metrics.parse_metric(line), {
            "step": 5, "max_steps": 10, "progress": 0.5, "epoch": 0.52, "loss": 1.6, "lr": 5.87e-06, "grad_norm": 3.1,
            "token_acc": 0.69, "speed": 0.16, "memory_gib": 19.15})
        self.assertNotIn("speed", metrics.parse_metric(line.replace("'6.25'", "'0.0'")), "no rate before the first step")

    def test_prepare_progress_lines(self):
        line = lambda phase, done, total: json.dumps({"prepare_progress": {"phase": phase, "done": done, "total": total}})
        self.assertEqual(metrics.parse_prepare_progress(line("convert", 50, 100)),
                         {"progress": 0.475, "phase": "convert", "label": "Converting documents",
                          "failed": 0, "failed_percent": 0.0, "failed_total_percent": 0.0})
        failed = json.dumps({"prepare_progress": {"phase": "convert", "done": 10, "total": 20, "failed": 2,
                                                    "failed_percent": 20.0, "failed_total_percent": 10.0}})
        self.assertEqual((metrics.parse_prepare_progress(failed)["failed"], metrics.parse_prepare_progress(failed)["failed_percent"],
                          metrics.parse_prepare_progress(failed)["failed_total_percent"]), (2, 20.0, 10.0))
        self.assertEqual(metrics.parse_prepare_progress(line("write", 1, 1))["progress"], 1.0)
        self.assertEqual(metrics.parse_prepare_progress(line("secrets", 0, 0))["progress"], 0.1)
        self.assertEqual(metrics.parse_prepare_progress(line("convert", 9, 3))["progress"], 0.85)
        self.assertEqual(metrics.prepare_state(["x", line("inventory", 1, 1), "docling: a.pdf", line("clean", 0, 1)])["phase"], "clean")
        self.assertIsNone(metrics.prepare_state(["collected 3 entries"]))

    def test_other_lines_are_no_prepare_progress(self):
        for text in ("", "done", '{"prepare_progress": 3}', '{"prepare_progress": {"phase": "nope"}}',
                     '{"prepare_progress": {"done": 1}}', '{"prepare_progress": {"phase": "convert", "done": "x"', "[]"):
            self.assertIsNone(metrics.parse_prepare_progress(text), text)

    def test_the_reserved_memory_is_a_metric_where_the_log_has_it(self):
        line = TRAIN_LINE.replace("'epoch'", "'memory(GiB)': '20.4', 'epoch'")
        self.assertEqual(metrics.parse_metric(line)["memory_gib"], 20.4)
        self.assertNotIn("memory_gib", metrics.parse_metric(TRAIN_LINE))

    def test_an_evaluation(self):
        metric = metrics.parse_metric(EVAL_LINE)
        self.assertEqual((metric["step"], metric["eval"]["loss"], metric["eval"]["token_acc"]), (2, 11.93, 0.0))
        self.assertNotIn("loss", metric)
        self.assertNotIn("runtime", metric["eval"], "timing counters are no scores")

    def test_other_lines_are_no_metrics(self):
        for line in ("[INFO:swift] model_info: {'a': 1}", "Train:  50%|##| 4/8", "{'global_step/max_steps': 'x/8'}", ""):
            self.assertIsNone(metrics.parse_metric(line), line)

    def test_the_summary_of_a_checkpoint(self):
        state = json.dumps({"global_step": 8, "epoch": 1.0, "log_history": [
            {"loss": 3.0, "epoch": 0.5, "learning_rate": 1e-4, "grad_norm": 2.0, "token_acc": 0.4, "step": 4},
            {"eval_loss": 2.5, "eval_runtime": 0.1, "eval_samples_per_second": 10.0,
             "eval_steps_per_second": 10.0, "step": 4},
            {"loss": 2.0, "epoch": 1.0, "learning_rate": 5e-5, "grad_norm": 1.5, "token_acc": 0.6, "step": 8},
            {"eval_loss": 1.5, "eval_token_acc": 0.5, "eval_runtime": 0.4, "eval_samples_per_second": 25.0,
             "eval_steps_per_second": 25.0, "step": 8}]})
        self.assertEqual(metrics.checkpoint_summary(state), {
            "step": 8, "train_loss": 2.0, "epoch": 1.0, "lr": 5e-5, "grad_norm": 1.5, "token_acc": 0.6,
            "eval": {"loss": 1.5, "token_acc": 0.5}, "eval_step": 8, "eval_runtime": 0.4,
            "eval_samples_per_second": 25.0, "eval_steps_per_second": 25.0})
        self.assertEqual(metrics.checkpoint_summary('{"global_step": 2}'), {
            "step": 2, "train_loss": None, "epoch": None, "lr": None, "grad_norm": None, "token_acc": None,
            "eval": {}, "eval_step": None, "eval_runtime": None, "eval_samples_per_second": None,
            "eval_steps_per_second": None})


    # T6, T9
    def test_the_speed_and_the_best_checkpoint(self):
        line = "{'loss': '1.6', 'global_step/max_steps': '5/10', 'train_speed(s/it)': '6.25'}"
        self.assertEqual(metrics.seconds_per_step("other\n" + line + "\nend"), 6.25)
        self.assertIsNone(metrics.seconds_per_step("no metrics\n"))
        state = {"global_step": 4, "log_history": [], "best_model_checkpoint": "/out/v0/checkpoint-2/", "best_metric": 1.5}
        summary = metrics.checkpoint_summary(json.dumps(state))
        self.assertEqual((summary["best_checkpoint"], summary["best_metric"]), ("checkpoint-2", 1.5))
        self.assertNotIn("best_checkpoint", metrics.checkpoint_summary(json.dumps({"global_step": 4, "log_history": []})))

if __name__ == "__main__":
    unittest.main()
