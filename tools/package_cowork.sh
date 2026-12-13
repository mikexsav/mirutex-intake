#!/bin/sh
# Package the committed technical tree only. Never copy a working directory.
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/cowork
git archive --format=zip --output=build/cowork/Mirutex-1.1.zip HEAD -- \
  Dockerfile .dockerignore README.md build_parser.sh run_local.sh \
  app integrations/chrome modules/word_parser modules/parser_reconciliation \
  modules/drawing_parser/src modules/drawing_parser/ocr modules/drawing_parser/THIRD_PARTY_NOTICES.md \
  tests/acceptance tests/component_checks tests/regression \
  platform/intake-val-1-v2.json platform/intake-housing-mismatch-v2.json \
  docs/Замеры.csv docs/Проверки-1.1.md
unzip -tq build/cowork/Mirutex-1.1.zip
git show HEAD:docs/Проверки-1.1.md >build/cowork/Проверки-1.1.md
