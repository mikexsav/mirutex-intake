import unittest
from reconcile import (parse_dimension_text, reconcile, canon_text, Status, Severity, Verdict)


class TestParse(unittest.TestCase):
    def test_fit_with_deviations(self):
        d = parse_dimension_text("Ø40k6(+0,018 +0,002)")
        self.assertEqual((d.type, d.nominal, d.fit, d.upper, d.lower), ("diameter", 40, "k6", 0.018, 0.002))

    def test_single_minus(self):
        d = parse_dimension_text("141,9-0,2")
        self.assertEqual((d.type, d.nominal, d.upper, d.lower), ("linear", 141.9, 0.0, -0.2))

    def test_plus_minus(self):
        d = parse_dimension_text("50±0,1")
        self.assertEqual((d.upper, d.lower), (0.1, -0.1))

    def test_thread_cyrillic(self):
        d = parse_dimension_text("М8-6Н")          # кириллица
        self.assertEqual((d.type, d.nominal, d.fit), ("thread", 8, "6H"))

    def test_thread_pitch(self):
        d = parse_dimension_text("M39х1,5-6g")
        self.assertEqual((d.nominal, d.pitch, d.fit), (39, 1.5, "6g"))

    def test_chamfer(self):
        d = parse_dimension_text("2,5х45°")
        self.assertEqual((d.type, d.nominal, d.angle), ("chamfer", 2.5, 45))

    def test_homoglyphs(self):
        self.assertEqual(canon_text("Сталь 38X2MЮA"), canon_text("Сталь 38Х2МЮА"))


def run(a, b):
    return reconcile({"document": a.get("doc", {}), **a}, {"document": b.get("doc", {}), **b})


BASE = {"designation": "Вал 2", "name": "Вал", "material": "Сталь 45"}


class TestReconcile(unittest.TestCase):
    def test_identical_ok(self):
        x = {"doc": BASE, "dimensions": ["Ø40k6", "100"], "roughness": ["Ra 3,2"]}
        self.assertEqual(run(x, x).verdict, Verdict.OK)

    def test_tolerance_conflict_is_critical(self):
        r = run({"doc": BASE, "dimensions": ["Ø45k6(+0,018 +0,002)"]},
                {"doc": BASE, "dimensions": ["Ø45k6(+0,018 +0,02)"]})
        self.assertEqual(r.verdict, Verdict.CRITICAL)
        f = [f for f in r.findings if f.section == "dimensions"][0]
        self.assertEqual((f.status, f.severity), (Status.CONFLICT, Severity.CRITICAL))

    def test_material_conflict_critical(self):
        r = run({"doc": BASE}, {"doc": {**BASE, "material": "Сталь 40Х"}})
        self.assertEqual(r.verdict, Verdict.CRITICAL)

    def test_missing_dimension(self):
        r = run({"doc": BASE, "dimensions": ["Ø40k6", "Ø20h7"]},
                {"doc": BASE, "dimensions": ["Ø40k6"]})
        self.assertIn(Status.ONLY_A, [f.status for f in r.findings])
        self.assertEqual(r.verdict, Verdict.NEEDS_REVIEW)

    def test_partial_tolerance_is_ok(self):
        r = run({"doc": BASE, "dimensions": ["Ø35h8(-0,039)"]},
                {"doc": BASE, "dimensions": [{"type": "diameter", "nominal": 35, "fit": "h8"}]})
        self.assertEqual(r.verdict, Verdict.OK)
        self.assertEqual(r.merged()["dimensions"][0]["lower"], -0.039)

    def test_misread_digit_paired_as_conflict(self):
        r = run({"doc": BASE, "dimensions": ["65,4"]}, {"doc": BASE, "dimensions": ["65,1"]})
        f = [f for f in r.findings if f.section == "dimensions"]
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].status, Status.CONFLICT)

    def test_required_missing_both(self):
        r = run({"doc": {"name": "Вал"}}, {"doc": {"name": "Вал"}})
        self.assertEqual(r.verdict, Verdict.CRITICAL)

    def test_requirement_number_changed(self):
        r = run({"doc": BASE, "requirements": ["Азотировать h0,35мм"]},
                {"doc": BASE, "requirements": ["Азотировать h0,25мм"]})
        self.assertEqual([f.status for f in r.findings if f.section == "requirements"], [Status.CONFLICT])


if __name__ == "__main__":
    unittest.main()
