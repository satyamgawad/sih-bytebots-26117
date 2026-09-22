"""Generate real, local DOCX/XLSX/PPTX inspection analysis packages."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor as DocxRGBColor
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pptx import Presentation
from pptx.dml.color import RGBColor as PptRGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches as PptInches
from pptx.util import Pt as PptPt

from app.deliverables.models import (
    DeliverableFormat,
    DeliverablePreviewSection,
    GeneratedDeliverable,
    GeneratedDeliverablePreview,
    InspectionPackageRequest,
    InspectionPackagePreviewResponse,
    InspectionPackageResponse,
)


class DeliverableError(RuntimeError):
    """A local office file could not be created or structurally checked."""


class DeliverableNotFoundError(DeliverableError):
    """The requested opaque package ID or expected generated file does not exist."""


_FILENAMES = {
    DeliverableFormat.DOCX: "Inspection_Analysis.docx",
    DeliverableFormat.XLSX: "Risk_Assessment.xlsx",
    DeliverableFormat.PPTX: "Management_Report.pptx",
}
_MEDIA_TYPES = {
    DeliverableFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    DeliverableFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    DeliverableFormat.PPTX: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
_NAVY = "17324D"
_BLUE = "2E74B5"
_PALE_BLUE = "E8EEF5"
_MUTED = "5F6E7C"
_PREVIEW_MAX_ROWS = 60
_PREVIEW_MAX_COLUMNS = 12
_PREVIEW_CELL_CHARS = 500


def _shorten(value: str, limit: int) -> str:
    compact = " ".join(value.split())
    return compact if len(compact) <= limit else f"{compact[: limit - 3].rstrip()}..."


class LocalDeliverableService:
    """Write user-requested office artifacts below a fixed, local data directory only."""

    def __init__(self, data_dir: Path) -> None:
        self._root = data_dir / "deliverables"

    def generate(self, request: InspectionPackageRequest) -> InspectionPackageResponse:
        """Create each requested format from caller-supplied content, without an LLM call."""
        generated_at = datetime.now(UTC).replace(microsecond=0)
        package_id = str(uuid4())
        package_dir = self._root / package_id
        package_dir.mkdir(parents=True, exist_ok=False)
        try:
            paths: list[tuple[DeliverableFormat, Path]] = []
            for file_format in request.formats:
                path = package_dir / _FILENAMES[file_format]
                if file_format is DeliverableFormat.DOCX:
                    self._build_docx(path, request, generated_at)
                elif file_format is DeliverableFormat.XLSX:
                    self._build_xlsx(path, request, generated_at)
                elif file_format is DeliverableFormat.PPTX:
                    self._build_pptx(path, request, generated_at)
                self._validate(file_format, path, request.title)
                paths.append((file_format, path))

            manifest = {
                "deliverable_id": package_id,
                "generated_at": generated_at.isoformat(),
                "formats": [file_format.value for file_format, _ in paths],
                "title": request.title,
            }
            (package_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        except Exception as error:
            raise DeliverableError("The local office package could not be generated.") from error

        files = [
            GeneratedDeliverable(
                format=file_format,
                filename=path.name,
                byte_size=path.stat().st_size,
                download_url=f"/api/v1/deliverables/{package_id}/{file_format.value}",
            )
            for file_format, path in paths
        ]
        return InspectionPackageResponse(
            deliverable_id=package_id,
            generated_at=generated_at.isoformat(),
            files=files,
        )

    def get_file(self, deliverable_id: str, file_format: DeliverableFormat) -> tuple[Path, str]:
        """Resolve a fixed generated filename after validating the opaque UUID directory."""
        try:
            safe_id = str(UUID(deliverable_id))
        except ValueError as error:
            raise DeliverableNotFoundError("Deliverable not found.") from error
        path = self._root / safe_id / _FILENAMES[file_format]
        if not path.is_file():
            raise DeliverableNotFoundError("Deliverable not found.")
        return path, _MEDIA_TYPES[file_format]

    def preview(self, deliverable_id: str) -> InspectionPackagePreviewResponse:
        """Parse the generated local Office files into bounded, on-screen preview sections."""
        try:
            safe_id = str(UUID(deliverable_id))
        except ValueError as error:
            raise DeliverableNotFoundError("Deliverable not found.") from error

        package_dir = self._root / safe_id
        previews: list[GeneratedDeliverablePreview] = []
        for file_format, filename in _FILENAMES.items():
            path = package_dir / filename
            if not path.is_file():
                continue
            try:
                if file_format is DeliverableFormat.DOCX:
                    sections = self._preview_docx(path)
                elif file_format is DeliverableFormat.XLSX:
                    sections = self._preview_xlsx(path)
                else:
                    sections = self._preview_pptx(path)
            except Exception as error:
                raise DeliverableError("The generated Office file could not be previewed.") from error
            previews.append(
                GeneratedDeliverablePreview(
                    format=file_format,
                    filename=filename,
                    sections=sections,
                )
            )
        if not previews:
            raise DeliverableNotFoundError("Deliverable not found.")
        return InspectionPackagePreviewResponse(deliverable_id=safe_id, files=previews)

    @staticmethod
    def _preview_docx(path: Path) -> list[DeliverablePreviewSection]:
        document = Document(path)
        rows = [[_shorten(paragraph.text, _PREVIEW_CELL_CHARS)] for paragraph in document.paragraphs if paragraph.text.strip()]
        truncated = len(rows) > _PREVIEW_MAX_ROWS
        sections = [
            DeliverablePreviewSection(
                title="Document content",
                rows=rows[:_PREVIEW_MAX_ROWS],
                truncated=truncated,
            )
        ]
        for table_number, table in enumerate(document.tables, start=1):
            table_rows = [
                [_shorten(cell.text, _PREVIEW_CELL_CHARS) for cell in row.cells]
                for row in table.rows[:_PREVIEW_MAX_ROWS]
            ]
            sections.append(
                DeliverablePreviewSection(
                    title=f"Table {table_number}",
                    rows=table_rows,
                    truncated=len(table.rows) > _PREVIEW_MAX_ROWS,
                )
            )
        return sections

    @staticmethod
    def _preview_xlsx(path: Path) -> list[DeliverablePreviewSection]:
        workbook = load_workbook(path, read_only=True, data_only=False)
        sections: list[DeliverablePreviewSection] = []
        try:
            for worksheet in workbook.worksheets:
                rows: list[list[str]] = []
                for row in worksheet.iter_rows(
                    min_row=1,
                    max_row=min(worksheet.max_row, _PREVIEW_MAX_ROWS),
                    min_col=1,
                    max_col=min(worksheet.max_column, _PREVIEW_MAX_COLUMNS),
                    values_only=True,
                ):
                    display_row = [
                        _shorten("" if value is None else str(value), _PREVIEW_CELL_CHARS)
                        for value in row
                    ]
                    if any(cell for cell in display_row):
                        rows.append(display_row)
                sections.append(
                    DeliverablePreviewSection(
                        title=worksheet.title,
                        rows=rows,
                        truncated=(
                            worksheet.max_row > _PREVIEW_MAX_ROWS
                            or worksheet.max_column > _PREVIEW_MAX_COLUMNS
                        ),
                    )
                )
        finally:
            workbook.close()
        return sections

    @staticmethod
    def _preview_pptx(path: Path) -> list[DeliverablePreviewSection]:
        presentation = Presentation(path)
        sections: list[DeliverablePreviewSection] = []
        for slide_number, slide in enumerate(presentation.slides, start=1):
            rows: list[list[str]] = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text.strip():
                    rows.append([_shorten(shape.text, _PREVIEW_CELL_CHARS)])
                if getattr(shape, "has_table", False):
                    for table_row in shape.table.rows:
                        values = [_shorten(cell.text, _PREVIEW_CELL_CHARS) for cell in table_row.cells]
                        if any(values):
                            rows.append(values)
            sections.append(
                DeliverablePreviewSection(
                    title=f"Slide {slide_number}",
                    rows=rows[:_PREVIEW_MAX_ROWS],
                    truncated=len(rows) > _PREVIEW_MAX_ROWS,
                )
            )
        return sections

    @staticmethod
    def _build_docx(path: Path, request: InspectionPackageRequest, generated_at: datetime) -> None:
        """Build a concise standard-business-brief Word report with real list styles."""
        document = Document()
        section = document.sections[0]
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1)
        section.right_margin = Inches(1)
        section.header_distance = Inches(0.492)
        section.footer_distance = Inches(0.492)

        normal = document.styles["Normal"]
        normal.font.name = "Calibri"
        normal.font.size = Pt(11)
        normal.paragraph_format.space_after = Pt(6)
        normal.paragraph_format.line_spacing = 1.1
        for style_name, size, color, before, after in (
            ("Heading 1", 16, _BLUE, 16, 8),
            ("Heading 2", 13, _BLUE, 12, 6),
        ):
            style = document.styles[style_name]
            style.font.name = "Calibri"
            style.font.size = Pt(size)
            style.font.color.rgb = DocxRGBColor.from_string(color)
            style.paragraph_format.space_before = Pt(before)
            style.paragraph_format.space_after = Pt(after)

        header = section.header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        header_run = header.add_run("LOCAL INSPECTION ANALYSIS")
        header_run.font.name = "Calibri"
        header_run.font.size = Pt(8)
        header_run.font.color.rgb = DocxRGBColor.from_string(_MUTED)

        title = document.add_paragraph()
        title.paragraph_format.space_after = Pt(4)
        title_run = title.add_run(request.title)
        title_run.bold = True
        title_run.font.name = "Calibri"
        title_run.font.size = Pt(23)
        title_run.font.color.rgb = DocxRGBColor.from_string(_NAVY)

        metadata = document.add_paragraph()
        metadata.paragraph_format.space_after = Pt(16)
        metadata_run = metadata.add_run(
            f"Inspection analysis package | Generated locally {generated_at.date().isoformat()}"
        )
        metadata_run.italic = True
        metadata_run.font.name = "Calibri"
        metadata_run.font.size = Pt(10)
        metadata_run.font.color.rgb = DocxRGBColor.from_string(_MUTED)

        document.add_heading("Executive summary", level=1)
        document.add_paragraph(request.summary)

        if request.result_answer or request.result_table:
            document.add_heading("Grounded search result", level=1)
            if request.result_answer:
                document.add_paragraph(request.result_answer)
            if request.result_table:
                table = document.add_table(rows=1, cols=len(request.result_table.headers))
                table.style = "Table Grid"
                header_cells = table.rows[0].cells
                for index, heading in enumerate(request.result_table.headers):
                    run = header_cells[index].paragraphs[0].add_run(heading)
                    run.bold = True
                for row in request.result_table.rows:
                    cells = table.add_row().cells
                    for index, value in enumerate(row):
                        cells[index].text = value

        document.add_heading("Findings", level=1)
        for finding in request.findings:
            document.add_paragraph(finding, style="List Bullet")

        document.add_heading("Recommendations", level=1)
        if request.recommendations:
            for recommendation in request.recommendations:
                document.add_paragraph(recommendation, style="List Number")
        else:
            document.add_paragraph("No recommendations were supplied for this package.")

        document.add_heading("Source register", level=1)
        if request.sources:
            for source in request.sources:
                document.add_paragraph(
                    f"{source.filename} - page {source.page_number}", style="List Bullet"
                )
        else:
            document.add_paragraph("No source metadata was supplied for this package.")

        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer_run = footer.add_run("Generated locally by Sovereign AI Workbench")
        footer_run.font.name = "Calibri"
        footer_run.font.size = Pt(8)
        footer_run.font.color.rgb = DocxRGBColor.from_string(_MUTED)

        document.core_properties.title = request.title
        document.core_properties.author = "Sovereign AI Workbench"
        document.save(path)

    @staticmethod
    def _build_xlsx(path: Path, request: InspectionPackageRequest, generated_at: datetime) -> None:
        """Build a formula-bearing inspection workbook with separate traceable sheets."""
        workbook = Workbook()
        summary = workbook.active
        summary.title = "Summary"
        search_result = (
            workbook.create_sheet("Search result")
            if request.result_answer or request.result_table
            else None
        )
        findings = workbook.create_sheet("Findings")
        recommendations = workbook.create_sheet("Recommendations")
        sources = workbook.create_sheet("Sources")

        title_font = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        title_fill = PatternFill("solid", fgColor=_NAVY)
        header_fill = PatternFill("solid", fgColor=_BLUE)
        soft_fill = PatternFill("solid", fgColor=_PALE_BLUE)
        centered = Alignment(vertical="center", wrap_text=True)
        top_wrapped = Alignment(vertical="top", wrap_text=True)

        summary.merge_cells("A1:D1")
        summary["A1"] = request.title
        summary["A1"].font = title_font
        summary["A1"].fill = title_fill
        summary["A1"].alignment = centered
        summary.row_dimensions[1].height = 28
        summary["A3"] = "Generated locally"
        summary["B3"] = generated_at.strftime("%Y-%m-%d %H:%M UTC")
        summary["A4"] = "Summary"
        summary["B4"] = request.summary
        summary["A5"] = "Finding count"
        summary["B5"] = "=COUNTA(Findings!A2:A21)"
        summary["A6"] = "Recommendation count"
        summary["B6"] = "=COUNTA(Recommendations!A2:A21)"
        summary["A7"] = "Source count"
        summary["B7"] = "=COUNTA(Sources!A2:A31)"
        for cell in (summary["A3"], summary["A4"], summary["A5"], summary["A6"], summary["A7"]):
            cell.font = Font(name="Calibri", bold=True, color=_NAVY)
            cell.fill = soft_fill
            cell.alignment = centered
        for cell in (summary["B3"], summary["B4"], summary["B5"], summary["B6"], summary["B7"]):
            cell.alignment = top_wrapped
        summary.column_dimensions["A"].width = 24
        summary.column_dimensions["B"].width = 76
        summary.column_dimensions["C"].width = 16
        summary.column_dimensions["D"].width = 16
        summary.row_dimensions[4].height = 70

        def configure_register(sheet: object, headers: list[str], widths: list[float]) -> None:
            for column, header_text in enumerate(headers, start=1):
                cell = sheet.cell(row=1, column=column)
                cell.value = header_text
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = centered
                sheet.column_dimensions[chr(64 + column)].width = widths[column - 1]
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = f"A1:{chr(64 + len(headers))}1"

        if search_result is not None:
            result_column_count = len(request.result_table.headers) if request.result_table else 2
            if request.result_answer:
                search_result.merge_cells(
                    start_row=1,
                    start_column=1,
                    end_row=1,
                    end_column=result_column_count,
                )
                search_result["A1"] = "Grounded answer"
                search_result["A1"].font = header_font
                search_result["A1"].fill = header_fill
                search_result["A1"].alignment = centered
                search_result.merge_cells(
                    start_row=2,
                    start_column=1,
                    end_row=2,
                    end_column=result_column_count,
                )
                search_result["A2"] = request.result_answer
                search_result["A2"].alignment = top_wrapped
                search_result.row_dimensions[2].height = 60
            if request.result_table:
                table_start_row = 4 if request.result_answer else 1
                for column, header_text in enumerate(request.result_table.headers, start=1):
                    cell = search_result.cell(row=table_start_row, column=column)
                    cell.value = header_text
                    cell.font = header_font
                    cell.fill = header_fill
                    cell.alignment = centered
                    search_result.column_dimensions[chr(64 + column)].width = max(
                        14,
                        min(42, 100 / len(request.result_table.headers)),
                    )
                for row_index, row in enumerate(request.result_table.rows, start=table_start_row + 1):
                    for column, value in enumerate(row, start=1):
                        cell = search_result.cell(row=row_index, column=column)
                        cell.value = value
                        cell.alignment = top_wrapped
                last_column = chr(64 + len(request.result_table.headers))
                search_result.freeze_panes = f"A{table_start_row + 1}"
                search_result.auto_filter.ref = f"A{table_start_row}:{last_column}{table_start_row + len(request.result_table.rows)}"
            elif request.result_answer:
                search_result.column_dimensions["A"].width = 110

        configure_register(findings, ["Finding #", "Finding", "Review status"], [12, 82, 20])
        for index, finding in enumerate(request.findings, start=1):
            findings.append([index, finding, "Pending review"])
            for cell in findings[index + 1]:
                cell.alignment = top_wrapped

        configure_register(
            recommendations,
            ["Recommendation #", "Recommendation", "Implementation status"],
            [20, 82, 24],
        )
        for index, recommendation in enumerate(request.recommendations, start=1):
            recommendations.append([index, recommendation, "Not assessed"])
            for cell in recommendations[index + 1]:
                cell.alignment = top_wrapped

        configure_register(sources, ["Source document", "Page"], [78, 12])
        for source in request.sources:
            sources.append([source.filename, source.page_number])
            for cell in sources[sources.max_row]:
                cell.alignment = top_wrapped

        workbook.calculation.fullCalcOnLoad = True
        workbook.calculation.forceFullCalc = True
        workbook.properties.creator = "Sovereign AI Workbench"
        workbook.save(path)

    @staticmethod
    def _build_pptx(path: Path, request: InspectionPackageRequest, generated_at: datetime) -> None:
        """Build a minimal, audience-facing management deck from the same factual input."""
        presentation = Presentation()
        presentation.slide_width = PptInches(13.333)
        presentation.slide_height = PptInches(7.5)

        def add_text(
            slide: object,
            text: str,
            left: float,
            top: float,
            width: float,
            height: float,
            size: int,
            *,
            bold: bool = False,
            color: str = _NAVY,
        ) -> None:
            text_box = slide.shapes.add_textbox(
                PptInches(left), PptInches(top), PptInches(width), PptInches(height)
            )
            frame = text_box.text_frame
            frame.clear()
            frame.word_wrap = True
            paragraph = frame.paragraphs[0]
            paragraph.text = text
            paragraph.alignment = PP_ALIGN.LEFT
            paragraph.space_after = PptPt(0)
            for run in paragraph.runs:
                run.font.name = "Aptos"
                run.font.size = PptPt(size)
                run.font.bold = bold
                run.font.color.rgb = PptRGBColor.from_string(color)

        title_slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        add_text(title_slide, _shorten(request.title, 92), 0.8, 1.25, 11.5, 1.8, 52, bold=True)
        add_text(title_slide, "Local inspection analysis package", 0.85, 3.35, 8.5, 0.45, 24, color=_BLUE)
        add_text(
            title_slide,
            f"Generated locally | {generated_at.date().isoformat()}",
            0.85,
            5.9,
            7.5,
            0.35,
            16,
            color=_MUTED,
        )

        summary_slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        add_text(summary_slide, "Summary and key findings", 0.7, 0.45, 12, 0.7, 36, bold=True)
        add_text(summary_slide, _shorten(request.summary, 500), 0.8, 1.45, 11.6, 1.45, 21)
        finding_lines = "\n".join(
            f"{index}. {_shorten(finding, 145)}" for index, finding in enumerate(request.findings[:6], start=1)
        )
        add_text(summary_slide, finding_lines, 0.95, 3.25, 11.4, 3.35, 20, color=_NAVY)

        if request.result_answer or request.result_table:
            result_slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            add_text(result_slide, "Grounded search result", 0.7, 0.45, 12, 0.7, 36, bold=True)
            table_top = 1.45
            if request.result_answer:
                add_text(result_slide, _shorten(request.result_answer, 850), 0.8, table_top, 11.7, 1.2, 19)
                table_top = 2.85
            if request.result_table:
                visible_rows = request.result_table.rows[:10]
                shape = result_slide.shapes.add_table(
                    len(visible_rows) + 1,
                    len(request.result_table.headers),
                    PptInches(0.75),
                    PptInches(table_top),
                    PptInches(11.85),
                    PptInches(min(3.7, 0.34 * (len(visible_rows) + 1))),
                )
                table = shape.table
                for column, heading in enumerate(request.result_table.headers):
                    cell = table.cell(0, column)
                    cell.text = _shorten(heading, 60)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = PptRGBColor.from_string(_BLUE)
                    for paragraph in cell.text_frame.paragraphs:
                        for run in paragraph.runs:
                            run.font.name = "Aptos"
                            run.font.size = PptPt(11)
                            run.font.bold = True
                            run.font.color.rgb = PptRGBColor(255, 255, 255)
                for row_number, row in enumerate(visible_rows, start=1):
                    for column, value in enumerate(row):
                        cell = table.cell(row_number, column)
                        cell.text = _shorten(value, 120)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = PptRGBColor.from_string(_PALE_BLUE)
                        for paragraph in cell.text_frame.paragraphs:
                            for run in paragraph.runs:
                                run.font.name = "Aptos"
                                run.font.size = PptPt(9)
                                run.font.color.rgb = PptRGBColor.from_string(_NAVY)
                if len(request.result_table.rows) > len(visible_rows):
                    add_text(
                        result_slide,
                        f"Showing the first {len(visible_rows)} rows; the DOCX and XLSX contain all rows.",
                        0.8,
                        6.75,
                        11.2,
                        0.25,
                        12,
                        color=_MUTED,
                    )

        action_slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        add_text(action_slide, "Recommendations and source register", 0.7, 0.45, 12, 0.7, 36, bold=True)
        recommendation_lines = (
            "\n".join(
                f"{index}. {_shorten(item, 125)}"
                for index, item in enumerate(request.recommendations[:5], start=1)
            )
            or "No recommendations were supplied."
        )
        add_text(action_slide, "Recommendations", 0.85, 1.45, 5.5, 0.38, 24, bold=True, color=_BLUE)
        add_text(action_slide, recommendation_lines, 0.9, 1.95, 5.55, 3.9, 18)
        source_lines = (
            "\n".join(
                f"{_shorten(source.filename, 45)} | p. {source.page_number}"
                for source in request.sources[:8]
            )
            or "No source metadata was supplied."
        )
        add_text(action_slide, "Sources", 7.0, 1.45, 4.9, 0.38, 24, bold=True, color=_BLUE)
        add_text(action_slide, source_lines, 7.05, 1.95, 5.25, 3.9, 18)
        add_text(action_slide, "Counts are available as formulas in Risk_Assessment.xlsx.", 0.85, 6.65, 10.5, 0.25, 13, color=_MUTED)

        presentation.core_properties.title = request.title
        presentation.core_properties.author = "Sovereign AI Workbench"
        presentation.save(path)

    @staticmethod
    def _validate(file_format: DeliverableFormat, path: Path, expected_title: str) -> None:
        """Check the generated OOXML can be reopened and contains the requested title."""
        if not path.is_file() or path.stat().st_size == 0:
            raise DeliverableError("A generated file is missing or empty.")
        if file_format is DeliverableFormat.DOCX:
            document = Document(path)
            paragraph_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
            if expected_title not in paragraph_text:
                raise DeliverableError("The DOCX validation check did not find the report title.")
        elif file_format is DeliverableFormat.XLSX:
            workbook = load_workbook(path, data_only=False)
            if workbook["Summary"]["A1"].value != expected_title:
                raise DeliverableError("The XLSX validation check did not find the report title.")
            if not str(workbook["Summary"]["B5"].value).startswith("="):
                raise DeliverableError("The XLSX validation check did not find the count formula.")
        elif file_format is DeliverableFormat.PPTX:
            presentation = Presentation(path)
            title_text = "\n".join(
                shape.text for shape in presentation.slides[0].shapes if hasattr(shape, "text")
            )
            if _shorten(expected_title, 92) not in title_text or len(presentation.slides) < 3:
                raise DeliverableError("The PPTX validation check did not find the expected slides.")
