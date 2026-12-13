"""Exercise the real document pipeline and the boundaries of drawing recognition."""
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from PIL import Image

from app import FIXTURES, app
import document_extract as de
from document_review import compare_documents
import scan_reference as scan

DRAWINGS = {"Вал 1": "drawing", "Вал 2": "val2", "Корпус 1": "housing1", "Корпус 2": "housing2"}


@pytest.mark.parametrize("actual", DRAWINGS)
@pytest.mark.parametrize("selected", DRAWINGS)
def test_every_part_against_every_title_block(actual, selected):
    result = compare_documents(FIXTURES / (DRAWINGS[actual]+".pdf"), FIXTURES / "original.docx", selected)
    part = result["fields"]["part"]
    assert part["pdf"]["value"] == actual
    assert part["docx"]["value"] == selected
    assert part["status"] == result["status"] == ("ok" if actual == selected else "conflict")


@pytest.mark.parametrize("clause,field,status", [
    ("рис 1", "execution", "missing"),
    ("исполнение 0000 рис 1", "execution", "unreadable"),
    ("исполнение 00А рис 1", "execution", "unreadable"),
    ("исполнение ? рис 1", "execution", "unreadable"),
    ("исполнение 00, исполнение 01 рис 1", "execution", "unreadable"),
    ("исполнение 00, исполнение 0 рис 1", "execution", "ok"),
    ("исполнение № 1 рисунок № 2", "figure", "ok"),
    ("исполнение: 00 рис. 1", "execution", "ok"),
    ("исполнение 00 рис 1, рис 2", "figure", "unreadable"),
    ("исполнение 00 рис 1, рисунок 01", "figure", "ok"),
    ("исполнение 00 рис 1а", "figure", "unreadable"),
    ("исполнение 00 рис 12345", "figure", "unreadable"),
    ("исполнение 00 риск 1", "figure", "missing"),
    ("исполнение 00 рис 1. Материал: ВЧ45. Материал: СЧ20", "material", "unreadable"),
    ("исполнение 00 рис 1. Материал: сталь 45 или ВЧ45", "material", "unreadable"),
    ("исполнение 00 рис 1. Материал: Ст.38Х2МЮА ГОСТ 4543–71", "material", "ok"),
    ("исполнение 00 рис 1. Материал: Сталь 38Х2МЮА ГОСТ 4543-2016", "material", "conflict"),
    ("исполнение 00 рис 1. Материал: Сталь 38Х2МЮА ГОСТ ?", "material", "unreadable"),
])
def test_changed_request(tmp_path, clause, field, status):
    doc = Document()
    doc.add_paragraph("Чертеж Вал 1 — " + clause)
    path = tmp_path / "spec.docx"
    doc.save(path)
    result = compare_documents(FIXTURES / "drawing.pdf", path, "Вал 1")
    assert result["fields"][field]["status"] == status
    assert (result["status"] == "ok") == (status == "ok")


@pytest.mark.parametrize("suffix", ["0", "1", "А", "-01", " – 01", "—2", "−03", "‑04", "_B"])
def test_other_designation_does_not_select_base(tmp_path, suffix):
    doc = Document()
    doc.add_paragraph("Вал 1" + suffix + " исполнение 01 рис 2")
    path = tmp_path / "spec.docx"
    doc.save(path)
    with pytest.raises(de.DocumentError, match="не найдена"):
        de.extract_request(path, "Вал 1")


@pytest.mark.parametrize("dx,dy,page,text,expected", [
    (3, 0, 1, "1", None), (4, 0, 1, "1", 1), (119, 0, 1, "2", 2),
    (120, 0, 1, "2", None), (5, .99, 1, "3", 3), (5, 1, 1, "3", None),
    (5, -1, 1, "4", None), (5, 0, 2, "1", None), (5, 0, 1, "0", None),
    (5, 0, 1, "99", 99), (5, 0, 1, "100", None), (5, 0, 1, "М6", None),
])
def test_figure_column_and_row(dx, dy, page, text, expected):
    native = {"identified_variants": [dict(page=1, text="Вал 1", bbox=[100,100,150,110])],
              "dimension_candidates": [dict(page=page, context=text, bbox=[150+dx,100+dy,160+dx,110+dy])]}
    execution, figure, codes = de.find_variant(native, (1000,1000), "Вал 1", "00")
    assert execution.value == "00" and codes == ["00"]
    assert figure.value == expected


@pytest.mark.parametrize("region", ["part", "material", "table"])
@pytest.mark.parametrize("delta", [0, 16, 17, 255])
def test_scan_single_pixel_threshold(monkeypatch, region, delta):
    original = {k: Image.new("L", (10,10), 0) for k in ("part", "material", "table")}
    actual = {k: v.copy() for k,v in original.items()}
    actual[region].putpixel((7,8), delta)
    monkeypatch.setattr(scan, "render_regions", lambda path, regions: path)
    assert scan.matching_regions(actual, original, {}) == set(original) - ({region} if delta > 16 else set())


@pytest.mark.parametrize("box", [None, {}, [], [1,2,3], [1,2,3,4,5], [True,0,4,4],
    [0,0,"1",1], [0,0,1,None], [-1,0,1,1], [0,-1,1,1], [1,0,1,1], [0,1,1,1],
    [3,0,2,4], [0,4,3,2], [0,0,102,4], [0,0,5,202], [0,0,10**500,4],
    [0,0,float("inf"),1], [0,0,1,float("nan")]])
def test_invalid_preview_never_calls_renderer(monkeypatch, box, tmp_path):
    monkeypatch.setattr(de, "sheet_size", lambda path: (100,200))
    with pytest.raises(de.DocumentError):
        de.render_evidence(None, box, tmp_path)


@pytest.mark.parametrize("data", [b"", b"not a docx", b"PK", None])
def test_unreadable_docx_returns_client_error(data):
    stream = BytesIO()
    if data is None:
        with ZipFile(stream, "w") as z:
            z.writestr("readme.txt", "not Word")
        stream.seek(0)
    else:
        stream.write(data)
        stream.seek(0)
    with (FIXTURES / "drawing.pdf").open("rb") as pdf:
        result = app.test_client().post("/api/review/documents", data={
            "drawing": pdf, "request": (stream, "request.docx"), "part": "Вал 1"})
    assert result.status_code == 400 and result.json["error"]
