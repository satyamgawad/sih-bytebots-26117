"""Create a non-confidential PDF solely for Phase 4 ingestion demonstrations."""

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


OUTPUT_PATH = Path("demo_assets/demo_inspection_report.pdf")


def main() -> None:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    table_header_style = ParagraphStyle(
        "DemoTableHeader",
        parent=styles["BodyText"],
        textColor=colors.white,
        fontSize=8,
        leading=10,
    )
    table_body_style = ParagraphStyle(
        "DemoTableBody",
        parent=styles["BodyText"],
        fontSize=8,
        leading=10,
    )
    document = SimpleDocTemplate(
        str(OUTPUT_PATH),
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="Demo Inspection Report",
        author="Sovereign AI Workbench Demo",
    )
    story = [
        Paragraph("DEMO ONLY - NOT REAL INDUSTRIAL DATA", styles["Title"]),
        Spacer(1, 8 * mm),
        Paragraph("Local PDF Ingestion Test Report", styles["Heading1"]),
        Paragraph(
            "This synthetic document exists only to test the local PDF ingestion flow. "
            "It must not be interpreted as a real inspection, safety decision, or approval.",
            styles["BodyText"],
        ),
        Spacer(1, 6 * mm),
        Table(
            [
                ["Field", "Demo value"],
                ["Report ID", "DEMO-INGEST-001"],
                ["Inspection area", "Training boiler-room mock-up"],
                ["Inspection date", "2026-08-27"],
                ["Purpose", "Validate local document extraction"],
            ],
            colWidths=[50 * mm, 110 * mm],
            style=TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E4E66")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B7C6D9")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 7),
                    ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F3F7FB")),
                ]
            ),
        ),
        Spacer(1, 8 * mm),
        Paragraph("Synthetic findings", styles["Heading2"]),
        Table(
            [
                [
                    Paragraph("No.", table_header_style),
                    Paragraph("Observation", table_header_style),
                    Paragraph("Demo priority", table_header_style),
                    Paragraph("Recommended follow-up", table_header_style),
                ],
                [
                    Paragraph("1", table_body_style),
                    Paragraph("Pressure gauge label is legible.", table_body_style),
                    Paragraph("Low", table_body_style),
                    Paragraph("Continue routine inspection.", table_body_style),
                ],
                [
                    Paragraph("2", table_body_style),
                    Paragraph("Emergency exit path is unobstructed.", table_body_style),
                    Paragraph("Low", table_body_style),
                    Paragraph("Keep access route clear.", table_body_style),
                ],
                [
                    Paragraph("3", table_body_style),
                    Paragraph("Training valve tag requires a readability check.", table_body_style),
                    Paragraph("Medium", table_body_style),
                    Paragraph("Replace tag during planned maintenance.", table_body_style),
                ],
            ],
            colWidths=[12 * mm, 60 * mm, 28 * mm, 60 * mm],
            repeatRows=1,
            style=TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E4E66")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B7C6D9")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 6),
                    ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F9FBFD")),
                ]
            ),
        ),
        Spacer(1, 8 * mm),
        Paragraph("Demo conclusion", styles["Heading2"]),
        Paragraph(
            "This report is suitable only as a predictable local ingestion test. "
            "The workbench should extract its text locally and mark it Ready for RAG. "
            "No safety approval is generated at this phase.",
            styles["BodyText"],
        ),
    ]
    document.build(story)
    print(OUTPUT_PATH)


if __name__ == "__main__":
    main()
