#!/usr/bin/env python3
"""
sop_review.py — AI-powered SOP compliance review tool for 21 CFR 820.

Submits a Standard Operating Procedure (.txt, .docx, or .pdf) to Claude
and generates a color-coded PDF report indicating compliance status for
each checklist item. Optionally saves the raw Claude JSON response.

Usage:
    python sop_review.py --file sample_sop.txt --sop-type cleaning --device-class II
    python sop_review.py --file orthonav_sop.pdf  --sop-type inspection --device-class III
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

import anthropic
import part11
import yaml
import pdfplumber
from docx import Document
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from pydantic import ValidationError
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from schemas import Review

CONFIG_PATH = Path(__file__).resolve().parent / "eval" / "config.yaml"

# ---------------------------------------------------------------------------
# 21 CFR 820 COMPLIANCE CHECKLIST
# ---------------------------------------------------------------------------

UNIVERSAL_CHECKLIST: list[dict] = [
    {
        "id": "U01",
        "item": "Purpose Statement",
        "description": "1–2 sentences, specific to process",
        "regulation": "21 CFR 820.40",
    },
    {
        "id": "U02",
        "item": "Scope",
        "description": "What processes, equipment, and personnel are covered",
        "regulation": "21 CFR 820.40",
    },
    {
        "id": "U03",
        "item": "Responsibilities",
        "description": "Who performs, who reviews, who approves",
        "regulation": "21 CFR 820.20(b)",
    },
    {
        "id": "U04",
        "item": "References",
        "description": "Regulatory, standards, and related documents cited",
        "regulation": "21 CFR 820.40",
    },
    {
        "id": "U05",
        "item": "Definitions / Abbreviations",
        "description": "Key terms and acronyms defined",
        "regulation": "21 CFR 820.3",
    },
    {
        "id": "U06",
        "item": "Materials and Equipment List",
        "description": "All materials, reagents, and equipment enumerated",
        "regulation": "21 CFR 820.70(g)",
    },
    {
        "id": "U07",
        "item": "Safety Precautions / PPE Requirements",
        "description": "Hazards identified, appropriate PPE specified",
        "regulation": "21 CFR 820.70(e)",
    },
    {
        "id": "U08",
        "item": "Step-by-Step Procedure",
        "description": "Numbered steps using action-verb format",
        "regulation": "21 CFR 820.40",
    },
    {
        "id": "U09",
        "item": "Documentation / Forms / Records",
        "description": "Forms to complete and records to retain specified",
        "regulation": "21 CFR 820.180",
    },
    {
        "id": "U10",
        "item": "Revision History Table",
        "description": "Version, date, author, and change summary tracked",
        "regulation": "21 CFR 820.40(b)",
    },
    {
        "id": "U11",
        "item": "Approval Signatures Block",
        "description": "Signature lines for author, reviewer, and approver",
        "regulation": "21 CFR 820.40(a)",
    },
]

TYPE_SPECIFIC_CHECKLIST: dict[str, list[dict]] = {
    "manufacturing": [
        {
            "id": "M01",
            "item": "Environmental Conditions",
            "description": "Cleanroom class, temperature, and humidity limits specified",
            "regulation": "21 CFR 820.70(c)",
        },
        {
            "id": "M02",
            "item": "In-Process Inspection Checkpoints",
            "description": "Inspection hold points identified within the process",
            "regulation": "21 CFR 820.70(a)",
        },
        {
            "id": "M03",
            "item": "Non-Conformance Reporting Procedure",
            "description": "Steps to identify, segregate, and report non-conforming product",
            "regulation": "21 CFR 820.90",
        },
        {
            "id": "M04",
            "item": "Equipment Qualification Reference",
            "description": "IQ/OQ/PQ documentation or reference cited",
            "regulation": "21 CFR 820.70(g)",
        },
    ],
    "calibration": [
        {
            "id": "C01",
            "item": "Calibration Interval Justification",
            "description": "Frequency of calibration and rationale documented",
            "regulation": "21 CFR 820.72(a)",
        },
        {
            "id": "C02",
            "item": "NIST Traceability Statement",
            "description": "Traceable to national or international standards stated",
            "regulation": "21 CFR 820.72(b)",
        },
        {
            "id": "C03",
            "item": "Out-of-Calibration Response Procedure",
            "description": "Actions when equipment fails calibration defined",
            "regulation": "21 CFR 820.72(a)",
        },
        {
            "id": "C04",
            "item": "Calibration Label Requirements",
            "description": "Label contents and placement requirements specified",
            "regulation": "21 CFR 820.72(b)",
        },
    ],
    "cleaning": [
        {
            "id": "CL01",
            "item": "Cleaning Agent Specifications",
            "description": "Approved cleaning agents, concentrations, and contact times",
            "regulation": "21 CFR 820.70(e)",
        },
        {
            "id": "CL02",
            "item": "Rinse / Residue Verification",
            "description": "Method to verify removal of cleaning agent residue",
            "regulation": "21 CFR 820.70(e)",
        },
        {
            "id": "CL03",
            "item": "Non-Conformance Reporting Procedure",
            "description": "Steps for reporting cleaning failures or deviations",
            "regulation": "21 CFR 820.90",
        },
        {
            "id": "CL04",
            "item": "Cleaning Frequency / Schedule",
            "description": "When and how often cleaning must occur",
            "regulation": "21 CFR 820.70(f)",
        },
    ],
    "inspection": [
        {
            "id": "I01",
            "item": "Acceptance Criteria",
            "description": "Quantitative pass/fail criteria for each inspection attribute",
            "regulation": "21 CFR 820.80(d)",
        },
        {
            "id": "I02",
            "item": "Sampling Plan Reference",
            "description": "AQL level, sampling standard (e.g., ANSI/ASQ Z1.4) cited",
            "regulation": "21 CFR 820.80(c)",
        },
        {
            "id": "I03",
            "item": "Inspection Equipment / Gauges",
            "description": "Measurement instruments and calibration requirements",
            "regulation": "21 CFR 820.72",
        },
        {
            "id": "I04",
            "item": "Disposition Authority",
            "description": "Who is authorized to accept or reject product",
            "regulation": "21 CFR 820.80(a)",
        },
    ],
    "complaint": [
        {
            "id": "CP01",
            "item": "Complaint Intake / Acknowledgment",
            "description": "Timelines and method for acknowledging complaints",
            "regulation": "21 CFR 820.198(a)",
        },
        {
            "id": "CP02",
            "item": "MDR / Reportability Determination",
            "description": "Decision tree or criteria for MDR filing",
            "regulation": "21 CFR 803 / 820.198(d)",
        },
        {
            "id": "CP03",
            "item": "Root Cause Analysis Requirement",
            "description": "Requirement and method for investigating root cause",
            "regulation": "21 CFR 820.198(e)",
        },
        {
            "id": "CP04",
            "item": "CAPA Linkage",
            "description": "Connection to CAPA process if systemic issue identified",
            "regulation": "21 CFR 820.100",
        },
    ],
}

# Device class stringency notes injected into the prompt
CLASS_NOTES: dict[str, str] = {
    "I": (
        "Class I device: General controls apply. "
        "Flag missing items but note that some documentation requirements may be reduced under exemptions."
    ),
    "II": (
        "Class II device: General and special controls apply. "
        "All universal checklist items are mandatory. Treat INCOMPLETE as equivalent to MISSING for scoring."
    ),
    "III": (
        "Class III device: General controls, special controls, and PMA requirements apply. "
        "Apply the highest level of scrutiny. Any gap in documentation is a critical deficiency."
    ),
}

# ---------------------------------------------------------------------------
# FILE READING
# ---------------------------------------------------------------------------


def read_sop_file(file_path: str) -> str:
    """Read SOP content from a .txt, .docx, or .pdf file.

    Args:
        file_path: Absolute or relative path to the SOP file.

    Returns:
        Plain-text content of the SOP.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file extension is unsupported, the PDF is
            scanned/image-only (no extractable text), or the PDF is
            password-protected or corrupt.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"SOP file not found: {file_path}")

    suffix = path.suffix.lower()
    if suffix == ".txt":
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(
                f"Could not decode '{file_path}' as UTF-8 text. "
                "Re-save the file as UTF-8 (or convert it to .docx/.pdf).\n"
                f"Underlying error: {exc}"
            ) from exc
    elif suffix == ".docx":
        doc = Document(str(path))
        # Paragraphs plus table cells — revision-history and approval-signature
        # blocks are commonly authored as Word tables, not paragraphs.
        parts = [para.text for para in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append("\t".join(cell.text for cell in row.cells))
        return "\n".join(parts)
    elif suffix == ".pdf":
        try:
            pages = []
            with pdfplumber.open(str(path)) as pdf:
                for page in pdf.pages:
                    text = page.extract_text(layout=True)
                    if text:
                        pages.append(text)
        except Exception as exc:
            # Covers password-protected PDFs, corrupt files, and pdfminer errors
            raise ValueError(
                f"Could not open '{file_path}' as a PDF. "
                "The file may be password-protected, corrupt, or not a valid PDF.\n"
                f"Underlying error: {exc}"
            ) from exc
        if not pages:
            raise ValueError(
                f"No extractable text found in '{file_path}'. "
                "The PDF may be scanned/image-only. "
                "Convert it with OCR (e.g., Adobe Acrobat, Tesseract) first."
            )
        return "\n\n".join(pages)
    else:
        raise ValueError(f"Unsupported file type '{suffix}'. Use .txt, .docx, or .pdf.")


# ---------------------------------------------------------------------------
# CLAUDE API CALL
# ---------------------------------------------------------------------------


def build_checklist_text(sop_type: str) -> str:
    """Combine universal and type-specific checklist items into a numbered list.

    Args:
        sop_type: One of the supported SOP type keys.

    Returns:
        Formatted checklist string for inclusion in the Claude prompt.
    """
    items = UNIVERSAL_CHECKLIST + TYPE_SPECIFIC_CHECKLIST.get(sop_type, [])
    lines = []
    for item in items:
        lines.append(
            f"[{item['id']}] {item['item']} ({item['regulation']}): {item['description']}"
        )
    return "\n".join(lines)


def load_config() -> dict:
    """Model IDs and prices live in eval/config.yaml (single source of truth)."""
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def checklist_ids(sop_type: str) -> set[str]:
    return {i["id"] for i in UNIVERSAL_CHECKLIST + TYPE_SPECIFIC_CHECKLIST.get(sop_type, [])}


TOOL_NAME = "record_sop_review"

SYSTEM_PREAMBLE = (
    "You are a senior FDA compliance specialist with 15 years of medical device "
    "quality system experience. You review SOPs against 21 CFR Part 820 requirements. "
    "Be specific, cite regulation sections, and provide actionable recommendations.\n\n"
    "For each checklist item below, evaluate whether it is PRESENT, INCOMPLETE, or MISSING "
    "in the SOP.\n"
    "- PRESENT: The requirement is clearly and adequately addressed.\n"
    "- INCOMPLETE: The requirement is partially addressed but lacks required detail.\n"
    "- MISSING: The requirement is entirely absent from the SOP.\n\n"
    "Report exactly one finding per checklist item, using the checklist ID. Evidence is a "
    "quote from the SOP, or 'Not found in SOP'. Recommendation is 1-2 actionable sentences, "
    "or null only if PRESENT. Overall status is READY FOR QA REVIEW, NEEDS REVISION, or "
    f"MAJOR GAPS. Record the review by calling the {TOOL_NAME} tool.\n\n"
    "CHECKLIST ITEMS TO EVALUATE:\n"
)


def _create(client, **kwargs):
    """messages.create with 3 attempts and exponential backoff on transient API errors."""
    max_retries, base_delay = 3, 5  # seconds
    for attempt in range(1, max_retries + 1):
        try:
            return client.messages.create(**kwargs)
        except anthropic.APIError as exc:
            if attempt == max_retries:
                raise
            delay = base_delay * (2 ** (attempt - 1))  # 5s, 10s
            print(
                f"      API error on attempt {attempt}/{max_retries}: {exc}. "
                f"Retrying in {delay}s...",
                file=sys.stderr,
            )
            time.sleep(delay)


def build_request(sop_text: str, sop_type: str, device_class: str, model: str | None = None) -> dict:
    """messages.create kwargs for one review (shared by call_claude and eval/run_eval.py batches)."""
    cfg = load_config()
    model = model or cfg["default_model"]
    forced = cfg["models"].get(model, {}).get("forced_tool_choice", True)
    tool = {
        "name": TOOL_NAME,
        "description": "Record the 21 CFR 820 compliance review of the SOP.",
        "input_schema": Review.model_json_schema(),
    }
    if forced:
        tool_choice = {"type": "tool", "name": TOOL_NAME}
    else:  # models that 400 on forced tool_choice: strict schema + prompt instruction
        tool["strict"] = True
        tool_choice = {"type": "auto"}

    # Static per SOP type (no timestamps/ids), so the tools+system prefix is cacheable.
    system = [{
        "type": "text",
        "text": SYSTEM_PREAMBLE + build_checklist_text(sop_type),
        "cache_control": {"type": "ephemeral"},
    }]
    messages = [{"role": "user", "content": (
        f"DEVICE CLASS: {device_class}\nNOTE: {CLASS_NOTES[device_class]}\n\n"
        f"SOP TYPE: {sop_type.upper()}\n\n"
        f"--- SOP TEXT START ---\n{sop_text}\n--- SOP TEXT END ---"
    )}]
    return {"model": model, "max_tokens": 16000, "system": system, "tools": [tool],
            "tool_choice": tool_choice, "messages": messages}


def call_claude(
    sop_text: str, sop_type: str, device_class: str, model: str | None = None
) -> tuple[Review, dict]:
    """Review the SOP via a single forced tool call and validate it against schemas.Review.

    A schema-invalid tool call is sent back once as an is_error tool_result; a second
    invalid call raises ValueError.

    Returns:
        (review, meta) where meta has model, usage token counts (summed over attempts),
        latency_s (wall clock) and attempts.
    """
    req = build_request(sop_text, sop_type, device_class, model)
    # Credentials: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, or an `ant auth login` profile.
    client = anthropic.Anthropic()
    model, messages = req["model"], req["messages"]
    usage = dict.fromkeys(
        ["input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"], 0
    )
    context = {"allowed_ids": checklist_ids(sop_type)}
    start = time.perf_counter()
    for attempt in (1, 2):
        message = _create(client, **req)
        for k in usage:
            usage[k] += getattr(message.usage, k, 0) or 0
        block = next((b for b in message.content if b.type == "tool_use"), None)
        try:
            if block is None:
                raise ValueError(f"no {TOOL_NAME} tool call in response")
            review = Review.model_validate(block.input, context=context)
            return review, {"model": model, "usage": usage, "attempts": attempt,
                            "latency_s": round(time.perf_counter() - start, 3)}
        except (ValidationError, ValueError) as exc:
            if attempt == 2:
                raise ValueError(f"Claude output failed schema validation twice: {exc}") from exc
            messages.append({"role": "assistant", "content": message.content})
            fix = f"Invalid {TOOL_NAME} input:\n{exc}\nCall {TOOL_NAME} again with corrected input."
            messages.append({"role": "user", "content": (
                [{"type": "tool_result", "tool_use_id": block.id, "content": fix, "is_error": True}]
                if block else fix
            )})


# ---------------------------------------------------------------------------
# PDF REPORT GENERATION
# ---------------------------------------------------------------------------

STATUS_COLORS: dict[str, colors.Color] = {
    "PRESENT": colors.HexColor("#27AE60"),       # green
    "INCOMPLETE": colors.HexColor("#F39C12"),    # amber
    "MISSING": colors.HexColor("#E74C3C"),       # red
}

OVERALL_COLORS: dict[str, colors.Color] = {
    "READY FOR QA REVIEW": colors.HexColor("#27AE60"),
    "NEEDS REVISION": colors.HexColor("#F39C12"),
    "MAJOR GAPS": colors.HexColor("#E74C3C"),
}


def _make_styles() -> dict:
    """Build a dictionary of ReportLab paragraph styles used in the report."""
    base = getSampleStyleSheet()

    styles = {
        "title": ParagraphStyle(
            "ReportTitle",
            parent=base["Title"],
            fontSize=22,
            textColor=colors.HexColor("#1A252F"),
            spaceAfter=6,
        ),
        "subtitle": ParagraphStyle(
            "Subtitle",
            parent=base["Normal"],
            fontSize=11,
            textColor=colors.HexColor("#5D6D7E"),
            spaceAfter=4,
        ),
        "heading": ParagraphStyle(
            "SectionHeading",
            parent=base["Heading2"],
            fontSize=13,
            textColor=colors.HexColor("#1A252F"),
            spaceBefore=14,
            spaceAfter=6,
        ),
        "cell": ParagraphStyle(
            "TableCell",
            parent=base["Normal"],
            fontSize=8,
            leading=11,
            wordWrap="LTR",
        ),
        "cell_bold": ParagraphStyle(
            "TableCellBold",
            parent=base["Normal"],
            fontSize=8,
            leading=11,
            fontName="Helvetica-Bold",
        ),
        "badge": ParagraphStyle(
            "Badge",
            parent=base["Normal"],
            fontSize=18,
            fontName="Helvetica-Bold",
            textColor=colors.white,
            alignment=TA_CENTER,
        ),
        "footer": ParagraphStyle(
            "Footer",
            parent=base["Normal"],
            fontSize=7,
            textColor=colors.HexColor("#95A5A6"),
            alignment=TA_CENTER,
        ),
        "rationale": ParagraphStyle(
            "Rationale",
            parent=base["Normal"],
            fontSize=9,
            leading=13,
            textColor=colors.HexColor("#2C3E50"),
            backColor=colors.HexColor("#EBF5FB"),
            borderPadding=(6, 6, 6, 6),
        ),
    }
    return styles


def _scorecard_table(findings: list[dict], styles: dict) -> Table:
    """Build the summary scorecard table showing pass/fail counts by status.

    Args:
        findings: List of finding dicts from Claude's response.
        styles: Dict of paragraph styles.

    Returns:
        A ReportLab Table object ready to add to the story.
    """
    total = len(findings)
    present = sum(1 for f in findings if f["status"] == "PRESENT")
    incomplete = sum(1 for f in findings if f["status"] == "INCOMPLETE")
    missing = sum(1 for f in findings if f["status"] == "MISSING")

    data = [
        [
            Paragraph("<b>Total Items</b>", styles["cell_bold"]),
            Paragraph("<b>PRESENT</b>", styles["cell_bold"]),
            Paragraph("<b>INCOMPLETE</b>", styles["cell_bold"]),
            Paragraph("<b>MISSING</b>", styles["cell_bold"]),
            Paragraph("<b>Pass Rate</b>", styles["cell_bold"]),
        ],
        [
            Paragraph(str(total), styles["cell"]),
            Paragraph(str(present), styles["cell"]),
            Paragraph(str(incomplete), styles["cell"]),
            Paragraph(str(missing), styles["cell"]),
            Paragraph(
                f"{present / total * 100:.0f}%" if total else "N/A",
                styles["cell"],
            ),
        ],
    ]

    col_width = (7.5 * inch) / 5
    tbl = Table(data, colWidths=[col_width] * 5)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1A252F")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (1, 1), (1, 1), colors.HexColor("#D5F5E3")),
                ("BACKGROUND", (2, 1), (2, 1), colors.HexColor("#FDEBD0")),
                ("BACKGROUND", (3, 1), (3, 1), colors.HexColor("#FADBD8")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#BDC3C7")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white]),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return tbl


def _findings_table(findings: list[dict], styles: dict) -> Table:
    """Build the detailed findings table.

    Args:
        findings: List of finding dicts from Claude's response.
        styles: Dict of paragraph styles.

    Returns:
        A ReportLab Table object.
    """
    header = [
        Paragraph("<b>ID</b>", styles["cell_bold"]),
        Paragraph("<b>Checklist Item</b>", styles["cell_bold"]),
        Paragraph("<b>Reg. Section</b>", styles["cell_bold"]),
        Paragraph("<b>Status</b>", styles["cell_bold"]),
        Paragraph("<b>Evidence / Gap</b>", styles["cell_bold"]),
        Paragraph("<b>Recommendation</b>", styles["cell_bold"]),
    ]
    rows = [header]
    row_styles: list[tuple] = []

    for i, finding in enumerate(findings, start=1):
        status = finding.get("status", "MISSING")
        status_color = STATUS_COLORS.get(status, colors.grey)
        bg_color = {
            "PRESENT": colors.HexColor("#EAFAF1"),
            "INCOMPLETE": colors.HexColor("#FEF9E7"),
            "MISSING": colors.HexColor("#FDEDEC"),
        }.get(status, colors.white)

        evidence = str(finding.get("evidence") or "Not found in SOP")
        recommendation = str(finding.get("recommendation") or "—")
        evidence = evidence[:300] + ("…" if len(evidence) > 300 else "")

        row_styles.append(("BACKGROUND", (0, i), (-1, i), bg_color))
        row_styles.append(
            ("BACKGROUND", (3, i), (3, i), status_color)
        )
        row_styles.append(("TEXTCOLOR", (3, i), (3, i), colors.white))

        row = [
            Paragraph(escape(str(finding.get("id", ""))), styles["cell_bold"]),
            Paragraph(escape(str(finding.get("item", ""))), styles["cell"]),
            Paragraph(escape(str(finding.get("regulation", ""))), styles["cell"]),
            Paragraph(f"<b>{escape(status)}</b>", styles["cell_bold"]),
            Paragraph(escape(evidence), styles["cell"]),
            Paragraph(escape(recommendation), styles["cell"]),
        ]
        rows.append(row)

    col_widths = [0.5 * inch, 1.4 * inch, 1.1 * inch, 0.9 * inch, 2.0 * inch, 1.6 * inch]
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)

    base_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1A252F")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#BDC3C7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("ALIGN", (3, 1), (3, -1), "CENTER"),
    ]
    tbl.setStyle(TableStyle(base_style + row_styles))
    return tbl


def generate_pdf_report(
    review_data: dict,
    output_path: str,
    sop_filename: str,
    device_class: str,
    sop_type: str,
    model: str = "claude-opus-4-8",
) -> None:
    """Render the compliance review results as a professional PDF report.

    Args:
        review_data: Parsed dict from Claude containing overall_status and findings.
        output_path: File path where the PDF will be saved.
        sop_filename: Original SOP file name (shown in the report header).
        device_class: FDA device class I / II / III.
        sop_type: SOP category label.
    """
    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )

    styles = _make_styles()
    story = []

    # ---- HEADER ----
    story.append(Paragraph("SOP Compliance Review Report", styles["title"]))
    story.append(
        Paragraph(
            f"21 CFR Part 820 — Quality System Regulation",
            styles["subtitle"],
        )
    )
    story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor("#1A252F")))
    story.append(Spacer(1, 8))

    # Metadata table
    meta_data = [
        ["Date Generated:", datetime.now(timezone.utc).strftime("%B %d, %Y  %H:%M UTC")],
        ["SOP File:", sop_filename],
        ["Device Class:", f"Class {device_class}"],
        ["SOP Type:", sop_type.capitalize()],
    ]
    meta_tbl = Table(meta_data, colWidths=[1.5 * inch, 5.5 * inch])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#1A252F")),
                ("TEXTCOLOR", (1, 0), (1, -1), colors.HexColor("#5D6D7E")),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 14))

    # ---- OVERALL GMP READINESS BADGE ----
    overall_status = review_data["overall_status"]
    badge_color = OVERALL_COLORS.get(overall_status, colors.grey)

    story.append(Paragraph("Overall GMP Readiness", styles["heading"]))

    badge_data = [[Paragraph(escape(str(overall_status)), styles["badge"])]]
    badge_tbl = Table(badge_data, colWidths=[7.5 * inch])
    badge_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), badge_color),
                ("TOPPADDING", (0, 0), (0, 0), 14),
                ("BOTTOMPADDING", (0, 0), (0, 0), 14),
                ("ROUNDEDCORNERS", [6]),
            ]
        )
    )
    story.append(badge_tbl)
    story.append(Spacer(1, 8))

    # Rationale
    rationale_para = Paragraph(
        f"<b>Rationale:</b> {escape(str(review_data.get('overall_rationale', '')))}",
        styles["rationale"],
    )
    story.append(rationale_para)
    story.append(Spacer(1, 14))

    # ---- SCORECARD ----
    story.append(Paragraph("Summary Scorecard", styles["heading"]))
    story.append(_scorecard_table(review_data["findings"], styles))
    story.append(Spacer(1, 14))

    # ---- DETAILED FINDINGS ----
    story.append(PageBreak())
    story.append(Paragraph("Detailed Compliance Findings", styles["heading"]))
    story.append(Spacer(1, 6))
    story.append(_findings_table(review_data["findings"], styles))

    # ---- FOOTER ----
    story.append(Spacer(1, 20))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#BDC3C7")))
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            f"Generated by Claude {escape(model)} | Anthropic API | "
            "For quality review use only — not a substitute for qualified regulatory counsel.",
            styles["footer"],
        )
    )

    doc.build(story)


# ---------------------------------------------------------------------------
# CLI ENTRY POINT
# ---------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments.

    Returns:
        Namespace containing all parsed argument values.
    """
    parser = argparse.ArgumentParser(
        prog="sop_review.py",
        description="AI-powered 21 CFR 820 SOP compliance review tool (powered by Claude).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python sop_review.py --file sample_sop.txt --sop-type cleaning --device-class II
  python sop_review.py --file my_mfg_sop.docx --sop-type manufacturing --device-class III --output report.pdf
  python sop_review.py --file acme_orthonav_sop.pdf --sop-type inspection --device-class III --output orthonav_report.pdf
  python sop_review.py --file sop.pdf --sop-type complaint --device-class III --json-output findings.json
        """,
    )
    parser.add_argument(
        "--file",
        required=True,
        metavar="PATH",
        help="Path to the SOP file (.txt, .docx, or .pdf)",
    )
    parser.add_argument(
        "--output",
        default="./sop_review_report.pdf",
        metavar="PATH",
        help="Output path for the PDF report (default: ./sop_review_report.pdf)",
    )
    parser.add_argument(
        "--json-output",
        default=None,
        metavar="PATH",
        help="Optional path to also save the raw Claude JSON response (e.g. findings.json)",
    )
    parser.add_argument(
        "--device-class",
        required=True,
        choices=["I", "II", "III"],
        help="FDA device class: I, II, or III",
    )
    parser.add_argument(
        "--sop-type",
        required=True,
        choices=["manufacturing", "calibration", "cleaning", "inspection", "complaint"],
        help="SOP type: manufacturing | calibration | cleaning | inspection | complaint",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Claude model ID (default: default_model in eval/config.yaml)",
    )
    return parser.parse_args()


def main() -> None:
    """Main entry point — orchestrates file reading, API call, and PDF generation."""
    args = parse_args()

    print(f"[1/4] Reading SOP file: {args.file}")
    try:
        sop_text = read_sop_file(args.file)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    model = args.model or load_config()["default_model"]
    print(
        f"[2/4] Sending to Claude (model: {model}) "
        f"— SOP type: {args.sop_type}, Device class: {args.device_class}"
    )
    try:
        review, meta = call_claude(sop_text, args.sop_type, args.device_class, model)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(
            f"ERROR: Claude API call failed — {exc}\n"
            "Credentials: set ANTHROPIC_API_KEY (e.g. 'sk-ant-...') or run `ant auth login`.",
            file=sys.stderr,
        )
        sys.exit(1)

    u = meta["usage"]
    print(
        f"[3/4] Structured review validated (attempts: {meta['attempts']}, "
        f"{meta['latency_s']}s; tokens in {u['input_tokens']} / out {u['output_tokens']} / "
        f"cache write {u['cache_creation_input_tokens']} / cache read {u['cache_read_input_tokens']})"
    )
    review_data = review.model_dump()

    findings = review_data["findings"]
    present_count = sum(1 for f in findings if f["status"] == "PRESENT")
    print(
        f"      Overall status: {review_data['overall_status']} "
        f"({present_count}/{len(findings)} items PRESENT)"
    )

    # Optional JSON output
    if args.json_output:
        json_path = Path(args.json_output)
        json_path.write_text(
            json.dumps(review_data, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"      JSON saved to: {args.json_output}")

    print(f"[4/4] Generating PDF report: {args.output}")
    generate_pdf_report(
        review_data=review_data,
        output_path=args.output,
        sop_filename=Path(args.file).name,
        device_class=args.device_class,
        sop_type=args.sop_type,
        model=model,
    )

    print(f"\nDone. Report saved to: {args.output}")

    # Optional 21 CFR Part 11 hook: only when PART11_AUDIT_URL is set. A failure here never
    # fails the review; it is reported so the record can be submitted again.
    if part11.base_url():
        try:
            rec = part11.record_review(
                review_data, Path(args.file).name, args.sop_type, args.device_class
            )
            print(
                f"Part 11: review recorded as {rec['record_id']} "
                f"(sha256 {rec['record_hash']}). Approve with:\n"
                f"  python part11.py sign --record-id {rec['record_id']} --signer <approver>"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: Part 11 audit trail not updated — {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
