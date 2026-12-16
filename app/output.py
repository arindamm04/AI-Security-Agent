import asyncio
import difflib
import hashlib
from datetime import datetime

from app.config import Config
from app.memory import _model
from app.pdf import render_report_pdf
from app.pool import get_pool


def generate_pdf(title: str, content: str) -> bytes:
    # Proper layout (wrapping, Markdown headings/lists/tables, links, safe characters): see app/pdf.py
    return render_report_pdf(title, content)


def generate_json_report(topic: str, report: str, report_id: str, created_at: datetime) -> dict:
    return {
        "report_id": report_id,
        "topic": topic,
        "report": report,
        "created_at": created_at.isoformat(),
        "word_count": len(report.split()),
        "checksum": hashlib.md5(report.encode()).hexdigest(),
    }


async def get_report_diff(config: Config, topic: str) -> str | None:
    embedding = await asyncio.to_thread(lambda: _model.encode(topic).tolist())
    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT report, created_at FROM reports
            WHERE 1 - (embedding <=> $1::vector) > $2
            ORDER BY created_at DESC LIMIT 2
            """,
            str(embedding), config.ltm_diff_threshold,
        )
        if len(rows) < 2:
            return None
        old_lines = rows[1]["report"].splitlines(keepends=True)
        new_lines = rows[0]["report"].splitlines(keepends=True)
        diff_lines = list(difflib.unified_diff(
            old_lines, new_lines,
            fromfile=f"previous ({rows[1]['created_at'].date()})",
            tofile=f"latest ({rows[0]['created_at'].date()})",
            lineterm="",
        ))
        if not diff_lines:
            return "No significant changes since last report."
        return "\n".join(diff_lines[:config.ltm_diff_limit * 10])
