"""Safe wrapper around the locally compiled macOS PDFKit page-rendering helper."""

from __future__ import annotations

import platform
import subprocess
from pathlib import Path


class DocumentProcessingError(RuntimeError):
    """Base error for local page rendering or OCR failures."""


class DocumentProcessorUnavailableError(DocumentProcessingError):
    """Raised when the local page-rendering helper is unavailable."""


class MacOSPdfPageRenderer:
    """Invoke a fixed local PDF renderer with generated source and destination paths only."""

    def __init__(
        self,
        helper_path: Path,
        timeout_seconds: int,
        max_page_image_bytes: int,
    ) -> None:
        self.helper_path = helper_path
        self.timeout_seconds = timeout_seconds
        self.max_page_image_bytes = max_page_image_bytes

    def ensure_available(self) -> None:
        if platform.system() != "Darwin":
            raise DocumentProcessorUnavailableError(
                "Local PDF page rendering is currently implemented with macOS PDFKit and must run on a Mac."
            )
        if not self.helper_path.is_file() or not self.helper_path.stat().st_mode & 0o111:
            raise DocumentProcessorUnavailableError(
                "The local macOS PDF helper is unavailable. Run "
                "scripts/build_macos_vision_ocr.sh, then restart the backend."
            )

    def render_pdf_page(self, pdf_path: Path, page_number: int, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._run("render", pdf_path, page_number, output_path)
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise DocumentProcessingError("The local page renderer produced no image.")
        if output_path.stat().st_size > self.max_page_image_bytes:
            output_path.unlink(missing_ok=True)
            raise DocumentProcessingError("The rendered page exceeded the configured image-size limit.")

    def _run(self, operation: str, pdf_path: Path, page_number: int, output_path: Path | None = None) -> str:
        self.ensure_available()
        if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
            raise DocumentProcessingError("The local PDF source is unavailable.")
        command = [str(self.helper_path), operation, str(pdf_path), str(page_number)]
        if output_path is not None:
            command.append(str(output_path))
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                check=False,
                text=True,
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as error:
            raise DocumentProcessingError("Local page processing exceeded its time limit.") from error
        except OSError as error:
            raise DocumentProcessingError("The local macOS Vision helper could not be started.") from error
        if completed.returncode != 0:
            raise DocumentProcessingError("The local macOS Vision helper could not process this PDF page.")
        return completed.stdout
