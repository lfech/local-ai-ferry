# tests/test_dataprep.py - The data-preparation worker of Luntu's Prepare job (RUI-15, RUI-16).
"""File routing, rows, inventory and report run everywhere, the orchestration against stand-ins for gitleaks, Docling and
Data-Juicer, and the job validation and the worker template of the runner too. An opt-in test (RUN_DOCKER_TESTS=1 with
RUN_CPU_TESTS=1 or RUN_GPU_TESTS=1) runs the real loaf/dataprep image on a small sample folder without a network."""

import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

from tests import DATA

DATAPREP = DATA / "docker" / "dataprep"
LUNTU = DATA / "docker" / "luntu"
sys.path.insert(0, str(LUNTU))
from luntu import jobs, template  # noqa: E402

DOCKER_TESTS = os.environ.get("RUN_DOCKER_TESTS") == "1"
CPU_TESTS = DOCKER_TESTS and os.environ.get("RUN_CPU_TESTS") == "1"
GPU_TESTS = DOCKER_TESTS and os.environ.get("RUN_GPU_TESTS") == "1"
IMAGE_OVERRIDE = os.environ.get("LOAF_TEST_DATAPREP_IMAGE")


def load(name):
    spec = importlib.util.spec_from_file_location(f"dataprep_{name}", DATAPREP / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


route = load("route")
sys.modules["route"] = route
corpus = load("corpus")
sys.modules["corpus"] = corpus
prepare = load("prepare")

# gitleaks accepts AWS's documented example key as a placeholder, so the stand-in secret is a GitHub token pattern.
FAKE_KEY = "ghp_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5"


def write(root, relative, content="", binary=False):
    path = Path(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if binary else content.encode("utf-8"))
    return path


def sample_folder(root):
    """A folder with one file of every route."""
    write(root, "src/top.vhd", "library ieee;\nentity top is\nend entity top;\n" * 4)
    write(root, "src/dup.vhd", "library ieee;\nentity top is\nend entity top;\n" * 4)
    write(root, "src/main.c", "int main(void) { return 0; } // the entry point of the sample program\n")
    write(root, "docs/guide.md", "# Guide\n\nThe ferry crosses the river twice a day and carries cars.\n")
    write(root, "docs/manual.pdf", b"%PDF-1.4 stand-in", binary=True)
    write(root, "docs/old.doc", b"stand-in", binary=True)
    write(root, "docs/analysis.ipynb", json.dumps({"cells": [
        {"cell_type": "markdown", "source": ["# Analysis\n\n", "The ferry notebook explains the crossing schedule in detail."]},
        {"cell_type": "code", "metadata": {"language": "python"}, "source": ["print('the notebook code cell carries a useful message')"],
         "outputs": [{"output_type": "display_data", "data": {"image/png": "base64SECRET"}}]}],
        "metadata": {"kernelspec": {"name": "python3"}}}))
    write(root, "data/rows.jsonl", json.dumps({"text": "an existing corpus row that is long enough to keep"}) + "\n")
    write(root, "data/qa.jsonl", json.dumps({"messages": [{"role": "user", "content": "q"}]}) + "\n")
    write(root, "config/secrets.env", f"GITHUB_TOKEN={FAKE_KEY}\n")
    write(root, "node_modules/pkg/index.js", "module.exports = 1;\n")
    write(root, "build/out.o", b"\x7fELF", binary=True)
    write(root, "tool.exe", b"MZ", binary=True)
    write(root, "media/clip.mp4", b"\0\0\0", binary=True)
    write(root, "bundle.zip", b"PK", binary=True)
    write(root, "weird.unknownext", "x")
    write(root, "binary.txt", b"abc\0def", binary=True)
    return Path(root)


class RouteTests(unittest.TestCase):
    def test_files_are_routed_by_their_type(self):
        for relative, expected in (
                ("a.pdf", "docling"), ("a.DOCX", "docling"), ("sheet.xls", "docling"), ("deck.odp", "docling"), ("book.epub", "docling"),
                ("page.html", "docling"), ("a.md", "docling"), ("t.csv", "docling"), ("scan.PNG", "docling"),
                ("macro.docm", "docling"), ("macro.xlsm", "docling"), ("macro.pptm", "docling"),
                ("flat.fodt", "docling"), ("flat.fods", "docling"), ("flat.fodp", "docling"),
                ("page.xhtml", "docling"), ("readme.markdown", "docling"), ("readme.mdown", "docling"), ("readme.mkd", "docling"),
                ("table.tsv", "docling"),
                ("top.vhd", "text"), ("top.vhdl", "text"), ("t.v", "text"), ("t.sv", "text"), ("build.tcl", "text"),
                ("pins.xdc", "text"), ("main.c", "text"), ("Makefile", "text"), ("notes.rst", "text"), ("c.yaml", "text"),
                ("notes.org", "text"), ("doc.typ", "text"), ("doc.qmd", "text"), ("doc.rmd", "text"),
                ("captions.vtt", "text"), ("captions.ass", "text"), ("mail.eml", "text"), ("list.mbox", "text"),
                ("infra.tf", "text"), ("vars.tfvars", "text"), ("stack.hcl", "text"), ("Containerfile", "text"),
                ("app.service", "text"), ("app.socket", "text"), ("job.timer", "text"), ("build.target", "text"),
                ("module.psm1", "text"), ("manifest.psd1", "text"), ("build.groovy", "text"), ("prog.fs", "text"),
                ("prog.f90", "text"), ("unit.pas", "text"), ("macro.vb", "text"), ("script.awk", "text"),
                ("template.jinja", "text"), ("template.j2", "text"), ("partial.hbs", "text"), ("view.cshtml", "text"),
                ("rows.jsonl", "jsonl"), ("rows.ndjson", "jsonl"), ("rows.jsonlines", "jsonl"),
                ("a.zip", "unsupported"), ("a.exe", "unsupported"), ("a.mp4", "unsupported"), ("a.unknown", "unsupported"),
                ("package-lock.json", "excluded"), ("app.min.js", "excluded"),
                ("node_modules/x/y.js", "excluded"), ("vendor/lib.c", "excluded"), ("third_party/a/b.c", "excluded"),
                ("src/.git/config", "excluded"), ("build/a.txt", "excluded"), ("cmake-build-debug/a.c", "excluded")):
            with self.subTest(relative=relative):
                self.assertEqual(route.classify(relative, 10)[0], expected)

    def test_size_limits(self):
        self.assertEqual(route.classify("big.c", route.MAX_TEXT_BYTES + 1)[0], "excluded")
        self.assertEqual(route.classify("big.pdf", route.MAX_DOCUMENT_BYTES + 1)[0], "unsupported")
        self.assertEqual(route.classify("big.pdf", 1000)[0], "docling")

    def test_collect_lists_every_file_with_digest_and_never_follows_links(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            root = sample_folder(Path(folder) / "src-folder")
            write(outside, "secret.txt", "outside")
            (root / "escape.txt").symlink_to(Path(outside, "secret.txt"))
            (root / "linked").symlink_to(outside, target_is_directory=True)
            entries = {entry["path"]: entry for entry in route.collect(str(root))}
            self.assertEqual(entries["escape.txt"]["route"], "excluded")
            self.assertEqual(entries["escape.txt"]["reason"], "symbolic link")
            self.assertEqual(entries["linked"]["reason"], "symbolic link")
            self.assertFalse(any(path.startswith("linked/") for path in entries))
            # an excluded folder is one entry and is not entered
            self.assertEqual(entries["node_modules/"]["route"], "excluded")
            self.assertNotIn("node_modules/pkg/index.js", entries)
            self.assertEqual(entries["src/top.vhd"]["sha256"], entries["src/dup.vhd"]["sha256"])
            self.assertEqual(len(entries["src/top.vhd"]["sha256"]), 64)
            self.assertEqual(list(entries), sorted(entries))


class LibreOfficeTests(unittest.TestCase):
    # An ODT or DOC saved from HTML opens as a Writer/Web document, which has no default "docx" filter.
    def test_legacy_files_convert_with_a_named_export_filter(self):
        convert = load("convert_docling")
        for ending, target, name in (("odt", "docx", "MS Word 2007 XML"), ("docm", "docx", "MS Word 2007 XML"),
                                     ("fodt", "docx", "MS Word 2007 XML"), ("ods", "xlsx", "Calc Office Open XML"),
                                     ("xlsm", "xlsx", "Calc Office Open XML"), ("fods", "xlsx", "Calc Office Open XML"),
                                     ("odp", "pptx", "Impress Office Open XML"), ("pptm", "pptx", "Impress Office Open XML"),
                                     ("fodp", "pptx", "Impress Office Open XML")):
            with tempfile.TemporaryDirectory() as folder:
                work = Path(folder)

                def run(command, **_):
                    (work / "lo" / f"a.{target}").write_bytes(b"x")
                    return subprocess.CompletedProcess(command, 0, "", "")

                with mock.patch.object(convert.subprocess, "run", side_effect=run) as called:
                    self.assertEqual(convert.libreoffice(f"/source/a.{ending}", work), str(work / "lo" / f"a.{target}"))
                command = called.call_args.args[0]
                self.assertEqual(command[command.index("--convert-to") + 1], f"{target}:{name}")


class ConvertDocumentTests(unittest.TestCase):
    def test_aliases_and_tsv_tables_feed_docling_recognized_files(self):
        convert = load("convert_docling")
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            source = write(work, "page.xhtml", "<html><body><p>ferry</p></body></html>")
            (work / "aliases").mkdir()
            copied = Path(convert.alias(str(source), work / "aliases", "html"))
            self.assertEqual((copied.name, copied.read_text()), ("document.html", source.read_text()))
            table = write(work, "table.tsv", "name\tnote\nferry\tcrosses the river\n")
            converted = convert.tsv_to_csv(str(table), work)
            self.assertEqual(converted, str(work / "table.csv"))
            with open(converted, newline="") as stream:
                self.assertEqual(list(__import__("csv").reader(stream)), [["name", "note"], ["ferry", "crosses the river"]])

    def test_convert_one_normalizes_xhtml_markdown_and_tsv_before_docling(self):
        convert = load("convert_docling")
        seen = []

        class Document:
            def export_to_markdown(self):
                return "converted"

        class Converter:
            def convert(self, path, **kwargs):
                seen.append(Path(path).suffix)
                return type("Result", (), {"document": Document()})()

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            for name in ("page.xhtml", "doc.markdown", "table.tsv"):
                source = write(work, name, "a\tb\n" if name.endswith(".tsv") else "# x\n")
                out = work / f"out-{name}"
                out.mkdir()
                self.assertEqual(convert.convert_one(Converter(), str(source), out), "converted")
                target = out / ("document.html" if name.endswith(".xhtml") else "document.md")
                if name.endswith(".tsv"):
                    target = out / "table.csv"
                self.assertTrue(target.is_file())
        self.assertEqual(seen, [".html", ".md", ".csv"])


class CorpusTests(unittest.TestCase):
    def test_text_files_start_with_their_path(self):
        self.assertEqual(corpus.with_path_line("src/top.vhd", "entity top;"), "// path: src/top.vhd\nentity top;")

    def test_reading_text_refuses_binary_wrong_encoding_and_empty_files(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(corpus.read_text(str(write(folder, "a.txt", "hé\n"))), ("hé\n", ""))
            self.assertEqual(corpus.read_text(str(write(folder, "bom.txt", b"\xef\xbb\xbfx", binary=True)))[0], "x")
            self.assertEqual(corpus.read_text(str(write(folder, "b.bin", b"a\0b", binary=True))), (None, "binary content"))
            self.assertEqual(corpus.read_text(str(write(folder, "l.txt", b"\xe9", binary=True))), (None, "not UTF-8 text"))
            self.assertEqual(corpus.read_text(str(write(folder, "e.txt", "  \n"))), (None, "empty file"))
            self.assertEqual(corpus.read_text(str(Path(folder, "none")))[0], None)

    def test_jsonl_files_pass_through_only_when_every_row_has_text(self):
        with tempfile.TemporaryDirectory() as folder:
            good = write(folder, "g.jsonl", '{"text": "a", "x": 1}\n\n{"text": "b"}\n')
            rows, reason = corpus.jsonl_rows(str(good), "g.jsonl", "s" * 64, "repo")
            self.assertEqual(([r["text"] for r in rows], reason), (["a", "b"], ""))
            self.assertEqual(set(rows[0]), {"text", "path", "sha256", "type", "source"})
            for name, text, why in (("m.jsonl", '{"messages": []}\n', "no text"), ("j.jsonl", "{broken\n", "not valid JSON"),
                                    ("n.jsonl", "\n\n", "no rows"), ("e.jsonl", '{"text": " "}\n', "no text")):
                rows, reason = corpus.jsonl_rows(str(write(folder, name, text)), name, "s" * 64, "repo")
                self.assertEqual(rows, [])
                self.assertIn(why, reason)

    def test_notebooks_become_markdown_and_code_without_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            notebook = write(folder, "a.ipynb", json.dumps({"cells": [
                {"cell_type": "markdown", "source": ["# Title\n", "text"]},
                {"cell_type": "code", "metadata": {"vscode": {"languageId": "python"}}, "source": "print(1)",
                 "outputs": [{"data": {"image/png": "base64SECRET"}}]}], "metadata": {}}))
            text, reason = corpus.notebook_text(str(notebook))
            self.assertEqual(reason, "")
            self.assertIn("# Title", text)
            self.assertIn("```python\nprint(1)\n```", text)
            self.assertNotIn("base64SECRET", text)
            self.assertNotIn("outputs", text)
            for name, content, why in (("bad.ipynb", "{", "not a valid JSON notebook"),
                                       ("none.ipynb", json.dumps({"metadata": {}}), "no cells"),
                                       ("empty.ipynb", json.dumps({"cells": []}), "empty notebook")):
                text, reason = corpus.notebook_text(str(write(folder, name, content)))
                self.assertIsNone(text)
                self.assertIn(why, reason)
            # NDJSON/JSON Lines use their own extension as the row type.
            rows, reason = corpus.jsonl_rows(str(write(folder, "x.ndjson", '{"text": "a"}\n')), "x.ndjson", "s" * 64, "repo")
            self.assertEqual(([row["type"] for row in rows], reason), (["ndjson"], ""))

    def test_the_report_counts_and_names_no_secret_value(self):
        entries = [{"path": "a.c", "route": "text", "reason": "", "size": 1, "sha256": "a"},
                   {"path": "k.env", "route": "excluded", "reason": f"secret found (aws-access-token)", "size": 1, "sha256": "b"},
                   {"path": "x.zip", "route": "unsupported", "reason": "archive", "size": 1, "sha256": "c"}]
        report = corpus.build_report("repo", entries, secrets=[{"path": "k.env", "rule": "github-pat", "scope": "dir", "dropped": True}],
                                     steps=[{"op": "text_length_filter", "before": 3, "after": 2}], rows_out=2, characters=40,
                                     tools={"docling": "1"}, device="cpu")
        self.assertEqual(report["files"]["by_route"], {"text": 1, "excluded": 1, "unsupported": 1})
        self.assertEqual(report["secrets"]["dropped_files"], 1)
        self.assertEqual(report["files"]["by_reason"], {"excluded: secret found": 1, "unsupported: archive": 1})
        self.assertEqual(report["skipped"], [
            {"path": "k.env", "route": "excluded", "reason": "secret found (aws-access-token)"},
            {"path": "x.zip", "route": "unsupported", "reason": "archive"},
        ])
        text = "\n".join(corpus.summary_lines(report))
        self.assertIn("1 file(s) dropped", text)
        self.assertIn("skipped files: 2", text)
        self.assertIn("skipped: k.env: secret found (aws-access-token)", text)
        self.assertNotIn(FAKE_KEY, json.dumps(report) + text)


FAKE_GITLEAKS = """#!/usr/bin/env python3
import json, sys, os
args = sys.argv
source = args[2]
report = args[args.index("--report-path") + 1]
found = []
for folder, _, names in os.walk(source):
    for name in names:
        path = os.path.join(folder, name)
        if b"ghp_" in open(path, "rb").read():
            found.append({"File": path, "RuleID": "github-pat", "Secret": "REDACTED", "Match": "REDACTED"})
json.dump(found, open(report, "w"))
"""
# Stand-in for the Docling environment: python-like, it receives (convert_docling.py, JOBS, OUT).
FAKE_DOCLING = """#!/usr/bin/env python3
import json, sys
jobs = json.load(open(sys.argv[2]))
for job in jobs:
    if job["name"].endswith(".pdf"):
        open(f"{sys.argv[3]}/{job['index']}.md", "w").write("# Manual\\n\\nThe ferry manual explains how to cross the river.")
        print(json.dumps({"index": job["index"], "ok": True, "reason": "", "chars": 53}), flush=True)
    else:
        print(json.dumps({"index": job["index"], "ok": False, "reason": "RuntimeError: cannot convert", "chars": 0}), flush=True)
"""
# Stand-in for Data-Juicer: (clean_datajuicer.py, RECIPE, IN, OUT, STEPS) drops short rows and exact duplicates.
FAKE_DATAJUICER = """#!/usr/bin/env python3
import json, sys
rows = [json.loads(line) for line in open(sys.argv[3]) if line.strip()]
long = [r for r in rows if len(r["text"]) >= 50]
seen, out = set(), []
for r in long:
    if r["text"] not in seen:
        seen.add(r["text"])
        out.append(r)
open(sys.argv[4], "w").write("".join(json.dumps(r) + "\\n" for r in out))
json.dump([{"op": "text_length_filter", "before": len(rows), "after": len(long)},
           {"op": "document_deduplicator", "before": len(long), "after": len(out)}], open(sys.argv[5], "w"))
"""


class PrepareFlowTests(unittest.TestCase):
    """prepare.py with stand-ins for the three tools: routing, secrets, failures, outputs."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="dataprep-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.tools = self.folder / "tools"
        self.tools.mkdir()
        for name, text in (("gitleaks", FAKE_GITLEAKS), ("docling", FAKE_DOCLING), ("datajuicer", FAKE_DATAJUICER)):
            path = self.tools / name
            path.write_text(text, encoding="utf-8")
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        (self.tools / "gitleaks.toml").write_text("", encoding="utf-8")
        self.source = sample_folder(self.folder / "repo")
        self.out = self.folder / "out"
        self.out.mkdir()

    def run_prepare(self, *, source=None, gitleaks=None):
        patches = {"GITLEAKS": str(gitleaks or self.tools / "gitleaks"), "GITLEAKS_CONFIG": str(self.tools / "gitleaks.toml"),
                   "DOCLING_PYTHON": str(self.tools / "docling"), "DATAJUICER_PYTHON": str(self.tools / "datajuicer")}
        environment = {"LOAF_DATAPREP_SOURCE": str(source or self.source), "LOAF_DATAPREP_OUT": str(self.out),
                       "LOAF_DATAPREP_NAME": "repo", "LOAF_DATAPREP_DEVICE": "cpu"}
        output = io.StringIO()
        with mock.patch.multiple(prepare, **patches), mock.patch.dict(os.environ, environment), \
                mock.patch("sys.stdout", output):
            try:
                prepare.main()
            except SystemExit as exc:
                return exc.code, output.getvalue()
        return 0, output.getvalue()

    def inventory(self):
        return {item["path"]: item for item in corpus.read_jsonl(str(self.out / "inventory.jsonl"))}

    def test_a_folder_becomes_a_corpus_with_inventory_and_report(self):
        code, log = self.run_prepare()
        self.assertEqual(code, 0, log)
        rows = corpus.read_jsonl(str(self.out / "data.jsonl"))
        by_path = {row["path"]: row for row in rows}
        # code behind its path line, documents as Markdown, JSONL rows passed through, each with digest and source
        self.assertTrue(by_path["src/main.c"]["text"].startswith("// path: src/main.c\n"))
        self.assertEqual((by_path["src/main.c"]["type"], by_path["src/main.c"]["source"]), ("c", "repo"))
        self.assertIn("ferry manual", by_path["docs/manual.pdf"]["text"])
        self.assertIn("# Analysis", by_path["docs/analysis.ipynb"]["text"])
        self.assertIn("notebook code cell", by_path["docs/analysis.ipynb"]["text"])
        self.assertNotIn("base64SECRET", by_path["docs/analysis.ipynb"]["text"])
        self.assertEqual(by_path["data/rows.jsonl"]["type"], "jsonl")
        self.assertEqual(len(by_path["src/main.c"]["sha256"]), 64)
        # the duplicate is removed by the cleaning, once
        self.assertEqual(sorted(path for path in by_path if path.startswith("src/") and path.endswith(".vhd")), ["src/dup.vhd"])
        inventory = self.inventory()
        self.assertEqual({path: item["route"] for path, item in inventory.items() if path in (
            "src/main.c", "docs/manual.pdf", "docs/old.doc", "docs/analysis.ipynb", "data/rows.jsonl", "data/qa.jsonl", "config/secrets.env", "node_modules/",
            "build/", "tool.exe", "bundle.zip", "weird.unknownext", "binary.txt")},
            {"src/main.c": "text", "docs/manual.pdf": "docling", "docs/old.doc": "failed", "docs/analysis.ipynb": "text", "data/rows.jsonl": "jsonl",
             "data/qa.jsonl": "failed", "config/secrets.env": "excluded", "node_modules/": "excluded", "build/": "excluded",
             "tool.exe": "unsupported", "bundle.zip": "unsupported", "weird.unknownext": "unsupported",
             "binary.txt": "unsupported"})
        self.assertIn("secret found", inventory["config/secrets.env"]["reason"])
        self.assertIn("cannot convert", inventory["docs/old.doc"]["reason"])
        self.assertIn("no text", inventory["data/qa.jsonl"]["reason"])
        self.assertEqual(inventory["src/top.vhd"]["rows"], 0)
        self.assertIn("duplicate", inventory["src/top.vhd"]["reason"])
        report = json.loads((self.out / "report.json").read_text())
        self.assertEqual((report["rows"], report["secrets"]["dropped_files"], report["source"]), (len(rows), 1, "repo"))
        self.assertIn("docs/old.doc", {item["path"] for item in report["skipped"]})
        self.assertTrue(any(item["path"] == "config/secrets.env" and "secret found" in item["reason"]
                            for item in report["skipped"]))
        self.assertEqual(report["secrets"]["findings"], [{"path": "config/secrets.env", "rule": "github-pat", "scope": "dir", "dropped": True}])
        self.assertEqual([step["op"] for step in report["cleaning"]["steps"]], ["text_length_filter", "document_deduplicator"])

    def test_the_log_carries_progress_lines_for_every_phase(self):
        code, log = self.run_prepare()
        self.assertEqual(code, 0, log)
        found = [json.loads(line)["prepare_progress"] for line in log.splitlines() if line.startswith('{"prepare_progress"')]
        self.assertEqual([item["phase"] for item in found if item["done"] == item["total"]][0:2], ["inventory", "secrets"])
        self.assertEqual({item["phase"] for item in found}, {"inventory", "secrets", "convert", "clean", "write"})
        convert = [item for item in found if item["phase"] == "convert"]
        self.assertEqual((convert[0]["done"], convert[-1]["done"]), (0, convert[0]["total"]))
        self.assertEqual(found[-1], {"phase": "write", "done": 1, "total": 1, "failed": 0,
                                     "failed_percent": 0.0, "failed_total_percent": 0.0})

    def test_no_secret_value_reaches_the_output_or_the_log(self):
        code, log = self.run_prepare()
        self.assertEqual(code, 0, log)
        everything = log + "".join(path.read_text() for path in self.out.iterdir())
        self.assertNotIn(FAKE_KEY, everything)
        self.assertNotIn("GITHUB_TOKEN", everything)

    def test_a_scan_that_cannot_run_stops_the_job_without_output(self):
        broken = self.tools / "broken"
        broken.write_text("#!/bin/sh\nexit 3\n")
        broken.chmod(0o755)
        code, log = self.run_prepare(gitleaks=broken)
        self.assertEqual(code, 1)
        self.assertIn("gitleaks dir failed", log)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_a_folder_without_usable_text_fails_without_output(self):
        empty = self.folder / "empty"
        write(empty, "a.exe", b"MZ", binary=True)
        code, log = self.run_prepare(source=empty)
        self.assertEqual(code, 1)
        self.assertIn("no file of the folder holds usable text", log)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_a_converter_that_dies_costs_only_its_file(self):
        crash = self.tools / "docling"
        crash.write_text("""#!/usr/bin/env python3
import json, os, sys
jobs = json.load(open(sys.argv[2]))
for job in jobs:
    if job["name"] == "docs/guide.md":
        os._exit(139)
    open(f"{sys.argv[3]}/{job['index']}.md", "w").write("converted text of a long enough document " * 3)
    print(json.dumps({"index": job["index"], "ok": True, "reason": "", "chars": 5}), flush=True)
""")
        code, log = self.run_prepare()
        self.assertEqual(code, 0, log)
        inventory = self.inventory()
        self.assertEqual(inventory["docs/guide.md"]["route"], "failed")
        self.assertIn("exit code 139", inventory["docs/guide.md"]["reason"])
        self.assertEqual(inventory["docs/manual.pdf"]["route"], "docling")


class JobAndTemplateTests(unittest.TestCase):
    def job(self, **changes):
        return {"id": "r0123456789ab", "account": "alice", "type": "prepare", "source": "neorv32", "dataset": "d0123456789ab", **changes}

    def test_a_prepare_job_names_only_a_subfolder_and_a_new_dataset(self):
        self.assertEqual(jobs.validate_job(self.job(), {}, prepare=True), [])
        self.assertEqual(jobs.validate_job(self.job(source="my data-1.0"), {}, prepare=True), [])
        for source in ("../etc", "a/b", "/etc", ".", "..", ".hidden", "a..b", "", None, 5, "x" * 129, "a\nb", "-rf", "trail.", "a b "):
            with self.subTest(source=source):
                self.assertIn("source must be the name of a subfolder of the dataset sources",
                              jobs.validate_job(self.job(source=source), {}, prepare=True))
        for dataset in ("../x", "D1", "x", None, "d" * 41, "a/b"):
            with self.subTest(dataset=dataset):
                self.assertIn("dataset must be the id of the new dataset", jobs.validate_job(self.job(dataset=dataset), {}, prepare=True))
        self.assertIn("data preparation is not enabled", jobs.validate_job(self.job(), {}))
        self.assertIn("account is missing or malformed", jobs.validate_job(self.job(account="Bad Name"), {}, prepare=True))

    def test_a_prepare_job_needs_no_project_and_the_type_is_listed(self):
        self.assertEqual([e for e in jobs.validate_job(self.job(), {}, prepare=True) if "project" in e], [])
        self.assertIn("prepare", jobs.validate_job({"id": "r0123456789ab", "account": "alice", "type": "other"}, {})[-1])

    def config(self, **changes):
        return template.Config(namespace="loaf-rx", image="loaf/swift:rx", datasets_volume="loaf-rx-research-datasets", memory=8 << 30,
                               cpus=3.0, gpus="0,2", prepare_image="loaf/dataprep:rx", sources_host="/srv/sources", **changes)

    def test_the_prepare_worker_follows_the_worker_template(self):
        body = template.prepare_body(self.config(), self.job(), gpu=True)
        host = body["HostConfig"]
        self.assertEqual((body["Image"], body["User"], body["NetworkMode"] if "NetworkMode" in body else host["NetworkMode"]),
                         ("loaf/dataprep:rx", "1000:1000", "none"))
        self.assertTrue(body["NetworkDisabled"])
        self.assertTrue(host["ReadonlyRootfs"])
        self.assertEqual((host["CapDrop"], host["SecurityOpt"], host["PidsLimit"]), (["ALL"], ["no-new-privileges:true"], 4096))
        self.assertNotIn("CapAdd", host)
        self.assertEqual((host["Memory"], host["NanoCpus"]), (8 << 30, 3_000_000_000))
        self.assertEqual(host["Tmpfs"], {"/tmp": "rw,exec,size=8g"})
        source, output = host["Mounts"]
        self.assertEqual((source["Type"], source["Source"], source["Target"], source["ReadOnly"]),
                         ("bind", "/srv/sources/neorv32", "/source", True))
        self.assertEqual(source["BindOptions"], {"CreateMountpoint": False})
        self.assertEqual((output["Type"], output["Source"], output["Target"], output["ReadOnly"], output["VolumeOptions"]["Subpath"]),
                         ("volume", "loaf-rx-research-datasets", "/out", False, "accounts/alice/d0123456789ab"))
        self.assertEqual(len(host["Mounts"]), 2)  # no models, no state volume, no other folder
        self.assertEqual(host["DeviceRequests"][0]["DeviceIDs"], ["0", "2"])
        self.assertIn("LOAF_DATAPREP_DEVICE=cuda", body["Env"])
        self.assertEqual(body["Labels"]["loaf.luntu.type"], "prepare")

    def test_without_a_gpu_the_worker_runs_on_the_cpu_and_an_unconfigured_runner_refuses(self):
        body = template.prepare_body(self.config(), self.job(), gpu=False)
        self.assertNotIn("DeviceRequests", body["HostConfig"])
        self.assertIn("LOAF_DATAPREP_DEVICE=cpu", body["Env"])
        for changes in ({"prepare_image": ""}, {"sources_host": ""}):
            config = self.config()
            for key, value in changes.items():
                setattr(config, key, value)
            with self.assertRaises(ValueError):
                template.prepare_body(config, self.job(), gpu=False)

    def test_the_environment_names(self):
        config = template.Config.from_env({"LOAF_LUNTU_PREPARE_IMAGE": "loaf/dataprep:x", "LOAF_LUNTU_SOURCES_HOST": "/s"})
        self.assertEqual((config.prepare_image, config.sources_host), ("loaf/dataprep:x", "/s"))
        self.assertEqual(template.Config.from_env({}).prepare_image, "")


class ImageFilesTests(unittest.TestCase):
    """RUI-16: what the image build holds, without building it."""

    def test_every_requirement_is_pinned_with_hashes(self):
        for name in ("requirements-docling.txt", "requirements-datajuicer.txt"):
            text = (DATAPREP / name).read_text(encoding="utf-8")
            pins = [line for line in text.splitlines() if line and line[0].isalpha()]
            self.assertTrue(pins, name)
            self.assertTrue(all("==" in line for line in pins), name)
            self.assertEqual(text.count("--hash=sha256:") > 0, True)
        self.assertIn("docling==2.159.1", (DATAPREP / "requirements-docling.txt").read_text(encoding="utf-8"))
        self.assertIn("py-data-juicer==1.6.4", (DATAPREP / "requirements-datajuicer.txt").read_text(encoding="utf-8"))
        # emoji and wget have no wheels: their sdist hashes are in the lock, which the build turns into wheels.
        self.assertRegex((DATAPREP / "requirements-datajuicer.txt").read_text(encoding="utf-8"), r"(?m)^emoji==[0-9.]+ \\\n")

    def test_the_dockerfile_is_offline_pinned_and_non_root(self):
        text = (DATAPREP / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016", text)
        for part in ("HF_HUB_OFFLINE=1", "DOCLING_ARTIFACTS_PATH", "--require-hashes", "USER 1000:1000", "sha256sum -c"):
            self.assertIn(part, text)
        self.assertIn("551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb", text)

    def test_the_recipe_uses_only_operators_that_work_offline(self):
        import re
        recipe = (DATAPREP / "recipe.yaml").read_text(encoding="utf-8")
        operators = re.findall(r"(?m)^  - ([a-z_]+):", recipe)
        self.assertEqual(operators, ["fix_unicode_mapper", "whitespace_normalization_mapper", "clean_email_mapper", "clean_ip_mapper",
                                     "text_length_filter", "maximum_line_length_filter", "alphanumeric_filter",
                                     "document_deduplicator", "document_minhash_deduplicator"])


# --- The real image ---
def docker(*args, check=True, timeout=1800):
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise AssertionError(f"docker {' '.join(args[:2])} failed with {result.returncode}\n{result.stdout[-3000:]}\n{result.stderr[-3000:]}")
    return result


def minimal_docx(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                         '<w:p><w:r><w:t>The ferry timetable lists two crossings per day across the river.</w:t></w:r></w:p></w:body></w:document>')


def minimal_pdf(path):
    stream = b"BT /F1 18 Tf 40 700 Td (The ferry manual explains how to cross the river safely.) Tj ET"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    Path(path).write_bytes(bytes(out))


class DataprepImageCase:
    GPU = False

    @classmethod
    def setUpClass(cls):
        cls.image = IMAGE_OVERRIDE or f"loaf/dataprep:test-{os.getpid()}"
        cls.built = not IMAGE_OVERRIDE
        if cls.built:
            # The hash locks come as named build contexts, which Compose provides for loaf's own builds.
            docker("build", "--build-context", f"docling_lock={DATAPREP}", "--build-context", f"datajuicer_lock={DATAPREP}",
                   "-t", cls.image, str(DATAPREP), timeout=3600)
        cls.folder = Path(tempfile.mkdtemp(prefix="dataprep-live-"))
        cls.source = sample_folder(cls.folder / "repo")
        minimal_docx(cls.source / "docs" / "timetable.docx")
        minimal_pdf(cls.source / "docs" / "manual.pdf")
        cls.out = cls.folder / "out"
        cls.out.mkdir()
        cls.out.chmod(0o777)
        arguments = ["run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                     "--user", "1000:1000", "--tmpfs", "/tmp:rw,exec,size=8g", "-v", f"{cls.source}:/source:ro", "-v", f"{cls.out}:/out",
                     "-e", f"LOAF_DATAPREP_DEVICE={'cuda' if cls.GPU else 'cpu'}", "-e", "LOAF_DATAPREP_NAME=repo"]
        if cls.GPU:
            arguments += ["--gpus", "all"]
        cls.result = docker(*arguments, cls.image, timeout=3600)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)
        if cls.built:
            docker("rmi", cls.image, check=False)

    def test_the_sample_folder_becomes_a_corpus(self):
        rows = {row["path"]: row for row in corpus.read_jsonl(str(self.out / "data.jsonl"))}
        self.assertIn("ferry manual", rows["docs/manual.pdf"]["text"].lower())
        self.assertIn("timetable", rows["docs/timetable.docx"]["text"].lower())
        self.assertTrue(rows["src/main.c"]["text"].startswith("// path: src/main.c\n"))
        self.assertNotIn("config/secrets.env", rows)
        self.assertNotIn(FAKE_KEY, (self.out / "data.jsonl").read_text() + (self.out / "report.json").read_text() + self.result.stdout)
        self.assertEqual(sum(path.startswith("src/") and path.endswith(".vhd") for path in rows), 1)
        inventory = {item["path"]: item for item in corpus.read_jsonl(str(self.out / "inventory.jsonl"))}
        self.assertEqual(inventory["config/secrets.env"]["route"], "excluded")
        self.assertEqual((inventory["tool.exe"]["route"], inventory["node_modules/"]["route"]), ("unsupported", "excluded"))
        report = json.loads((self.out / "report.json").read_text())
        self.assertEqual(report["secrets"]["dropped_files"], 1)

    def test_the_worker_has_no_network(self):
        result = docker("run", "--rm", "--network", "none", "--entrypoint", "python3", self.image, "-c",
                        "import socket\ntry:\n    socket.create_connection(('1.1.1.1', 53), timeout=3)\nexcept OSError as e:\n    print('blocked', e.errno)\n", check=False)
        self.assertIn("blocked", result.stdout)


@unittest.skipUnless(CPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_CPU_TESTS=1 to prepare a sample folder with the dataprep image on the CPU.")
class DataprepCpuTests(DataprepImageCase, unittest.TestCase):
    pass


@unittest.skipUnless(GPU_TESTS, "Set RUN_DOCKER_TESTS=1 and RUN_GPU_TESTS=1 to prepare a sample folder with the dataprep image on a GPU.")
class DataprepGpuTests(DataprepImageCase, unittest.TestCase):
    GPU = True

    def test_docling_ran_on_the_gpu(self):
        self.assertEqual(json.loads((self.out / "report.json").read_text())["device"], "cuda")


if __name__ == "__main__":
    unittest.main()
