#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x app/.venv/bin/python ]; then
  python3 -m venv app/.venv
fi
if [ ! -f app/.venv/.requirements-installed ] || [ app/requirements.txt -nt app/.venv/.requirements-installed ]; then
  app/.venv/bin/python -m pip install -r app/requirements.txt
  touch app/.venv/.requirements-installed
fi
if [ ! -x build/drawing_parser ] || [ modules/drawing_parser/src/main.cpp -nt build/drawing_parser ]; then
  ./build_parser.sh
elif [ "$(uname -s)" = "Darwin" ] && command -v swiftc >/dev/null 2>&1 && \
    { [ ! -x build/drawing_ocr ] || [ modules/drawing_parser/ocr/read_stamp.swift -nt build/drawing_ocr ]; }; then
  swiftc -module-name IntakeOCR modules/drawing_parser/ocr/read_stamp.swift -o build/drawing_ocr
fi
cd app
PYTHONDONTWRITEBYTECODE=1 exec .venv/bin/python -m gunicorn --bind "127.0.0.1:${PORT:-8765}" \
  --workers 2 --threads 3 --timeout 65 --access-logfile - app:app
