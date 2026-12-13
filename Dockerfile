FROM python:3.12-slim-bookworm AS parser
RUN apt-get update && apt-get install -y --no-install-recommends g++ pkg-config libpoppler-cpp-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY modules/drawing_parser/src/main.cpp ./
RUN g++ -std=c++17 -O2 $(pkg-config --cflags poppler-cpp) main.cpp $(pkg-config --libs poppler-cpp) -o /drawing_parser

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      libpoppler-cpp0v5 poppler-utils tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system intake \
    && useradd --system --gid intake --no-create-home intake
WORKDIR /project
COPY app/requirements.txt /tmp/intake-requirements.txt
RUN pip install --no-cache-dir -r /tmp/intake-requirements.txt
COPY --from=parser /drawing_parser /project/build/drawing_parser
COPY app/*.py app/val-1.json /project/app/
COPY app/templates /project/app/templates
COPY app/static /project/app/static
COPY app/examples /project/app/examples
COPY modules/word_parser/word_parser /project/modules/word_parser/word_parser
COPY modules/parser_reconciliation/reconcile.py /project/modules/parser_reconciliation/
COPY tests/acceptance/fixtures/drawing.pdf tests/acceptance/fixtures/original.docx tests/acceptance/fixtures/material_conflict.docx tests/acceptance/fixtures/housing2.pdf /project/tests/acceptance/fixtures/
RUN chmod -R a+rX /project && install -d -m 0750 -o intake -g intake /home/intake
WORKDIR /project/app
USER intake
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8080/healthz', timeout=2).close()"]
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--threads", "3", "--timeout", "65", "--access-logfile", "-", "app:app"]
