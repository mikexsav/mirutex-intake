import json
from pathlib import Path

from app import app

ROOT = Path(__file__).resolve().parents[2]


def test_model_disagreement_blocks_even_when_model_is_internally_consistent():
    folder = ROOT / "tests" / "acceptance" / "fixtures"
    sample = json.loads((ROOT / "platform" / "intake-val-1-v2.json").read_text())
    for incorrect in (False, True):
        if incorrect:
            for row in sample["evidence"]:
                if row["field"] == "detail":
                    row["value"] = "Вал 2"
        with (folder / "drawing.pdf").open("rb") as pdf, (folder / "original.docx").open("rb") as docx:
            result = app.test_client().post("/api/review/documents", data={
                "drawing": pdf, "request": docx, "part": "Вал 1", "cowork": json.dumps(sample),
            })
        assert result.status_code == 200
        assert result.json["status"] == ("blocked" if incorrect else "ready_for_review")
        assert bool(result.json["cowork"]["differences"]) == incorrect
