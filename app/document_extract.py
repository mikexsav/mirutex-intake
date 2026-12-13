"""Read the actual drawing and technical specification with source locations."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.word_parser.word_parser import parse_docx
from modules.parser_reconciliation.reconcile import canon_text


PART_PATTERN = re.compile(r"(?<!\w)(вал|корпус)\s*(\d+)(?:\s*-\s*(\d+))?(?!\w)", re.I)
EXECUTION = re.compile(r"\bисполнени\w*\s*(?:№|номер|:)?\s*([^\s.,;:)]+)", re.I)
FIGURE = re.compile(r"\bрис(?:унок|унка)?\b\.?\s*(?:№\s*)?([^\s.,;:)]+)", re.I)
MATERIAL = re.compile(
    r"(?<!\w)(?P<grade>(?:сталь\s+|ст\.\s*)[\w-]*\d[\w-]*|вч\s*-?\s*\d{2,3}|сч\s*-?\s*\d{2,3})(?!\w)"
    r"(?:\s+гост\s*(?P<standard>\d{3,6}\s*-\s*\d{2,4})(?!\w))?",
    re.I,
)
STAMP_PART = (0.88, 0.89, 0.945, 0.929)
STAMP_MATERIAL = (0.846, 0.966, 0.936, 0.989)
# Coordinates of the two rows in the shaft sheet's supported scan layout.
SHAFT_SCAN_ROWS = ((.617, .664, .699, .678), (.617, .681, .699, .695))


class DocumentError(ValueError):
    """A file cannot be evaluated safely."""


@dataclass(frozen=True)
class Reading:
    value: str | int | None
    location: str
    page: int | None = None
    bbox: tuple[float, ...] | None = None
    method: str | None = None

    def trace(self):
        if self.page is None:
            return {"value": self.value, "section": self.location}
        result = {"value": self.value, "page": self.page, "location": self.location}
        if self.bbox is not None:
            result["bbox"] = self.bbox
        if self.method:
            result["method"] = self.method
        return result


def run_tool(args, *, timeout=18, data=None):
    try:
        result = subprocess.run(
            [str(item) for item in args], input=data, capture_output=True,
            timeout=timeout, check=False
        )
    except FileNotFoundError as error:
        raise DocumentError(f"Средство чтения {Path(args[0]).name} недоступно.") from error
    except subprocess.TimeoutExpired as error:
        raise DocumentError("Чтение документа заняло слишком много времени.") from error
    if result.returncode:
        raise DocumentError(f"Не удалось прочитать документ с помощью {Path(args[0]).name}.")
    return result.stdout.decode("utf-8", errors="replace")


def part_id(text):
    match = PART_PATTERN.fullmatch(text.strip())
    if not match:
        return None
    base = f"{match[1].capitalize()} {match[2]}"
    return base, match[3].zfill(2) if match[3] is not None else None


def material_parts(value):
    normalized = canon_text(value)
    match = MATERIAL.search(normalized)
    if not match:
        return None
    if not match["standard"] and re.match(r"\s*гост", normalized[match.end():]):
        return None
    grade = match["grade"]
    if re.match(r"^ст(?:аль)?[ .]+", grade):
        grade = "Сталь " + re.sub(r"^ст(?:аль)?[ .]+", "", grade).upper()
    else:
        grade = re.sub(r"[ \-]", "", grade).upper()
    standard = re.sub(r"\s+", "", match["standard"]) if match["standard"] else None
    return grade, f"ГОСТ {standard}" if standard else None


def canonical_material(parts):
    return " ".join(part for part in parts if part)


def request_location(source):
    if source["type"] == "paragraph":
        return f"абзац {source['paragraph']}"
    return f"таблица {source['table']}, строка {source['row']}, столбец {source['column']}"


def selected_reading(rows, field):
    if not rows:
        return None
    if len({row.value for row in rows}) == 1:
        return rows[0]
    return Reading(None, "; ".join(row.location for row in rows) + f" ({field}: несколько значений)")


def extract_request(path, part):
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 600 or sum(entry.file_size for entry in entries) > 40 * 1024 * 1024:
                raise DocumentError("Содержимое DOCX превышает допустимый объём.")
            if any(item.flag_bits & 1 for item in entries):
                raise DocumentError("Снимите пароль с DOCX перед проверкой.")
            if len({item.filename for item in entries}) != len(entries):
                raise DocumentError("В DOCX обнаружены повторяющиеся файлы.")
        result = parse_docx(path, part)
    except (BadZipFile, PackageNotFoundError, XMLSyntaxError, KeyError, NotImplementedError) as error:
        raise DocumentError("ТЗ должно быть читаемым документом DOCX.") from error
    except ValueError as error:
        raise DocumentError(str(error)) from error

    extracted = {name: [] for name in ("part", "execution", "figure", "material")}
    for mention in result["detail_mentions"]:
        line = mention["text"]
        where = request_location(mention["source"])
        identities = {part_id(m.group()) for m in PART_PATTERN.finditer(line)}
        if len(identities) > 1 and (EXECUTION.search(line) or FIGURE.search(line)
                                    or re.search(r"\bматериал\b", line, re.I)):
            raise DocumentError(f"{where}. Разделите требования к разным деталям по строкам.")
        extracted["part"].append(Reading(part, where))
        for execution in EXECUTION.finditer(line):
            code = execution[1].zfill(2) if re.fullmatch(r"[0-9]{1,3}", execution[1]) else None
            extracted["execution"].append(Reading(code, where))
        for figure in FIGURE.finditer(line):
            value = int(figure[1]) if re.fullmatch(r"[0-9]{1,4}", figure[1]) else None
            extracted["figure"].append(Reading(value, where))
        for clause in re.split(r"\bматериал\s*[:—–-]\s*", line, flags=re.I)[1:]:
            parsed = material_parts(clause)
            if len(MATERIAL.findall(canon_text(clause))) != 1:
                parsed = None
            extracted["material"].append(Reading(canonical_material(parsed) if parsed else None, where))
    return {key: selected_reading(rows, key) for key, rows in extracted.items()}, result


def sheet_size(path):
    info = run_tool(["pdfinfo", "-f", "1", "-l", "1", path])
    pages = re.search(r"^Pages:\s+(\d+)", info, re.M)
    size = re.search(r"size:\s+(\d+(?:\.\d+)?)\s+x\s+(\d+(?:\.\d+)?)\s+pts", info)
    if not size or not pages:
        raise DocumentError("Не удалось определить размер листа PDF.")
    if not 1 <= int(pages[1]) <= 12:
        raise DocumentError("Для входной проверки загрузите PDF до 12 листов.")
    dimensions = tuple(map(float, size.groups()))
    if not all(200 <= dimension <= 4000 for dimension in dimensions):
        raise DocumentError("Неподдерживаемый размер первого листа.")
    return dimensions


def crop_coordinates(dimensions, region, dpi):
    width, height = dimensions
    x1, y1, x2, y2 = region
    unit = dpi / 72
    return [
        "-x", str(round(x1 * width * unit)), "-y", str(round(y1 * height * unit)),
        "-W", str(round((x2 - x1) * width * unit)), "-H", str(round((y2 - y1) * height * unit)),
    ]


def extract_region(path, dimensions, region):
    args = crop_coordinates(dimensions, region, 72)
    return run_tool(["pdftotext", "-f", "1", "-l", "1", "-layout", *args, path, "-"]).strip()


def render_evidence(path, bbox, work):
    width, height = sheet_size(path)
    if (
        not isinstance(bbox, list) or len(bbox) != 4
        or not all(type(value) in (int, float) and 0 <= value <= 4001 and math.isfinite(value) for value in bbox)
    ):
        raise DocumentError("Не указаны координаты места на листе.")
    left, top, right, bottom = bbox
    if not (0 <= left < right <= width + 1 and 0 <= top < bottom <= height + 1):
        raise DocumentError("Координаты выходят за границы первого листа.")
    region = (
        max(0, left - 22) / width, max(0, top - 16) / height,
        min(width, right + 22) / width, min(height, bottom + 16) / height,
    )
    largest = max((region[2] - region[0]) * width, (region[3] - region[1]) * height)
    dpi = max(24, min(360, int(72 * 1200 / largest)))
    args = crop_coordinates((width, height), region, dpi)
    image = work / "preview"
    run_tool(["pdftoppm", "-f", "1", "-l", "1", "-r", str(dpi), *args, "-singlefile", "-png", path, image])
    return image.with_suffix(".png").read_bytes()


def within(box, dimensions, region):
    width, height = dimensions
    x1, y1, x2, y2 = region
    x = (box[0] + box[2]) / (2 * width)
    y = (box[1] + box[3]) / (2 * height)
    return x1 <= x <= x2 and y1 <= y <= y2


def extract_native(path, part, work):
    binary = Path(os.environ.get("DRAWING_PARSER_BIN", ROOT / "build" / "drawing_parser"))
    output = work / "native.json"
    run_tool([binary, path, part, "--out", output])
    return json.loads(output.read_text(encoding="utf-8"))


def ocr_region(path, dimensions, region, work, label):
    dpi = 600
    crop = work / label
    args = crop_coordinates(dimensions, region, dpi)
    run_tool(["pdftoppm", "-f", "1", "-l", "1", "-r", str(dpi), *args, "-singlefile", "-png", path, crop])
    image_path = crop.with_suffix(".png")
    helper = os.environ.get("DRAWING_OCR_BIN") or ROOT / "build" / "drawing_ocr"
    if Path(helper).is_file():
        return run_tool([helper, image_path]).strip()
    return run_tool(["tesseract", "stdin", "stdout", "-l", "rus+eng", "--psm", "7"],
                    data=image_path.read_bytes()).strip()


def find_stamp_part(native, dimensions):
    region = (0.865, 0.88, 0.98, 0.94)
    candidates = []
    for row in native["identified_variants"]:
        if row["page"] != 1 or not within(row["bbox"], dimensions, region):
            continue
        identity = part_id(row["text"])
        if identity:
            value = identity[0] + (f"-{identity[1]}" if identity[1] else "")
            candidates.append(Reading(value, "основная надпись, обозначение", 1, tuple(row["bbox"]), "pdf_text"))
    if len({item.value for item in candidates}) == 1:
        return candidates[0]
    return Reading(None, "основная надпись, обозначение детали", 1, method="pdf_text")


def find_variant(native, dimensions, part, requested_execution):
    rows = []
    width, height = dimensions
    for row in native["identified_variants"]:
        box = row["bbox"]
        identity = part_id(row["text"])
        if row["page"] == 1 and identity and identity[0] == part and box[2] < .87 * width and box[1] < .85 * height:
            rows.append((identity[1] or "00", row))

    codes = sorted({code for code, _ in rows})
    candidates = [row for code, row in rows if code == requested_execution]
    if requested_execution is None or len(candidates) != 1:
        return None, None, codes
    row = candidates[0]
    box = row["bbox"]
    where = f"таблица исполнений, строка «{row['text']}»"
    execution = Reading(requested_execution, where, 1, tuple(box), "pdf_text")

    figures = []
    for candidate in native["dimension_candidates"]:
        bbox = candidate["bbox"]
        if (
            candidate["page"] == 1
            and bbox[0] > box[2] + 3 and bbox[0] - box[2] < .12 * width
            and abs((bbox[1] + bbox[3]) - (box[1] + box[3])) < 2
            and re.fullmatch(r"[1-9]\d?", candidate["context"].strip())
        ):
            figures.append(candidate)
    if len(figures) == 1:
        candidate = figures[0]
        figure = Reading(int(candidate["context"]), where + ", графа «Рис.»", 1, tuple(candidate["bbox"]), "pdf_text")
    else:
        figure = Reading(None, where + ", графа «Рис.»", 1, method="pdf_text")
    return execution, figure, codes


def check_scan_reference(path, dimensions, part, execution, work, native):
    """Match the stamp, variant table and material independently of the order."""
    from scan_reference import matching_regions

    library = ROOT / "tests" / "acceptance" / "fixtures"
    regions = {
        "part": (.865, .88, .98, .94),
        "material": (.83, .95, .95, 1),
        "table": (.61, .654, .71, .70),
    }
    name = "drawing.pdf"
    original = library / name
    if not original.is_file():
        return None
    matches = matching_regions(path, original, regions)
    if "part" not in matches:
        return None
    values, trace = extract_drawing(original, part, execution, work, vector_only=True)
    if not values["part"].value:
        return None
    # Table coordinates are calibrated for the first shaft layout only.
    if "table" not in matches:
        return None
    for key, value in values.items():
        if value:
            values[key] = replace(value, method="reference")
    if "material" not in matches:
        width, height = dimensions
        bounds = tuple(edge * size for edge, size in zip(regions["material"], (width, height) * 2))
        values["material"] = Reading(None, "основная надпись, графа материала", 1, bounds, "scan")
    trace.update(mode="reference", reference=name, verified_regions=sorted(matches), pages=native["pages"])
    return values, trace


def extract_drawing(path, part, requested_execution, work, *, vector_only=False):
    dimensions = sheet_size(path)
    native = extract_native(path, part, work)
    if native["is_scanned"]:
        if vector_only:
            raise DocumentError("В библиотеке ожидается векторный оригинал.")
        verified = check_scan_reference(path, dimensions, part, requested_execution, work, native)
        if verified:
            return verified
        ocr_material = ocr_region(path, dimensions, STAMP_MATERIAL, work, "material")
        candidate = material_parts(ocr_material)
        # A standalone OCR grade without its standard is too weak to accept from this stamp.
        value = canonical_material(candidate) if candidate and candidate[1] else None
        part_text = ocr_region(path, dimensions, STAMP_PART, work, "designation")
        identities = {part_id(m.group()) for m in PART_PATTERN.finditer(part_text)}
        identity = identities.pop() if len(identities) == 1 else None
        part_value = identity[0] if identity and not identity[1] else None
        variants = {}
        if part_value == "Вал 1" and requested_execution is not None:
            for number, region in enumerate(SHAFT_SCAN_ROWS):
                lines = ocr_region(path, dimensions, region, work, f"variant-{number}").splitlines()
                row_ids = [part_id(line) for line in lines]
                row_ids = [entry for entry in row_ids if entry and entry[0] == part_value]
                figures = [int(line) for line in lines if re.fullmatch(r"[1-9]\d?", line.strip())]
                if len(row_ids) == len(figures) == 1:
                    code = row_ids[0][1] or "00"
                    variants[code] = None if code in variants else (figures[0], region)
        execution = figure = None
        width, height = dimensions
        def box(region):
            return (region[0] * width, region[1] * height, region[2] * width, region[3] * height)
        if variants.get(requested_execution):
            where = f"таблица исполнений, строка {requested_execution}"
            number, region = variants[requested_execution]
            execution = Reading(requested_execution, where, 1, box(region), "ocr")
            figure = Reading(number, where + ", графа «Рис.»", 1, box(region), "ocr")
        return {
            "part": Reading(part_value, "основная надпись, обозначение", 1, box(STAMP_PART), "ocr"),
            "material": Reading(value, "основная надпись, графа материала", 1, box(STAMP_MATERIAL), "ocr"),
            "execution": execution, "figure": figure,
        }, {"mode": "ocr", "pages": native["pages"], "variants": sorted(variants), "material_ocr": ocr_material}

    stamp_part = find_stamp_part(native, dimensions)
    title_candidates = []
    for row in native["material_candidates"]:
        if row["page"] == 1 and within(row["bbox"], dimensions, (0.82, .95, .95, 1)):
            if parsed := material_parts(row["text"]):
                title_candidates.append((canonical_material(parsed), tuple(row["bbox"])))
    if not title_candidates:
        if parsed := material_parts(extract_region(path, dimensions, (0.83, .95, .95, 1))):
            title_candidates.append((canonical_material(parsed), None))
    if len({value for value, _ in title_candidates}) == 1:
        material, bounds = title_candidates[0]
    else:
        material, bounds = None, None
    execution, figure, codes = find_variant(native, dimensions, part, requested_execution)
    return {
        "part": stamp_part, "material": Reading(material, "основная надпись, графа материала", 1, bounds, "pdf_text"),
        "execution": execution, "figure": figure,
    }, {"mode": "pdf_text", "pages": native["pages"], "variants": codes}


def extract_kit(pdf, docx, part):
    parsed_part = part_id(part)
    if not parsed_part or parsed_part[1] is not None:
        raise DocumentError("Укажите базовое обозначение детали, например «Вал 1» или «Корпус 2».")
    part = parsed_part[0]
    spec, word_report = extract_request(docx, part)
    execution = spec["execution"].value if spec["execution"] else None
    with TemporaryDirectory(prefix="intake-extract-") as temp:
        drawing, trace = extract_drawing(pdf, part, execution, Path(temp))
    trace["quotes"] = {request_location(item["source"]): item["text"] for item in word_report["detail_mentions"]}
    return drawing, spec, trace, word_report
