"""
Report -> PDF.

The reports are Markdown written by an LLM. This turns that Markdown into a properly laid-out PDF:
headings, paragraphs, bullet and numbered lists, bold/italic, simple tables, clickable source links,
word wrapping, and page numbers.

ReportLab's built-in fonts (Helvetica) only cover the Windows-1252 character set. LLMs like
characters outside it (non-breaking hyphens, narrow spaces, arrows, "approximately" signs), which
would print as black boxes, so `_clean` maps them to plain equivalents first.
"""
import re
import unicodedata
from datetime import UTC, datetime
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

_CHAR_MAP = {
    "‐": "-", "‑": "-", "‒": "-", "−": "-",       # hyphens and minus
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " ",
    "​": "", "‌": "", "‍": "", "﻿": "",          # zero-width characters
    "≈": "~", "→": "->", "←": "<-", "↔": "<->", "⇒": "=>",
    "≤": "<=", "≥": ">=", "≠": "!=", "×": "x",
    "↑": "up ", "↓": "down ", "✓": "yes", "✔": "yes", "✗": "no", "✘": "no",
    "【": "[", "】": "]",                                     # gpt-oss citation brackets
}
_LINK_RE = re.compile(r"(https?://[^\s<>()\]]+)")


def _clean(text: str) -> str:
    """Map characters the PDF font can't draw to plain ones; drop whatever is still unprintable."""
    out = []
    for ch in text:
        ch = _CHAR_MAP.get(ch, ch)
        try:
            ch.encode("cp1252")
            out.append(ch)
        except UnicodeEncodeError:
            ascii_ = unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
            out.append(ascii_)
    return "".join(out)


def _inline(text: str) -> str:
    """Markdown inline syntax -> ReportLab paragraph markup (escaped first, so it is safe)."""
    t = escape(_clean(text))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"__(.+?)__", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"`([^`]+)`", r'<font face="Courier">\1</font>', t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<link href="\2" color="#1a56db">\1</link>', t)
    t = re.sub(r'(?<!href=")' + _LINK_RE.pattern, r'<link href="\1" color="#1a56db">\1</link>', t)
    return t


def _styles() -> dict:
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontName="Helvetica", fontSize=10.5,
                          leading=15, spaceAfter=6, alignment=TA_LEFT)
    return {
        "title": ParagraphStyle("title", parent=base["Title"], fontName="Helvetica-Bold", fontSize=20,
                                leading=25, alignment=TA_LEFT, spaceAfter=4),
        "meta": ParagraphStyle("meta", parent=body, fontSize=9, textColor=colors.HexColor("#6b7280")),
        "h1": ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=16, leading=20,
                             spaceBefore=12, spaceAfter=6),
        "h2": ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=13.5, leading=18,
                             spaceBefore=12, spaceAfter=5, textColor=colors.HexColor("#1e3a8a")),
        "h3": ParagraphStyle("h3", parent=body, fontName="Helvetica-Bold", fontSize=11.5, leading=15,
                             spaceBefore=8, spaceAfter=4),
        "body": body,
        "bullet": ParagraphStyle("bullet", parent=body, spaceAfter=2),
        "source": ParagraphStyle("source", parent=body, fontSize=9, leading=12.5, spaceAfter=3),
        "cell": ParagraphStyle("cell", parent=body, fontSize=9, leading=12, spaceAfter=0),
    }


def _table(rows: list[str], st: dict, width: float):
    cells = []
    for row in rows:
        parts = [c.strip() for c in row.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", p or "--") for p in parts):
            continue  # the |---|---| separator line
        cells.append(parts)
    if not cells:
        return None
    ncols = max(len(r) for r in cells)
    head = ParagraphStyle("cellhead", parent=st["cell"], fontName="Helvetica-Bold")
    data = [[Paragraph(_inline(r[i]) if i < len(r) else "", head if n == 0 else st["cell"]) for i in range(ncols)]
            for n, r in enumerate(cells)]
    t = Table(data, colWidths=[width / ncols] * ncols, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9ca3af")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def _flowables(markdown: str, st: dict, width: float) -> list:
    out: list = []
    para: list[str] = []
    items: list[str] = []
    ordered = False
    table_rows: list[str] = []
    in_sources = False

    def flush_para():
        if para:
            out.append(Paragraph(_inline(" ".join(para)), st["source"] if in_sources else st["body"]))
            para.clear()

    def flush_list():
        nonlocal ordered
        if items:
            out.append(ListFlowable(
                [ListItem(Paragraph(_inline(i), st["bullet"]), leftIndent=14) for i in items],
                bulletType="1" if ordered else "bullet", start="1" if ordered else "•",
                leftIndent=14, bulletFontSize=9 if not ordered else 10,
                bulletFormat="%s." if ordered else None,
            ))
            out.append(Spacer(1, 4))
            items.clear()

    def flush_table():
        if table_rows:
            t = _table(table_rows, st, width)
            if t is not None:
                out.extend([t, Spacer(1, 8)])
            table_rows.clear()

    def flush_text():
        flush_para()
        flush_list()

    for raw in markdown.replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("|") and stripped.count("|") >= 2:
            flush_text()
            table_rows.append(stripped)
            continue
        flush_table()
        if not stripped:
            flush_text()
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_text()
            level = len(heading.group(1))
            text = heading.group(2).strip().strip("#").strip()
            in_sources = text.lower().strip("*: ") in {"sources", "references"}
            out.append(Paragraph(_inline(text), st["h1" if level == 1 else "h2" if level == 2 else "h3"]))
            continue
        if re.fullmatch(r"[-*_]{3,}", stripped):
            flush_text()
            out.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#d1d5db"),
                                  spaceBefore=4, spaceAfter=8))
            continue
        bullet = re.match(r"^[-*+•]\s+(.*)$", stripped)
        number = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if bullet or number:
            flush_para()
            if items and ordered != bool(number):
                flush_list()
            ordered = bool(number)
            items.append((bullet or number).group(1))
            continue
        if in_sources and re.match(r"^\[\d+\]", stripped):
            flush_text()
            out.append(Paragraph(_inline(stripped), st["source"]))
            continue
        if items and raw[:1].isspace():
            items[-1] += " " + stripped  # wrapped continuation of a list item
            continue
        flush_list()
        para.append(stripped)
    flush_text()
    flush_table()
    return out


def render_report_pdf(title: str, content: str) -> bytes:
    buffer = BytesIO()
    margin = 18 * mm
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=margin, rightMargin=margin,
                            topMargin=margin, bottomMargin=margin, title=_clean(title)[:200],
                            author="Research Agent")
    st = _styles()
    created = datetime.now(UTC).strftime("%d %b %Y, %H:%M UTC")
    story = [
        Paragraph(escape(_clean(title)), st["title"]),
        Paragraph(f"Research report &middot; generated {created}", st["meta"]),
        HRFlowable(width="100%", thickness=1, color=colors.HexColor("#1e3a8a"), spaceBefore=4, spaceAfter=10),
    ]
    story += _flowables(content, st, doc.width)

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#6b7280"))
        short = _clean(title)
        canvas.drawString(margin, 10 * mm, short if len(short) <= 90 else short[:87].rsplit(" ", 1)[0] + "...")
        canvas.drawRightString(A4[0] - margin, 10 * mm, f"Page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
