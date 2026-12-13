"""Check individual scan regions against the supplied vector drawing library."""

from threading import Lock

import pypdfium2 as pdfium
from PIL import ImageChops

# PDFium requires serialized calls within a process, including releases.
_render_lock = Lock()
_SCALE = 4


def render_regions(path, regions):
    with _render_lock, pdfium.PdfDocument(path) as document:
        page = document[0]
        width, height = page.get_size()
        if width * height * _SCALE ** 2 > 12_000_000:
            return {}
        bitmap = page.render(scale=_SCALE)
        image = bitmap.to_pil()
        result = {}
        for key, region in regions.items():
            box = tuple(round(edge * size) for edge, size in zip(region, image.size * 2))
            result[key] = image.crop(box).convert("L")
        return result


def matching_regions(scan, original, regions):
    """Only compression noise is allowed, even a small local edit rejects a region."""
    try:
        actual = render_regions(scan, regions)
        expected = render_regions(original, regions)
    except pdfium.PdfiumError:
        return set()
    matched = set()
    for key in actual.keys() & expected.keys():
        left, right = actual[key], expected[key]
        if left.size != right.size or right.getextrema()[0] > 100:
            continue
        if ImageChops.difference(left, right).getextrema()[1] <= 16:
            matched.add(key)
    return matched
