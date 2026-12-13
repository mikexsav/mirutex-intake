"""Release checks outside the original presentation benchmark."""
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from PIL import Image

from app import app, FIXTURES
from document_extract import DocumentError, extract_request
from modules.parser_reconciliation.reconcile import reconcile, Status, Verdict
import scan_reference


@pytest.mark.parametrize("left,right", [
    ("Острые кромки притупить", "Острые кромки не притупить"),
    ("Нагреть до +20 градусов", "Нагреть до -20 градусов"),
    ("Длина 20, ширина 30", "Длина 30, ширина 20"),
    ("1.25 мм на сторону", "2.25 мм на сторону"),
])
def test_requirements_are_not_auto_merged(left, right):
    doc = {"designation": "Вал 1", "name": "Вал", "material": "Сталь 45"}
    result = reconcile({"document": doc, "requirements": [left]},
                       {"document": doc, "requirements": [right]})
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert result.merged()["unresolved"] and not result.merged()["requirements"]


@pytest.mark.parametrize("field,a,b", [
    ("mass_kg", "нет", "неясно"), ("sheets", True, 1),
    ("designation", "Вал 1", "Вал 1 - 01"),
])
def test_no_false_match(field, a, b):
    result = reconcile({"document": {field:a}}, {"document": {field:b}})
    assert next(f for f in result.findings if f.key == field).status == Status.CONFLICT


def test_ambiguous_clause(tmp_path):
    doc = Document()
    doc.add_paragraph("Вал 1 и Вал 2, исполнение 01 рис 2")
    path = tmp_path / "test.docx"
    doc.save(path)
    with pytest.raises(DocumentError, match="Разделите"):
        extract_request(path, "Вал 1")


def test_duplicate_docx_parts(tmp_path):
    path = tmp_path / "test.docx"
    with ZipFile(path, "w") as z:
        z.writestr("word/document.xml", "a")
        with pytest.warns(UserWarning):
            z.writestr("word/document.xml", "b")
    with pytest.raises(DocumentError, match="повторяющиеся"):
        extract_request(path, "Вал 1")


def test_ambiguous_request():
    response = app.test_client().post("/api/review/documents", data={
        "part": ["Вал 1", "Вал 2"], "drawing": (BytesIO(b"pdf"), "a.pdf"),
        "request": (BytesIO(b"docx"), "b.docx")})
    assert response.status_code == 400 and "одна выбранная" in response.json["error"]


def test_reference_refresh_and_upload_isolation(tmp_path, monkeypatch):
    source = tmp_path / "original"
    source.write_bytes(b"0")
    upload = tmp_path / "new"
    upload.write_bytes(b"0")
    calls = []
    def render(path, _):
        calls.append(path)
        return {"part": Image.new("L", (2,2), int(path.read_bytes()))}
    monkeypatch.setattr(scan_reference, "render_regions", render)
    assert scan_reference.matching_regions(upload, source, {}) == {"part"}
    upload.write_bytes(b"50")
    assert not scan_reference.matching_regions(upload, source, {})
    source.write_bytes(b"50")
    assert scan_reference.matching_regions(upload, source, {}) == {"part"}
    assert calls.count(upload) == 3 and calls.count(source) == 2


@pytest.mark.parametrize("pdf,part,export,expected", [
    ("drawing.pdf", "Вал 1", "intake-val-1-v2.json", "ready_for_review"),
    ("housing2.pdf", "Корпус 1", "intake-housing-mismatch-v2.json", "blocked"),
])
def test_recorded_cowork_response(pdf, part, export, expected):
    content = (FIXTURES.parents[2] / "platform" / export).read_text()
    with (FIXTURES/pdf).open("rb") as drawing, (FIXTURES/"original.docx").open("rb") as request:
        response = app.test_client().post("/api/review/documents", data={
            "part":part, "drawing":drawing, "request":request, "cowork":content})
    assert response.status_code == 200 and response.json["status"] == expected
    assert not response.json["cowork"]["differences"]
