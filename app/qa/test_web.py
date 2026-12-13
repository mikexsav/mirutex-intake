import json
import unittest
from pathlib import Path

from app import MAX_REQUEST_BYTES, app

ROOT = Path(__file__).resolve().parents[1]


class ReviewWebTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.packet = json.loads((ROOT / "val-1.json").read_text(encoding="utf-8"))

    def review(self, content):
        return self.client.post("/api/review", json={"mode": "cowork", "content": content})

    def test_home_health_and_assets(self):
        with self.client.get("/") as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("Сверка инженерных документов", response.get_data(as_text=True))
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        with self.client.get("/static/app.js") as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/healthz").json, {"status": "ok"})

    def test_shaft_example_matches_rechecking_export(self):
        sample = self.client.get("/api/examples/shaft").json
        report = sample["report"]
        self.assertEqual(report["status"], "ready_for_review")
        self.assertEqual(report["metrics"]["matched"], 3)
        self.assertEqual(report["metrics"]["blocking"], 0)
        self.assertIn("ГОСТ 4543-71", str(report["fields"]["material_standard"]))
        self.assertEqual(self.review(sample["content"]).json, report)

    def test_markdown_conflict_keeps_both_sources(self):
        sample = self.client.get("/api/examples/conflict").json
        report = self.review(sample["content"]).json
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["metrics"]["blocking"], 1)
        rows = report["fields"]["material"]
        self.assertEqual([row["value"] for row in rows], ["45", "40Х"])
        self.assertTrue(rows[0]["reference"].startswith("Учебный чертёж"))
        self.assertTrue(rows[1]["reference"].startswith("Учебный заказ"))

    def test_two_team_exports_and_swapped_sources(self):
        payload = {"mode": "team"}
        for source in ("drawing", "request"):
            payload[source] = json.dumps(
                {"evidence": [entry for entry in self.packet["evidence"] if entry["source"] == source]}
            )
        response = self.client.post("/api/review", json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "ready_for_review")
        payload["drawing"], payload["request"] = payload["request"], payload["drawing"]
        response = self.client.post("/api/review", json=payload)
        self.assertEqual(response.status_code, 400)
        self.assertIn("source=drawing", response.json["error"])

    def test_missing_and_unreadable_required_values_block(self):
        self.packet["evidence"][2]["value"] = None
        self.packet["evidence"].pop()
        self.packet["status"] = "ready_for_review"
        report = self.review(json.dumps(self.packet)).json
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["metrics"]["blocking"], 2)
        self.assertEqual({issue["type"] for issue in report["issues"]}, {"missing", "unreadable"})

    def test_revision_conflict_and_single_source_standard(self):
        self.packet["evidence"].extend([
            {"field": "drawing_revision", "source": "drawing", "reference": "Чертёж, штамп", "value": "Б"},
            {"field": "drawing_revision", "source": "request", "reference": "ТЗ, п. 1", "value": "А"},
            {"field": "material_standard", "source": "drawing", "reference": "Чертёж, штамп", "value": "ГОСТ"},
        ])
        report = self.review(json.dumps(self.packet)).json
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["issues"][0]["field"], "drawing_revision")
        self.assertIn("Стандарт материала", " ".join(report["warnings"]))

    def test_identical_extractions_count_once(self):
        self.packet["evidence"].append(self.packet["evidence"][0])
        report = self.review(json.dumps(self.packet)).json
        self.assertEqual(report["metrics"]["evidence"], 5)

    def test_invalid_inputs_return_useful_errors(self):
        for value in (
            "{",
            '{"evidence":[],"evidence":[]}',
            '{"evidence":[{"field":"detail","source":"drawing","reference":" ","value":"Вал 1"}]}',
            '{"evidence":[{"field":"detail","source":"drawing","reference":"лист 1","value":"\\ud800"}]}',
            '```json\n{"evidence":[]}\n```\n```json\n{"evidence":[]}\n```',
        ):
            with self.subTest(value=value):
                response = self.review(value)
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json["error"])

    def test_bad_content_type_oversized_body_and_unknown_route(self):
        self.assertEqual(self.client.post("/api/review", data="{}").status_code, 415)
        response = self.client.post(
            "/api/review", content_type="application/json", data=b"x" * (MAX_REQUEST_BYTES + 1),
        )
        self.assertEqual(response.status_code, 413)
        self.assertIn("512", response.json["error"])
        self.assertEqual(self.client.get("/api/examples/missing").status_code, 404)


if __name__ == "__main__":
    unittest.main()
