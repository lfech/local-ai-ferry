"""The registration of the tests in testgroups.py: every test in one group, known parts, no switches left, and the
@optional decorator."""

import ast
import asyncio
import importlib
import io
import re
import unittest
from unittest.mock import patch

from loaf import badges, cli, testgroups, testing
from loaf.testgroups import optional
from tests import ROOT

TESTS = ROOT / "python-package/tests"


# The test cases of every test module of the checkout; a loaf test run has imported them already.
def checkout_tests():
    for path in sorted(TESTS.glob("test_*.py")):
        module = importlib.import_module(f"tests.{path.stem}")
        yield from testing.test_cases(unittest.defaultTestLoader.loadTestsFromModule(module))


# Image builds that stay in their tests (docs/proposals/done/test-images.md, item 12): a thin layer of seconds on another
# image, or the rebuilt provisioner that the test itself verifies. A module's function, by module and function name.
THIN_BUILDS = {("test_luntu_runner", "build_images"),
               ("test_mcpo", "test_prepare_serve_and_restore_without_a_registry"),
               ("test_terminal_server", "test_runtime_apt_source_is_read_only_and_updates_without_replacing_the_container")}


def _name(node):
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


# The strings of a call's arguments, also in lists, tuples and calls among them, such as cli.Step(("mcpo",), ("build",)).
def _strings(call):
    found = set()
    for argument in (*call.args, *(keyword.value for keyword in call.keywords)):
        for node in (argument.elts if isinstance(argument, (ast.List, ast.Tuple)) else (argument,)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(node.value)
            elif isinstance(node, ast.Call):
                found |= _strings(node)
    return found


# The functions of a test module (by their nesting, outermost first) that build an image with docker build or Compose
# outside a builder of its TestImage objects: loaf test builds those images before the suites.
def image_builds(source):
    builders, found = set(), []

    def visit(node, functions):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Call) and _name(child.func) == "TestImage":
                # Whatever the declaration names or holds builds the image: its functions and lambdas.
                builders.update(inner.id for inner in ast.walk(child) if isinstance(inner, ast.Name))
                continue
            inner = (*functions, child.name) if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else functions
            if isinstance(child, ast.Call):
                strings, name = _strings(child), _name(child.func)
                if "build" in strings and (name in ("docker", "compose_command") or "docker" in strings):
                    found.append(inner)
            visit(child, inner)

    visit(ast.parse(source), ())
    return [functions for functions in found if not builders & set(functions)]


# VER-1
class RegistrationTests(unittest.TestCase):
    # Every test maps to exactly one group, and its part is a known one.
    def test_every_test_has_one_group_and_a_known_part(self):
        for test in checkout_tests():
            with self.subTest(test=test.id()):
                self.assertIsNotNone(testgroups.find_group(type(test)), "Name the module or class in testgroups.py.")
                self.assertIn(testgroups.part_of(test), testgroups.PART_NAMES)

    # Every selector names a module or class that exists, and a selector is in one group only.
    def test_every_selector_names_a_test(self):
        selectors = [selector for group in testgroups.GROUPS for selector in group.selectors]
        self.assertEqual(len(selectors), len(set(selectors)))
        for selector in selectors:
            with self.subTest(selector=selector):
                module, _, name = selector.partition(".")
                self.assertTrue((TESTS / f"{module}.py").is_file())
                if name:
                    self.assertTrue(isinstance(getattr(importlib.import_module(f"tests.{module}"), name, None), type))

    # No test module switches its tests with a RUN_..._TESTS variable any more: parts do.
    def test_no_test_reads_a_switch(self):
        switch = re.compile(r"RUN_[A-Z_]+_TESTS")
        for path in sorted(TESTS.rglob("*.py")):
            with self.subTest(path=path.name):
                self.assertIsNone(switch.search(path.read_text(encoding="utf-8")))

    # The image builds of the test modules are test images that loaf test builds before the suites (VER-4); only thin
    # layers stay in the tests.
    def test_test_images_are_built_before_the_suites(self):
        for path in sorted(TESTS.glob("test_*.py")):
            source = path.read_text(encoding="utf-8")
            # A module that names no build step builds no image; parsing only the others keeps the check fast.
            if '"build"' not in source:
                continue
            with self.subTest(module=path.stem):
                builds = [functions for functions in image_builds(source)
                          if not any((path.stem, name) in THIN_BUILDS for name in functions)]
                self.assertEqual(builds, [], "Declare the image as a TestImage and the test with @images.")
        sample = """\
class Tests:
    @classmethod
    def setUpClass(cls):
        docker("build", "--tag", "a", ".")
    def test_a(self):
        compose_command(compose, cli.Step(("mcpo",), ("build", "mcpo")))
        self.loaf("build")
def build(tag):
    command(["docker", "build", "--tag", tag, "."])
IMAGE = TestImage("Image", build)
OTHER = TestImage("Other", lambda tag: subprocess.run(["docker", "build", "--tag", tag, "."]))
"""
        self.assertEqual(image_builds(sample), [("setUpClass",), ("test_a",)])

    # Each part has its badge in the README, and no other badge is left.
    def test_each_part_has_a_badge(self):
        self.assertEqual(list(badges.BADGES), list(testgroups.PART_NAMES))
        self.assertEqual(badges.BADGE_LINK.findall((ROOT / "README.md").read_text(encoding="utf-8")),
                         list(testgroups.PART_NAMES))
        for part in testgroups.PART_NAMES:
            self.assertTrue((ROOT / f"docs/badges/{part}.svg").is_file(), part)

    # The words of loaf test are distinct: parts, groups, last and failed.
    def test_the_words_of_loaf_test_are_distinct(self):
        words = [*cli.TEST_PARTS, *testgroups.GROUP_IDS, cli.TEST_LAST, cli.TEST_FAILED]
        self.assertEqual(len(words), len(set(words)))
        self.assertFalse([word for word in words if word.startswith("test_")])
        self.assertEqual(testgroups.PART_NAMES[0], testgroups.BASELINE)


# The decorator puts a method or class into a part; a resource part skips at call time unless it is enabled.
class OptionalTests(unittest.TestCase):
    def run_case(self, case, enabled=()):
        with patch.object(testgroups, "ENABLED", set(enabled)):
            return unittest.TextTestRunner(stream=io.StringIO()).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(case))

    def test_a_method_and_a_class_get_their_part(self):
        class Mixed(unittest.TestCase):
            @optional("extended")
            def test_slow(self): pass

            def test_plain(self): pass

        @optional("gpu")
        class Gpu(unittest.TestCase):
            def test_a(self): pass

        self.assertEqual(testgroups.part_of(Mixed("test_slow")), "extended")
        self.assertEqual(testgroups.part_of(Mixed("test_plain")), testgroups.BASELINE)
        self.assertEqual(testgroups.part_of(Gpu("test_a")), "gpu")
        self.assertEqual(self.run_case(Mixed).testsRun, 2)
        self.assertFalse(self.run_case(Mixed).skipped)
        with self.assertRaises(ValueError):
            optional("baseline")
        with self.assertRaises(ValueError):
            optional("docker-tests")

    def test_a_resource_part_skips_unless_enabled(self):
        calls = []

        @optional("docker")
        class Docker(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                calls.append("setUpClass")

            def setUp(self):
                calls.append("setUp")

            def test_a(self):
                calls.append("test_a")

        class Methods(unittest.IsolatedAsyncioTestCase):
            @optional("network")
            async def test_online(self):
                await asyncio.sleep(0)
                calls.append("online")

        result = self.run_case(Docker)
        self.assertEqual([reason for _, reason in result.skipped], ["Run: loaf test docker test_testgroups.Docker"])
        self.assertEqual(calls, [])
        self.assertTrue(testing.class_fixture(Docker))
        result = self.run_case(Docker, {"docker"})
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(calls, ["setUpClass", "setUp", "test_a"])

        result = self.run_case(Methods)
        self.assertEqual([reason for _, reason in result.skipped],
                         ["Run: loaf test network test_testgroups.Methods.test_online"])
        self.assertTrue(self.run_case(Methods, {"network"}).wasSuccessful())
        self.assertEqual(calls[-1], "online")

    # A class without a fixture of its own keeps none: the runner may run its tests side by side.
    def test_a_resource_class_without_a_fixture_gets_none(self):
        @optional("cpu")
        class Cpu(unittest.TestCase):
            def test_a(self): pass

        self.assertFalse(testing.class_fixture(Cpu))
        self.assertTrue(testing.parallel_eligible(Cpu("test_a")))


if __name__ == "__main__":
    unittest.main()
