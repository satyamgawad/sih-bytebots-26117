#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This local OCR helper is available only on macOS." >&2
  exit 1
fi

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$project_root/data/ocr"
mkdir -p "$output_dir"
CLANG_MODULE_CACHE_PATH="$output_dir/module-cache" \
  clang -O2 -fobjc-arc -fmodules \
  -framework AppKit -framework Foundation -framework ImageIO -framework PDFKit \
  "$project_root/backend/app/vision/macos_document_helper.m" \
  -o "$output_dir/macos_document_helper"
chmod 755 "$output_dir/macos_document_helper"
echo "Built local macOS PDF page helper: $output_dir/macos_document_helper"
