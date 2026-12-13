"""Acceptance tests for comparing the drawing and technical specification for Вал 1."""

import argparse
import hashlib
import json
import subprocess
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from xml.etree import ElementTree
from zipfile import ZipFile

from extended_cases import EDITS, SCENARIOS

FIXTURES = Path(__file__).resolve().parent / "fixtures"
DRAWING = FIXTURES / "drawing.pdf"
XML_PATH = "word/document.xml"
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DRAWING_MATERIAL = "Сталь 38Х2МЮА ГОСТ 4543-71"
OTHER_MATERIAL = "Сталь 45 ГОСТ 1050-2013"


@dataclass(frozen=True)
class Case:
    filename: str
    clause: str
    docx_execution: str
    docx_figure: int | None
    status: str = "ok"
    issue: str | None = None
    pdf_execution: str | None = "00"
    pdf_figure: int | None = 1
    docx_material: str | None = None


CASES = (
    Case("original", "исполнение 00 рис 1. Шлицевой конец вала.", "00", 1),
    Case(
        "material_conflict",
        "исполнение 00 рис 1. Шлицевой конец вала. Материал: сталь 45 ГОСТ 1050-2013.",
        "00", 1, "conflict", "material", docx_material=OTHER_MATERIAL,
    ),
    Case(
        "execution_conflict", "исполнение 02 рис 1. Шлицевой конец вала.",
        "02", 1, "conflict", "execution", pdf_execution=None, pdf_figure=None,
    ),
    Case(
        "missing_figure", "исполнение 00. Шлицевой конец вала.",
        "00", None, "missing", "figure",
    ),
    Case(
        "unreadable_figure", "исполнение 00 рис �. Шлицевой конец вала.",
        "00", None, "unreadable", "figure",
    ),
    Case(
        "alternate_execution", "исполнение 01 рис 2. Конец вала по рис. 2.",
        "01", 2, pdf_execution="01", pdf_figure=2,
    ),
)


class FixtureTests(unittest.TestCase):
    def test_original_documents(self):
        manifest = json.loads((FIXTURES / "sha256.json").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest), {
            "drawing.pdf", "val2.pdf", "housing1.pdf", "housing2.pdf",
            "original.docx", "scan_readable.pdf", "scan_masked.pdf",
        })
        for name, expected in manifest.items():
            with self.subTest(file=name):
                contents = (FIXTURES / name).read_bytes()
                self.assertEqual(hashlib.sha256(contents).hexdigest(), expected)
                if name.endswith(".pdf"):
                    self.assertTrue(contents.startswith(b"%PDF-"))
                    self.assertTrue(contents.rstrip().endswith(b"%%EOF"))

    def test_docx_variants_change_only_the_val1_clause(self):
        original_path = FIXTURES / "original.docx"
        original_xml = self.read_xml(original_path)
        old_clause = CASES[0].clause.encode("utf-8")
        self.assertEqual(original_xml.count(old_clause), 1)

        with ZipFile(original_path) as original:
            for case in CASES:
                with self.subTest(case=case.filename):
                    path = FIXTURES / (case.filename + ".docx")
                    self.check_package_members(original, path)
                    xml = self.read_xml(path)
                    self.assertEqual(xml, original_xml.replace(old_clause, case.clause.encode("utf-8"), 1))
                    paragraphs = ElementTree.fromstring(xml).iter(WORD + "p")
                    text = ["".join(node.text or "" for node in p.iter(WORD + "t")) for p in paragraphs]
                    val1 = [paragraph for paragraph in text if paragraph.startswith("Чертеж Вал 1")]
                    self.assertEqual(len(val1), 1)
                    self.assertIn(case.clause, val1[0])

    def test_extended_docx_variants_change_only_the_intended_clause(self):
        source = FIXTURES / "original.docx"
        original_xml = self.read_xml(source)
        with ZipFile(source) as original:
            for name, edit in EDITS.items():
                with self.subTest(file=name):
                    target = FIXTURES / (name + ".docx")
                    self.check_package_members(original, target)
                    xml = self.read_xml(target)
                    old = edit.original.encode("utf-8")
                    self.assertEqual(original_xml.count(old), 1)
                    self.assertEqual(xml, original_xml.replace(old, edit.replacement.encode("utf-8"), 1))
                    root = ElementTree.fromstring(xml)
                    if name == "val2_wrong_standard":
                        paragraphs = (
                            "".join(node.text or "" for node in p.iter(WORD + "t"))
                            for p in root.iter(WORD + "p")
                        )
                        self.assertIn("Чертеж Вал 2. Материал: сталь 38Х2МЮА ГОСТ 4543-71.", paragraphs)

    def check_package_members(self, original, path):
        with ZipFile(path) as mutated:
            self.assertIsNone(mutated.testzip())
            self.assertEqual(original.namelist(), mutated.namelist())
            for name in original.namelist():
                if name != XML_PATH:
                    self.assertEqual(original.read(name), mutated.read(name), name)

    @staticmethod
    def read_xml(path):
        with ZipFile(path) as docx:
            return docx.read(XML_PATH)


class ReconciliationTests(unittest.TestCase):
    command: list[str]
    timeout: int

    def check_case(self, case):
        report = self.run_adapter(DRAWING, case.filename, "Вал 1")
        self.assertEqual(report["status"], case.status)
        self.check_field(report, case, "execution", case.pdf_execution, case.docx_execution)
        self.check_field(report, case, "figure", case.pdf_figure, case.docx_figure)
        self.check_field(report, case, "material", DRAWING_MATERIAL, case.docx_material)

    def run_adapter(self, drawing, spec, part):
        arguments = [
            *self.command, "--pdf", str(drawing),
            "--docx", str(FIXTURES / (spec + ".docx")), "--part", part,
        ]
        try:
            completed = subprocess.run(arguments, capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            self.fail(f"{part}, {spec}: adapter timed out after {self.timeout}s")
        except OSError as error:
            self.fail(f"Cannot start adapter {arguments[0]!r}: {error}")
        errors = completed.stderr.decode("utf-8", errors="replace")
        self.assertEqual(completed.returncode, 0, errors[-500:] or completed.stdout[:400])
        try:
            report = json.loads(completed.stdout.decode("utf-8-sig"))
        except (UnicodeError, ValueError) as error:
            self.fail(f"Expected UTF-8 JSON on stdout: {error}. Output: {completed.stdout[:400]!r}")
        self.assertIsInstance(report, dict, "Expected a JSON report object")
        self.assertIn("status", report, "Report has no status")
        self.assertIsInstance(report.get("fields"), dict, "Report fields must be a JSON object")
        return report

    def check_field(self, report, case, field, pdf_value, docx_value):
        result = self.report_field(report, field)
        if field == case.issue:
            self.assertEqual(result["status"], case.status, field)
        elif field == "material" and docx_value is None:
            self.assertEqual(result["status"], "source_only", field)
        elif pdf_value is not None:
            self.assertEqual(result["status"], "ok", field)

        self.check_source(result["pdf"], "pdf", pdf_value, field, trace=pdf_value is not None)
        self.check_source(
            result["docx"], "docx", docx_value, field,
            trace=docx_value is not None or (case.issue == field and case.status == "unreadable"),
        )

    def report_field(self, report, name):
        result = report["fields"].get(name)
        self.assertIsInstance(result, dict, f"Report field {name!r} must be a JSON object")
        self.assertTrue({"status", "pdf", "docx"} <= result.keys(), f"Incomplete field {name!r}")
        return result

    def check_source(self, result, source, value, field, *, trace):
        if value is None and not trace:
            self.assertIsNone(result, f"{field}.{source}")
            return
        self.assertIsInstance(result, dict, f"{field}.{source}")
        self.assertIn("value", result, f"{field}.{source}")
        self.assertIs(type(result["value"]), type(value), f"{field}.{source}.value type")
        self.assertEqual(result["value"], value, f"{field}.{source}.value")
        if source == "pdf":
            self.assertIs(type(result.get("page")), int, f"{field}.pdf.page type")
            self.assertEqual(result["page"], 1, f"{field}.pdf.page")
            self.assert_location(result, "location", field)
        else:
            self.assert_location(result, "section", field)

    def assert_location(self, result, key, field):
        self.assertIsInstance(result.get(key), str, f"{field}.{key}")
        self.assertTrue(result[key].strip(), f"{field}.{key}")

    def test_original_documents(self):
        self.check_case(CASES[0])

    def test_material_conflict(self):
        self.check_case(CASES[1])

    def test_execution_conflict(self):
        self.check_case(CASES[2])

    def test_missing_field(self):
        self.check_case(CASES[3])

    def test_unreadable_field(self):
        self.check_case(CASES[4])

    def test_alternate_execution(self):
        self.check_case(CASES[5])

    def check_scenario(self, scenario):
        drawing = FIXTURES / (scenario.drawing + ".pdf")
        report = self.run_adapter(drawing, scenario.spec, scenario.part)
        self.assertEqual(report["status"], scenario.status)
        for name, expected in scenario.fields.items():
            with self.subTest(field=name):
                result = self.report_field(report, name)
                self.assertEqual(result["status"], expected.status, name)
                for source in ("pdf", "docx"):
                    value = getattr(expected, source)
                    self.check_source(
                        result[source], source, value, name,
                        trace=value is not None or expected.unreadable_source == source,
                    )


def scenario_test(scenario):
    def test(self):
        self.check_scenario(scenario)
    return test


for scenario in SCENARIOS:
    setattr(ReconciliationTests, "test_extended_" + scenario.name, scenario_test(scenario))


class ReportResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.timings = {}

    def startTest(self, test):
        super().startTest(test)
        self.started = perf_counter()

    def stopTest(self, test):
        self.timings[test] = perf_counter() - self.started
        super().stopTest(test)

    def write_junit(self, path):
        problems = {}
        for kind, entries in (("failure", self.failures), ("error", self.errors), ("skipped", self.skipped)):
            for test, details in entries:
                parent = getattr(test, "test_case", test)
                problems.setdefault(parent, []).append((kind, details))
        counts = {
            kind: str(sum(any(k == kind for k, _ in items) for items in problems.values()))
            for kind in ("failure", "error", "skipped")
        }
        suite = ElementTree.Element(
            "testsuite", name="reconciliation", tests=str(self.testsRun),
            failures=counts["failure"], errors=counts["error"], skipped=counts["skipped"],
            time=f"{sum(self.timings.values()):.3f}",
        )
        for test, elapsed in self.timings.items():
            classname, name = test.id().rsplit(".", 1)
            node = ElementTree.SubElement(suite, "testcase", classname=classname, name=name,
                                          time=f"{elapsed:.3f}")
            for kind, details in problems.get(test, ()):
                safe = "".join(
                    character if character in "\t\n\r"
                    or 0x20 <= ord(character) <= 0xD7FF
                    or 0xE000 <= ord(character) <= 0xFFFD
                    or 0x10000 <= ord(character) <= 0x10FFFF
                    else "\uFFFD"
                    for character in details
                )
                ElementTree.SubElement(node, kind).text = safe
        path.parent.mkdir(parents=True, exist_ok=True)
        ElementTree.indent(suite)
        ElementTree.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)


def main(argv):
    separator = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=30, help="seconds per adapter invocation")
    parser.add_argument("--suite", choices=("all", "legacy", "extended"), default="all")
    parser.add_argument("--junit", type=Path, help="path for the JUnit XML report")
    options = parser.parse_args(argv[:separator])
    command = argv[separator + 1:]
    if separator < len(argv) and not command:
        parser.error("provide the adapter command after --")
    if options.timeout <= 0:
        parser.error("--timeout must be positive")

    loader = unittest.defaultTestLoader
    suite = loader.loadTestsFromTestCase(FixtureTests)
    if command:
        ReconciliationTests.command = command
        ReconciliationTests.timeout = options.timeout
        for name in loader.getTestCaseNames(ReconciliationTests):
            extended = name.startswith("test_extended_")
            if options.suite == "all" or extended == (options.suite == "extended"):
                suite.addTest(ReconciliationTests(name))
    else:
        print("Fixture checks only. Pass -- followed by the adapter command to run acceptance tests.", flush=True)
    result = unittest.TextTestRunner(verbosity=2, resultclass=ReportResult).run(suite)
    if options.junit:
        result.write_junit(options.junit)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
