import argparse
import hashlib
import json
from io import BytesIO
from math import ceil, floor
from pathlib import Path
from zipfile import ZipFile

from extended_cases import EDITS


FIXTURES = Path(__file__).resolve().parent / "fixtures"
XML_PATH = "word/document.xml"
ORIGINAL = "исполнение 00 рис 1. Шлицевой конец вала."
VARIANTS = {
    "material_conflict": "исполнение 00 рис 1. Шлицевой конец вала. Материал: сталь 45 ГОСТ 1050-2013.",
    "execution_conflict": "исполнение 02 рис 1. Шлицевой конец вала.",
    "missing_figure": "исполнение 00. Шлицевой конец вала.",
    "unreadable_figure": "исполнение 00 рис �. Шлицевой конец вала.",
    "alternate_execution": "исполнение 01 рис 2. Конец вала по рис. 2.",
}
SOURCE_FILES = {
    "drawing.pdf": "Вал 1 чертеж.pdf",
    "val2.pdf": "Вал 2 Чертеж.pdf",
    "housing1.pdf": "Корпус 1.pdf",
    "housing2.pdf": "Корпус 2 чертеж.pdf",
    "original.docx": "Техническое задание.docx",
}


def load_source(archive, basename):
    matches = [
        name for name in archive.namelist()
        if not name.startswith("__MACOSX/") and name.rsplit("/", 1)[-1] == basename
    ]
    (name,) = matches
    return archive.read(name)


def mutate_docx(source, target, original, replacement):
    with ZipFile(BytesIO(source)) as input_zip, ZipFile(target, "w") as output_zip:
        xml = input_zip.read(XML_PATH)
        old = original.encode("utf-8")
        if xml.count(old) != 1:
            raise ValueError(f"{target.name}: expected exactly one matching XML fragment")
        for item in input_zip.infolist():
            data = input_zip.read(item)
            if item.filename == XML_PATH:
                data = data.replace(old, replacement.encode("utf-8"), 1)
            output_zip.writestr(item, data)


def make_scan_variants(drawing_path, folder):
    import pypdfium2 as pdfium
    from PIL import ImageDraw
    from pypdf import PdfReader

    with pdfium.PdfDocument(drawing_path) as document:
        page = document[0]
        scale = 4
        image = page.render(scale=scale).to_pil().convert("RGB")
    # The material text, in PDF points measured from the top left of Вал 1.
    left, top, right, bottom = 716, 578, 787, 588
    pixels = (floor(left * scale), floor(top * scale), ceil(right * scale), ceil(bottom * scale))
    masked = image.copy()
    ImageDraw.Draw(masked).rectangle(pixels, fill="black")
    for name, scan in (("scan_readable.pdf", image), ("scan_masked.pdf", masked)):
        file = folder / name
        scan.save(file, "PDF", resolution=72 * scale, creationDate=None, modDate=None, quality=95)
        reader = PdfReader(file)
        if len(reader.pages) != 1 or reader.pages[0].extract_text().strip():
            raise ValueError(f"{name}: expected a single page with no text layer")


def main():
    parser = argparse.ArgumentParser(description="Rebuild the fixtures from the supplied source archive.")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, default=FIXTURES)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.archive, metadata_encoding="utf-8") as archive:
        sources = {target: load_source(archive, name) for target, name in SOURCE_FILES.items()}
    for name, data in sources.items():
        (args.out / name).write_bytes(data)
    spec = sources["original.docx"]
    for name, replacement in VARIANTS.items():
        mutate_docx(spec, args.out / (name + ".docx"), ORIGINAL, replacement)
    for name, edit in EDITS.items():
        mutate_docx(spec, args.out / (name + ".docx"), edit.original, edit.replacement)
    make_scan_variants(args.out / "drawing.pdf", args.out)
    names = [*sources, "scan_readable.pdf", "scan_masked.pdf"]
    manifest = {name: hashlib.sha256((args.out / name).read_bytes()).hexdigest() for name in names}
    (args.out / "sha256.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
