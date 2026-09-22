"""Wrap the synthetic rendered demo page in an image-only PDF for local OCR testing."""

from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Synthetic PNG to embed")
    parser.add_argument("--output", type=Path, required=True, help="Image-only PDF to write")
    args = parser.parse_args()
    if not args.input.is_file():
        parser.error("--input must point to an existing PNG")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    image = ImageReader(str(args.input))
    width, height = image.getSize()
    document = canvas.Canvas(str(args.output), pagesize=(width, height), pageCompression=1)
    document.drawImage(image, 0, 0, width=width, height=height, mask="auto")
    document.showPage()
    document.save()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
