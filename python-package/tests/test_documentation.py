"""Check local links and parse shell examples without executing them."""

from functools import cache
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

from tests import DATA, ROOT, TESTS_DIR


# All Markdown guides under docs/.
def guides():
    return sorted((ROOT / "docs").rglob("*.md"))


# Folders that hold no documents of the repository: generated data, builds, installed packages and history.
SKIPPED_DIRS = {".git", ".venv", "node_modules", "build", "dist", ".svelte-kit", "__pycache__", "install-cache"}


# Every Markdown file of the repository that is not a link to another one: root documents, guides, agent prompts and
# showcase pages, the set whose links must resolve. The checkout's data/ folder belongs to the deployment (CFG-9).
def documents():
    found = []
    for folder, names, files in os.walk(ROOT):
        here = Path(folder)
        names[:] = sorted(name for name in names if name not in SKIPPED_DIRS and not name.endswith(".egg-info")
                          and not (here == ROOT and name == "data"))
        found += [here / name for name in sorted(files) if name.endswith(".md") and not (here / name).is_symlink()]
    return found


# Split Markdown into prose and fenced code blocks with their language.
def markdown_parts(text):
    prose, blocks = [], []
    fence = ""
    for line in text.splitlines(keepends=True):
        match = re.match(r"^ {0,3}(`{3,}|~{3,})([^\r\n]*)", line)
        if not fence:
            if match:
                fence, info = match.groups()
                language = (info.strip().split() or [""])[0]
                code = []
            else:
                prose.append(line)
        elif match and match[1].startswith(fence) and not match[2].strip():
            blocks.append((language, "".join(code)))
            fence = ""
        else:
            code.append(line)
    if fence:
        raise ValueError(f"Unclosed Markdown fence {fence!r}")
    return prose, blocks


# Reproduce GitHub's heading anchors, including duplicate suffixes.
def heading_anchors(text):
    seen = {}
    anchors = set()
    prose, _ = markdown_parts(text)
    for line in prose:
        match = re.match(r"^ {0,3}#{1,6}\s+(.+?)\s*#*$", line)
        if not match:
            continue
        title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", match[1])
        title = re.sub(r"<[^>]*>", "", title).lower()
        slug = re.sub(r"[^\w -]", "", title).replace(" ", "-")
        occurrence = seen.get(slug, 0)
        seen[slug] = occurrence + 1
        anchors.add(f"{slug}-{occurrence}" if occurrence else slug)
    # Explicit HTML anchors, such as <a id="name"></a>.
    anchors.update(re.findall(r"<[a-z][^>]*\s(?:id|name)=\"([^\"]+)\"", "".join(prose)))
    return anchors


# Yield the parsed target of every link in the prose: inline links and images, reference definitions, and the href
# and src attributes of HTML, which GitHub resolves the same way.
def markdown_links(path):
    prose = "".join(markdown_parts(path.read_text(encoding="utf-8"))[0])
    targets = re.findall(r"\]\(([^)]+)\)", prose)
    targets += re.findall(r"^ {0,3}\[[^\]]+\]:\s*(\S+)", prose, re.M)
    targets += re.findall(r"<[a-z][^>]*\s(?:href|src)=\"([^\"]+)\"", prose)
    for target in targets:
        yield urlsplit(target.strip("<>").split(" ", 1)[0])


# GitHub and VS Code line references: #L12 or #L12-L20.
LINE_FRAGMENT = re.compile(r"L([1-9][0-9]*)(?:-L([1-9][0-9]*))?")


# Resolve a link target against the repository root or the guide's directory.
def link_target(path, link_path, root=ROOT):
    """A link starting with / is relative to the repository root, as on GitHub; others to the file's directory."""
    if not link_path:
        return path
    link_path = unquote(link_path)
    return root / link_path.lstrip("/") if link_path.startswith("/") else path.parent / link_path


# Collect broken local links, missing headings and out-of-range line references.
def local_link_problems(path, root=ROOT, *, anchors_for=None):
    problems = []
    if anchors_for is None:
        anchors_for = lambda target: heading_anchors(target.read_text(encoding="utf-8"))
    for link in markdown_links(path):
        if link.scheme or link.netloc:
            continue
        target = link_target(path, link.path, root)
        lines = LINE_FRAGMENT.fullmatch(link.fragment)
        if not target.exists():
            problems.append(f"Missing target: {link.geturl()}")
        elif lines:
            last = int(lines[2] or lines[1])
            if not target.is_file() or int(lines[1]) > last or last > len(target.read_bytes().splitlines()):
                problems.append(f"Missing line: {link.geturl()}")
        elif link.fragment and target.suffix.lower() == ".md":
            if unquote(link.fragment) not in anchors_for(target.resolve()):
                problems.append(f"Missing heading: {link.geturl()}")
    return problems


# A repository path under docs/ named in code, with an optional heading; a glob such as docs/loaf/*.md is allowed.
DOC_PATH = re.compile(r"(?<![\w.-])docs/(?:badges|examples|issues|loaf|lotse|luntu|proposals|records|specification)"
                      r"(?:/[\w.*-]*[\w*])*(?:#[\w-]+)?")

# Code, packaging, scripts and workflows whose doc paths must exist. The tests hold fixtures of made-up guides, and the
# vendored Lotse (data/lotse, written by scripts/vendor-lotse.py) names paths of its own repository.
CODE_FOLDERS = ("python-package/src/loaf", "scripts", ".github", ".gitea", ".claude", ".kilo", ".codex")
CODE_FILES = ("python-package/pyproject.toml",)
CODE_SKIPPED = ("python-package/src/loaf/data/lotse", "python-package/src/loaf/data/docs")
CODE_SUFFIXES = {".py", ".sh", ".ts", ".js", ".mjs", ".svelte", ".json", ".toml", ".yml", ".yaml", ".ini", ".txt", ".html",
                 ".cfg", ""}


# Yield the text files of code and packaging that may name doc paths.
def code_files(root=ROOT):
    skipped = {root / name for name in CODE_SKIPPED}
    for name in CODE_FILES:
        if (root / name).is_file():
            yield root / name
    for name in CODE_FOLDERS:
        for folder, names, files in os.walk(root / name):
            here = Path(folder)
            names[:] = sorted(entry for entry in names if entry not in SKIPPED_DIRS and here / entry not in skipped)
            for entry in sorted(files):
                path = here / entry
                if path.suffix in CODE_SUFFIXES and not path.is_symlink():
                    yield path


# Collect doc paths named in one file that match no file, folder or heading of the repository.
def code_path_problems(path, root=ROOT, *, anchors_for=None):
    if anchors_for is None:
        anchors_for = lambda target: heading_anchors(target.read_text(encoding="utf-8"))
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []
    problems = []
    for named in dict.fromkeys(DOC_PATH.findall(text)):
        name, _, fragment = named.partition("#")
        matches = sorted(root.glob(name)) if "*" in name else [root / name] if (root / name).exists() else []
        if not matches:
            problems.append(f"Missing target: {named}")
        elif fragment and matches[0].suffix == ".md" and fragment not in anchors_for(matches[0].resolve()):
            problems.append(f"Missing heading: {named}")
    return problems


# DOC-1, PKG-5
class DocumentationTests(unittest.TestCase):
    # Every guide must have balanced fences and only resolvable local links.
    def test_fences_and_local_links(self):
        @cache
        def anchors_for(target):
            return heading_anchors(target.read_text(encoding="utf-8"))

        for path in documents():
            with self.subTest(path=path):
                self.assertEqual(local_link_problems(path, anchors_for=anchors_for), [])

    # The CLI reference must document every command and global flag.
    # Every doc path that code, packaging, scripts, workflows and agent prompts name must exist, with its heading.
    def test_doc_paths_named_in_code_resolve(self):
        @cache
        def anchors_for(target):
            return heading_anchors(target.read_text(encoding="utf-8"))

        files = list(code_files())
        self.assertIn(ROOT / "python-package/src/loaf/docs.py", files)
        for path in files:
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                self.assertEqual(code_path_problems(path, anchors_for=anchors_for), [])

    def test_command_reference_covers_every_command_and_global_flag(self):
        from loaf import cli

        reference = (ROOT / "docs/loaf/cli-help.md").read_text(encoding="utf-8")
        for command in cli.COMMAND_HELP:
            with self.subTest(command=command):
                self.assertIn(f"\n### {command}\n", reference)
                part = reference.split(f"\n### {command}\n", 1)[1].split("\n### ", 1)[0]
                # Subcommands have a heading or a table row, or are words of the command in the text.
                for name in cli.SUBCOMMAND_HELP.get(command, {}):
                    with self.subTest(subcommand=name):
                        self.assertRegex(part, rf"(?m)^#### {command} {name}$|^\| `{command} {name}[ `]|^- `{name}`")
        for flag in cli.GLOBAL_OPTIONS:
            with self.subTest(flag=flag):
                self.assertIn(f"`{flag}", reference)

    # The parts of the setup table are those that setup takes, in their order.
    def test_setup_table_lists_every_part(self):
        from loaf import cli

        section = (ROOT / "docs/loaf/cli-help.md").read_text(encoding="utf-8").split("\n### setup\n", 1)[1].split("\n### ", 1)[0]
        self.assertEqual(tuple(re.findall(r"(?m)^\| `([\w-]+)` \|", section)), cli.SETUP_PARTS)

    # Purge removes the lock and empty folders, and nothing that an administrator made.
    def test_debian_purge_removes_only_generated_files(self):
        script = (DATA / "packaging/debian/postrm").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            settings, data = Path(folder) / "etc", Path(folder) / "var"
            for path in (settings, data / "exports", data / "tests", data / "dist/install-cache"):
                path.mkdir(parents=True)
            for path in (data / ".run.lock", settings / "cli.ini", data / "exports/kept"):
                path.write_text("x", encoding="utf-8")
            # The unit reload belongs to the host.
            script = script.replace("@SYSTEM_CONFIG_DIR@", str(settings)).replace("@SYSTEM_DATA_DIR@", str(data)) \
                .replace("/run/systemd/system", f"{folder}/no-systemd")
            for action in ("remove", "purge"):
                subprocess.run(["sh", "-c", script, "postrm", action], check=True)
                self.assertEqual((data / ".run.lock").exists(), action == "remove")
            self.assertEqual(sorted(path.relative_to(folder).as_posix() for path in Path(folder).rglob("*")),
                             ["etc", "etc/cli.ini", "var", "var/exports", "var/exports/kept"])
            (settings / "cli.ini").unlink()
            (data / "exports/kept").unlink()
            subprocess.run(["sh", "-c", script, "postrm", "purge"], check=True)
            self.assertEqual(list(Path(folder).iterdir()), [])

    # Every folder of the package lies in its settings or data directory, the exports too.
    def test_debian_installation_creates_only_its_own_directories(self):
        script = (DATA / "packaging/debian/postinst").read_text(encoding="utf-8").replace("\\\n", " ")
        created = [word for line in script.splitlines() if line.split()[:2] == ["install", "-d"]
                   for word in line.split()[2:] if "/" in word or word.startswith("@")]
        self.assertIn("@SYSTEM_DATA_DIR@/exports", created)
        self.assertEqual([path for path in created if not path.startswith(("@SYSTEM_DATA_DIR@", "@SYSTEM_CONFIG_DIR@"))], [])

    # The settings table must match the shipped INI keys and values exactly.
    def test_settings_table_lists_every_setting_with_its_shipped_value(self):
        from configparser import ConfigParser

        from loaf import config

        shipped = ConfigParser(interpolation=None)
        shipped.read([TESTS_DIR / "fixtures/defaults/luntu.ini", TESTS_DIR / "fixtures/defaults/cli.ini"],
                     encoding="utf-8")
        guide = (ROOT / "docs/loaf/configuration.md").read_text(encoding="utf-8")
        section = guide.split("\n## Settings and shipped defaults\n", 1)[1].split("\n## ", 1)[0]
        rows = {(name, key): value.strip()
                for name, key, value in re.findall(r"^\| `\[([\w.]+)\] (\w+)` \| ([^|]+) \|", section, re.M)}
        expected = {(name, key) for name, keys in config.SECTIONS.items() for key in keys}
        self.assertEqual(set(rows), expected)
        for (name, key), documented in rows.items():
            with self.subTest(setting=f"[{name}] {key}"):
                value = shipped.get(name, key, fallback=None)
                self.assertEqual(documented, "not set" if value is None else f"`{value}`" if value else "blank")

    # Every archive type of BAK-4 is named in the guides that list the types.
    def test_guides_list_every_archive_type(self):
        from loaf import transfer

        for name in ("cli-help.md", "architecture.md", "transfer.md"):
            guide = (ROOT / "docs/loaf" / name).read_text(encoding="utf-8")
            for kind in transfer.TYPES:
                with self.subTest(guide=name, type=kind):
                    self.assertIn(f"`{kind}`", guide)

    # The root README must link every guide under docs/, except Lotse's pages, which its own README opens.
    def test_root_readme_links_every_guide(self):
        targets = {unquote(link.path).lstrip("/") for link in markdown_links(ROOT / "README.md")
                   if not (link.scheme or link.netloc)}
        self.assertTrue(guides())
        lotse = ROOT / "docs/lotse"
        for path in guides():
            if not path.is_relative_to(lotse) or path == lotse / "README.md":
                self.assertIn(path.relative_to(ROOT).as_posix(), targets)

    # Every page of Lotse's documentation is linked from another of its pages.
    def test_every_lotse_page_is_linked(self):
        lotse = ROOT / "docs/lotse"
        pages = [path for path in guides() if path.is_relative_to(lotse)]
        self.assertTrue(pages)
        linked = {link_target(page, unquote(link.path)).resolve() for page in pages for link in markdown_links(page)
                  if link.path and not (link.scheme or link.netloc)}
        for page in pages:
            if page != lotse / "README.md":
                with self.subTest(page=page.relative_to(ROOT).as_posix()):
                    self.assertIn(page.resolve(), linked)

    # The validator itself must catch broken files, headings and line ranges.
    def test_link_validator_finds_broken_files_and_fragments(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "my guide.md").write_text("# Real title\n", encoding="utf-8")
            (root / "docs").mkdir()
            guide = root / "docs/source.md"
            guide.write_text(
                "# Start\n"
                "[good](../my%20guide.md#real-title)\n"
                "[local](#start)\n"
                "[bad](missing.md)\n"
                "[bad heading](../my%20guide.md#absent)\n"
                "[external](https://example.invalid/#not-checked)\n"
                "[root](/my%20guide.md#real-title)\n"
                "[root line](/docs/source.md#L2)\n"
                "[root lines](/docs/source.md#L1-L3)\n"
                "[root missing](/source.md)\n"
                "[root bad heading](/my%20guide.md#absent)\n"
                "[past the end](/my%20guide.md#L2)\n"
                "[reversed](/docs/source.md#L3-L1)\n",
                encoding="utf-8",
            )

            self.assertEqual(local_link_problems(guide, root), [
                "Missing target: missing.md", "Missing heading: ../my%20guide.md#absent",
                "Missing target: /source.md", "Missing heading: /my%20guide.md#absent",
                "Missing line: /my%20guide.md#L2", "Missing line: /docs/source.md#L3-L1",
            ])

    # Reference definitions, HTML links and images count as links; HTML ids count as headings; code names doc paths.
    def test_link_validator_reads_references_html_and_code(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "docs/loaf").mkdir(parents=True)
            (root / "docs/loaf/guide.md").write_text('# Guide\n<a id="kept"></a>\n', encoding="utf-8")
            guide = root / "docs/loaf/source.md"
            guide.write_text(
                "[ok][ref]\n\n[ref]: guide.md#kept\n[gone]: missing.md\n"
                '<img src="missing.svg"> <a href="guide.md#absent">x</a> <a href="https://example.invalid/">y</a>\n',
                encoding="utf-8",
            )
            self.assertEqual(local_link_problems(guide, root), [
                "Missing target: missing.md", "Missing target: missing.svg", "Missing heading: guide.md#absent",
            ])
            code = root / "tool.py"
            code.write_text('"docs/loaf/guide.md#kept" "docs/loaf/*.md" "docs/loaf/none.md" "docs/loaf/guide.md#no"\n'
                            '"data/docs/loaf/*.md" "/elsewhere/docs/reports/x.md"\n', encoding="utf-8")
            self.assertEqual(code_path_problems(code, root),
                             ["Missing target: docs/loaf/none.md", "Missing heading: docs/loaf/guide.md#no"])

    # Fences hide headings and links; an unclosed fence is an error.
    def test_fences_hide_headings_and_links_and_require_matching_closures(self):
        text = (
            "# Title\n## Use `num_ctx`\n"
            "````markdown\n```bash\n## Ignored\n```\n````\n"
            "~~~bash\necho example\n~~~\n"
            "## Use `num_ctx`\n"
        )
        self.assertEqual(heading_anchors(text), {"title", "use-num_ctx", "use-num_ctx-1"})
        self.assertEqual(markdown_parts(text)[1], [
            ("markdown", "```bash\n## Ignored\n```\n"), ("bash", "echo example\n"),
        ])
        with self.assertRaisesRegex(ValueError, "Unclosed Markdown fence"):
            markdown_parts("```bash\necho example\n~~~\n")

    # Parse every fenced block of one language with the given checker.
    def check_examples(self, language, args, *, env=None):
        for path in documents():
            _, blocks = markdown_parts(path.read_text(encoding="utf-8"))
            for index, (kind, source) in enumerate(blocks, start=1):
                if kind == language:
                    with self.subTest(path=path, block=index):
                        result = subprocess.run(
                            args, input=source, encoding="utf-8", errors="replace",
                            capture_output=True, timeout=15, env=env,
                        )
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    # Bash examples must parse without running; skip when Bash is absent.
    def test_bash_blocks_parse_without_executing(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("Bash not installed.")
        env = dict(os.environ, BASH_ENV="")
        self.check_examples("bash", [bash, "--noprofile", "--norc", "-n"], env=env)
