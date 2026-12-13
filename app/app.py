"""HTTP entry point for the Mirutex engineering intake workspace."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from flask import Flask, Response, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from docx.opc.exceptions import PackageNotFoundError

from integrate_intake import decode_json, parse_cowork_export, team_evidence
from review import build_report

ROOT = Path(__file__).resolve().parent
MAX_REQUEST_BYTES = 512 * 1024
MAX_DOCUMENT_BYTES = 12 * 1024 * 1024
FIXTURES = ROOT.parent / "tests" / "acceptance" / "fixtures"
SAMPLE_PATHS = {
    "shaft": ROOT / "val-1.json",
    "conflict": ROOT / "examples" / "cowork-conflict.md",
}
DOCUMENT_SAMPLES = {
    "shaft": ("drawing.pdf", "original.docx", "Вал 1", "Вал 1 чертеж.pdf", "Техническое задание.docx"),
    "conflict": ("drawing.pdf", "material_conflict.docx", "Вал 1", "Вал 1 чертеж.pdf", "ТЗ с учебным конфликтом.docx"),
    "housing": ("housing2.pdf", "original.docx", "Корпус 1", "Корпус 2 чертеж.pdf", "Техническое задание.docx"),
}


def parse_review_request(payload):
    if not isinstance(payload, dict):
        raise ValueError("Запрос должен быть JSON-объектом.")

    mode = payload.get("mode")
    if mode == "cowork":
        content = payload.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Вставьте ответ GigaCowork или выберите файл.")
        return parse_cowork_export(content)

    if mode == "team":
        extracts = []
        for source, label in (("drawing", "чертежа"), ("request", "ТЗ или заказа")):
            extract = payload.get(source)
            if isinstance(extract, str):
                if not extract.strip():
                    raise ValueError(f"Добавьте JSON-выписку из {label}.")
                try:
                    extract = decode_json(extract)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Некорректный JSON выписки из {label}. "
                        f"Строка {error.lineno}, столбец {error.colno}."
                    ) from error
                except ValueError as error:
                    raise ValueError(f"Ошибка в выписке из {label}. {error}") from error
            extracts.extend(team_evidence(extract, source))
        return {"evidence": extracts}

    raise ValueError("Выберите режим cowork или team.")


def document_report(pdf, docx, part, drawing_name, request_name):
    from document_review import as_web_report, compare_documents

    return as_web_report(compare_documents(pdf, docx, part), drawing_name, request_name)


def save_upload(name, extension, folder):
    upload = request.files.get(name)
    if upload is None or not upload.filename:
        raise ValueError(f"Добавьте файл {extension.upper()}.")
    filename = upload.filename.replace("\\", "/").rsplit("/", 1)[-1]
    if not filename.lower().endswith(extension):
        raise ValueError(f"Ожидается файл с расширением {extension}.")
    target = folder / (name + extension)
    upload.save(target)
    if not 0 < target.stat().st_size <= MAX_DOCUMENT_BYTES:
        raise ValueError(f"Файл {extension.upper()} должен быть размером до 12 МБ.")
    return target, filename[:230]


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
    app.json.ensure_ascii = False

    @app.after_request
    def response_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob:; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/healthz")
    def health():
        return jsonify(status="ok")

    @app.get("/api/examples/<name>")
    def example(name):
        path = SAMPLE_PATHS.get(name)
        if path is None:
            return jsonify(error="Пример не найден."), 404
        content = path.read_text(encoding="utf-8")
        packet = parse_cowork_export(content)
        if name == "shaft":
            packet["evidence"].extend(
                decode_json((ROOT / "examples" / "shaft-context.json").read_text(encoding="utf-8"))
            )
            content = json.dumps(packet, ensure_ascii=False, indent=2)
        return jsonify(content=content, report=build_report(packet))

    @app.get("/api/examples/documents/<name>")
    def document_example(name):
        sample = DOCUMENT_SAMPLES.get(name)
        if sample is None:
            return jsonify(error="Пример не найден."), 404
        pdf, docx, part, drawing_name, request_name = sample
        try:
            report = document_report(FIXTURES / pdf, FIXTURES / docx, part, drawing_name, request_name)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(part=part, report=report)

    @app.post("/api/review/preview")
    def preview():
        from document_extract import render_evidence

        request.max_content_length = MAX_DOCUMENT_BYTES + 64 * 1024
        request.max_form_parts = 4
        try:
            bounds = decode_json(request.form.get("bbox", "null"))
            sample = request.form.get("example")
            with TemporaryDirectory(prefix="intake-preview-") as work:
                folder = Path(work)
                if sample:
                    if sample not in DOCUMENT_SAMPLES:
                        return jsonify(error="Пример не найден."), 404
                    pdf = FIXTURES / DOCUMENT_SAMPLES[sample][0]
                else:
                    pdf, _ = save_upload("drawing", ".pdf", folder)
                return Response(render_evidence(pdf, bounds, folder), mimetype="image/png")
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.post("/api/review/documents")
    def review_documents():
        request.max_content_length = MAX_DOCUMENT_BYTES * 2 + MAX_REQUEST_BYTES + 64 * 1024
        request.max_form_parts = 5
        if request.mimetype != "multipart/form-data":
            return jsonify(error="Передайте PDF и DOCX как файлы формы."), 415
        try:
            with TemporaryDirectory(prefix="intake-upload-") as work:
                folder = Path(work)
                if (any(len(request.files.getlist(k)) != 1 for k in ("drawing", "request"))
                        or any(len(request.form.getlist(k)) > 1 for k in ("part", "cowork"))):
                    raise ValueError("Для сверки нужны один PDF, один DOCX и одна выбранная деталь.")
                pdf, drawing_name = save_upload("drawing", ".pdf", folder)
                docx, request_name = save_upload("request", ".docx", folder)
                part = request.form.get("part", "").strip()
                report = document_report(pdf, docx, part, drawing_name, request_name)
                if "cowork" in request.form:
                    from crosscheck import crosscheck
                    report = crosscheck(report, request.form["cowork"])
                return jsonify(report)
        except (BadZipFile, PackageNotFoundError):
            return jsonify(error="ТЗ должно быть читаемым документом DOCX."), 400
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.post("/api/review")
    def review():
        if not request.is_json:
            return jsonify(error="Отправьте запрос с Content-Type application/json."), 415
        try:
            payload = decode_json(request.get_data().decode("utf-8-sig"))
            report = build_report(parse_review_request(payload))
        except json.JSONDecodeError as error:
            return jsonify(error=f"Некорректный JSON. Строка {error.lineno}, столбец {error.colno}."), 400
        except (UnicodeError, RecursionError):
            return jsonify(error="Не удалось прочитать файл. Проверьте UTF-8 и структуру JSON."), 400
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(report)

    @app.errorhandler(HTTPException)
    def http_error(error):
        if not request.path.startswith("/api/"):
            return error
        messages = {
            404: "Адрес API не найден.",
            405: "Этот метод API не поддерживается.",
            413: ("Запрос слишком большой. Допускается до 12 МБ на документ."
                  if request.path in {"/api/review/documents", "/api/review/preview"}
                  else "Запрос слишком большой. Максимальный размер — 512 КБ."),
        }
        return jsonify(error=messages.get(error.code, "Ошибка HTTP.")), error.code

    return app


app = create_app()
