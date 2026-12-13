#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p build
${CXX:-c++} -std=c++17 -O2 $(pkg-config --cflags poppler-cpp) \
  modules/drawing_parser/src/main.cpp $(pkg-config --libs poppler-cpp) -o build/drawing_parser
if [ "$(uname -s)" = "Darwin" ] && command -v swiftc >/dev/null 2>&1; then
  swiftc -module-name IntakeOCR modules/drawing_parser/ocr/read_stamp.swift -o build/drawing_ocr
fi
