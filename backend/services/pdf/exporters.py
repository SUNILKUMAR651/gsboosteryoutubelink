from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from docx import Document as DocxDocument
from docx.shared import Pt


def export_markdown(title: str, metadata: Dict[str, Any], blocks: List[Dict[str, Any]], output_path: Path) -> Path:
    lines = [
        f"# {title}",
        "",
        f"- **Subject:** {metadata.get('subject', 'General')}",
        f"- **Mode:** {metadata.get('extraction_mode', 'board_exact')}",
        f"- **Teacher / Channel:** {metadata.get('teacher_name') or metadata.get('channel_name') or 'Authorized Lecture'}",
        f"- **Source:** {metadata.get('source_url') or 'Uploaded Lecture Video'}",
        "",
        "---",
        "",
    ]

    for blk in blocks:
        ts = float(blk.get("timestamp_start", 0.0))
        ts_str = f"{int(ts // 60):02d}:{int(ts % 60):02d}"
        btype = blk.get("block_type", "paragraph")
        text = str(blk.get("original_text", "")).strip()
        latex = blk.get("latex")
        prefix = "[Audio] " if blk.get("source_channel") == "audio_transcript" else ""

        if btype == "heading":
            lines.append(f"## {text} `[{ts_str}]`\n")
        elif btype == "question":
            lines.append(f"**{text}** `[{ts_str}]`\n")
        elif btype in {"equation", "solution_step"}:
            lines.append(f"$${latex or text}$$  `[{ts_str}]`\n")
        elif btype == "correction":
            lines.append(f"> **Teacher Correction `[{ts_str}]`:** {text}\n")
        else:
            lines.append(f"{prefix}{text} `[{ts_str}]`\n")

        if blk.get("math_warning"):
            lines.append(f"> *Math Consistency Note:* {blk['math_warning']}\n")

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def export_plain_text(title: str, metadata: Dict[str, Any], blocks: List[Dict[str, Any]], output_path: Path) -> Path:
    lines = [
        title,
        "=" * len(title),
        f"Subject: {metadata.get('subject', 'General')} | Mode: {metadata.get('extraction_mode', 'board_exact')}",
        "",
    ]
    for blk in blocks:
        ts = float(blk.get("timestamp_start", 0.0))
        ts_str = f"{int(ts // 60):02d}:{int(ts % 60):02d}"
        prefix = "[Audio] " if blk.get("source_channel") == "audio_transcript" else ""
        lines.append(f"[{ts_str}] {prefix}{blk.get('original_text', '')}")
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def export_structured_json(title: str, metadata: Dict[str, Any], blocks: List[Dict[str, Any]], output_path: Path) -> Path:
    payload = {
        "title": title,
        "metadata": metadata,
        "blocks": blocks,
    }
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return output_path


def export_docx(title: str, metadata: Dict[str, Any], blocks: List[Dict[str, Any]], output_path: Path) -> Path:
    doc = DocxDocument()
    h = doc.add_heading(title, level=0)
    h.runs[0].font.size = Pt(20)

    meta_para = doc.add_paragraph(
        f"Subject: {metadata.get('subject', 'General')} | "
        f"Mode: {metadata.get('extraction_mode', 'board_exact')} | "
        f"Source: {metadata.get('teacher_name') or metadata.get('channel_name') or 'Lecture Recording'}"
    )
    meta_para.runs[0].italic = True

    for blk in blocks:
        ts = float(blk.get("timestamp_start", 0.0))
        ts_str = f"{int(ts // 60):02d}:{int(ts % 60):02d}"
        btype = blk.get("block_type", "paragraph")
        text = str(blk.get("original_text", "")).strip()
        prefix = "[Audio] " if blk.get("source_channel") == "audio_transcript" else ""

        if btype == "heading":
            doc.add_heading(f"{text} [{ts_str}]", level=1)
        elif btype == "question":
            p = doc.add_paragraph()
            run = p.add_run(f"{text} [{ts_str}]")
            run.bold = True
        elif btype in {"equation", "solution_step"}:
            p = doc.add_paragraph(f"    {text}   [{ts_str}]")
            if blk.get("latex"):
                p2 = doc.add_paragraph(f"    LaTeX: {blk['latex']}")
                p2.runs[0].font.size = Pt(9)
        else:
            doc.add_paragraph(f"{prefix}{text} [{ts_str}]")

    doc.save(str(output_path))
    return output_path
