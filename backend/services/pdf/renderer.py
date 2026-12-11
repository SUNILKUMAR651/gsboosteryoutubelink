from __future__ import annotations

import base64
from functools import lru_cache
import html
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer

from services.api.app.core.config import ROOT_DIR, get_settings
from services.api.app.core.security import sanitize_html


@dataclass
class RenderedPdfArtifact:
    file_path: str
    preview_file_path: str
    page_count: int
    file_size_bytes: int
    renderer_used: str


def _encode_image_data_uri(image_path: str) -> Optional[str]:
    if not image_path:
        return None
    p = Path(image_path)
    if not p.exists() or not p.is_file():
        return None
    try:
        raw_bytes = p.read_bytes()
        if len(raw_bytes) > 120 * 1024 and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            img = cv2.imread(str(p))
            if img is not None:
                h, w = img.shape[:2]
                if w > 960:
                    scale = 960.0 / float(w)
                    img = cv2.resize(img, (960, max(1, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 82])
                if ok:
                    return f"data:image/jpeg;base64,{base64.b64encode(buf.tobytes()).decode('ascii')}"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        ext = p.suffix.lower().lstrip(".") or "png"
        return f"data:image/{ext};base64,{b64}"
    except Exception:
        return None


@lru_cache(maxsize=1)
def _find_local_katex_assets() -> tuple[str, str]:
    candidates = [
        ROOT_DIR.parent / "frontend" / "node_modules" / "katex" / "dist",
        ROOT_DIR / "frontend" / "node_modules" / "katex" / "dist",
        ROOT_DIR / "apps" / "web" / "node_modules" / "katex" / "dist",
    ]
    for katex_dir in candidates:
        css_path = katex_dir / "katex.min.css"
        js_path = katex_dir / "katex.min.js"
        if css_path.exists() and js_path.exists():
            return css_path.read_text(encoding="utf-8"), js_path.read_text(encoding="utf-8")
    return "", ""


def _render_latex_fallback_html(latex: str, original_text: str) -> str:
    """Provide clean HTML typesetting even when KaTeX JS/font runtime is unavailable."""
    safe_orig = html.escape(original_text)
    safe_tex = html.escape(latex)
    return f'<span class="bv-katex-target" data-latex="{safe_tex}">{safe_orig}</span>'


def build_pdf_html(
    *,
    title: str,
    metadata: Dict[str, Any],
    blocks: List[Dict[str, Any]],
    frames: Optional[List[Dict[str, Any]]] = None,
    template_name: str = "academic_notes",
    page_size: str = "A4_PORTRAIT",
    hybrid_snapshots: bool = False,
    include_source_timestamps: bool = True,
    include_toc: bool = True,
) -> str:
    safe_title = html.escape(title)
    subject = html.escape(str(metadata.get("subject", "General")))
    chapter = html.escape(str(metadata.get("chapter_name") or ""))
    teacher = html.escape(str(metadata.get("teacher_name") or metadata.get("channel_name") or "Authorized Lecture"))
    source_url = html.escape(str(metadata.get("source_url") or "Uploaded Video Recording"))
    mode = html.escape(str(metadata.get("extraction_mode", "board_exact")).replace("_", " ").title())

    css_page_size = {
        "A4_PORTRAIT": "A4 portrait",
        "A4_LANDSCAPE": "A4 landscape",
        "LETTER": "letter portrait",
    }.get(page_size, "A4 portrait")

    is_two_col = template_name == "two_column"
    is_compact = template_name == "compact_revision"
    is_math = template_name == "math_focused"
    is_snapshot = template_name == "original_snapshot"
    is_hybrid = template_name == "hybrid_verification" or hybrid_snapshots

    headings = [b for b in blocks if b.get("block_type") == "heading"]
    toc_html = ""
    if include_toc and headings and not is_compact:
        items = "".join(
            f'<li><span>{html.escape(str(h.get("original_text", "")))}</span>'
            f'<span class="toc-ts">{int(float(h.get("timestamp_start", 0)) // 60):02d}:{int(float(h.get("timestamp_start", 0)) % 60):02d}</span></li>'
            for h in headings[:20]
        )
        toc_html = f'<div class="toc-card"><h3>Contents</h3><ul>{items}</ul></div>'

    body_parts: List[str] = []

    if is_snapshot and frames:
        for idx, fr in enumerate(frames):
            ts = float(fr.get("timestamp_sec", 0.0))
            ts_str = f"{int(ts // 60):02d}:{int(ts % 60):02d}"
            uri = _encode_image_data_uri(str(fr.get("enhanced_image_path") or fr.get("raw_image_path") or ""))
            if not uri:
                continue
            body_parts.append(
                f'<div class="snapshot-card">'
                f'<div class="snapshot-head">Board State #{idx + 1} · Timestamp {ts_str}</div>'
                f'<img src="{uri}" alt="Board snapshot at {ts_str}" />'
                f"</div>"
            )
    else:
        # Group consecutive solution steps / equations into non-breakable math chains
        i = 0
        while i < len(blocks):
            blk = blocks[i]
            btype = blk.get("block_type", "paragraph")
            text = str(blk.get("original_text", "")).strip()
            ts = float(blk.get("timestamp_start", 0.0))
            ts_str = f"{int(ts // 60):02d}:{int(ts % 60):02d}"
            ts_badge = f'<span class="ts-badge">{ts_str}</span>' if include_source_timestamps else ""

            if btype in {"equation", "solution_step"}:
                chain_html: List[str] = []
                chain_frames: List[str] = []
                j = i
                while j < len(blocks) and blocks[j].get("block_type") in {"equation", "solution_step"} and len(chain_html) < 10:
                    cur = blocks[j]
                    c_tex = str(cur.get("latex") or cur.get("original_text") or "")
                    c_orig = str(cur.get("original_text") or "")
                    c_ts = float(cur.get("timestamp_start", 0.0))
                    c_ts_str = f"{int(c_ts // 60):02d}:{int(c_ts % 60):02d}"
                    warn = (
                        f'<div class="math-warning">Note: {html.escape(str(cur["math_warning"]))}</div>'
                        if cur.get("math_warning")
                        else ""
                    )
                    chain_html.append(
                        f'<div class="math-step">'
                        f'<span class="step-num">Step {j - i + 1}</span>'
                        f'<div class="step-expr">{_render_latex_fallback_html(c_tex, c_orig)}</div>'
                        f'{f"<span class=ts-badge>{c_ts_str}</span>" if include_source_timestamps else ""}'
                        f"</div>{warn}"
                    )
                    if is_hybrid and cur.get("source_image_reference") and cur["source_image_reference"] not in chain_frames:
                        chain_frames.append(cur["source_image_reference"])
                    j += 1

                snap_html = ""
                if is_hybrid and chain_frames:
                    uri = _encode_image_data_uri(chain_frames[0])
                    if uri:
                        snap_html = f'<div class="hybrid-thumb"><img src="{uri}" alt="Source board reference" /></div>'

                body_parts.append(f'<div class="math-chain">{"".join(chain_html)}{snap_html}</div>')
                i = j
                continue

            safe_text = sanitize_html(html.escape(text))
            audio_tag = '<span class="audio-pill">Spoken Audio</span> ' if blk.get("source_channel") == "audio_transcript" else ""

            if btype == "heading":
                body_parts.append(f'<h2 class="section-heading">{safe_text} {ts_badge}</h2>')
            elif btype == "question":
                body_parts.append(f'<div class="question-box">{safe_text} {ts_badge}</div>')
            elif btype == "correction":
                body_parts.append(f'<div class="correction-box"><strong>Teacher Correction:</strong> {safe_text} {ts_badge}</div>')
            elif btype == "diagram":
                svg_markup = blk.get("svg_markup")
                img_uri = _encode_image_data_uri(str(blk.get("source_image_reference") or ""))
                visual = svg_markup if svg_markup else (f'<img src="{img_uri}" alt="Board Diagram" />' if img_uri else "")
                body_parts.append(f'<div class="diagram-box">{visual}<div class="diagram-cap">{safe_text} {ts_badge}</div></div>')
            else:
                thumb = ""
                if is_hybrid and blk.get("source_image_reference"):
                    uri = _encode_image_data_uri(str(blk["source_image_reference"]))
                    if uri:
                        thumb = f'<div class="hybrid-thumb"><img src="{uri}" alt="Source board" /></div>'
                body_parts.append(f'<div class="note-block">{audio_tag}{safe_text} {ts_badge}{thumb}</div>')

            i += 1

    katex_css, katex_js = _find_local_katex_assets()
    katex_script_block = ""
    if katex_js:
        katex_script_block = f"""
        <style>{katex_css}</style>
        <script>{katex_js}</script>
        <script>
        document.addEventListener("DOMContentLoaded", function() {{
          if (!window.katex) return;
          document.querySelectorAll(".bv-katex-target").forEach(function(el) {{
            try {{
              var tex = el.getAttribute("data-latex") || el.textContent;
              window.katex.render(tex, el, {{ throwOnError: false, displayMode: false }});
            }} catch (e) {{}}
          }});
        }});
        </script>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{safe_title}</title>
{katex_script_block}
<style>
  @page {{
    size: {css_page_size};
    margin: {"12mm 11mm 14mm 11mm" if is_compact else "16mm 15mm 18mm 15mm"};
    @bottom-center {{
      content: "BoardVerse AI · Page " counter(page) " of " counter(pages);
      font-size: 9px;
      color: #64748b;
      font-family: 'Noto Sans Devanagari', 'Nirmala UI', 'Mangal', 'Inter', sans-serif;
    }}
  }}
  body {{
    font-family: 'Noto Sans Devanagari', 'Nirmala UI', 'Mangal', 'Inter', 'Segoe UI', sans-serif;
    color: #0f172a;
    background: #ffffff;
    font-size: {"9.5pt" if is_compact else "10.5pt"};
    line-height: {"1.4" if is_compact else "1.6"};
    margin: 0;
  }}
  .doc-header {{
    border-bottom: 2px solid #065f46;
    padding-bottom: 10px;
    margin-bottom: 14px;
  }}
  .brand-tag {{
    font-size: 8.5pt;
    font-weight: 700;
    color: #059669;
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }}
  h1.doc-title {{
    margin: 4px 0 6px 0;
    font-size: 18pt;
    color: #064e3b;
  }}
  .meta-grid {{
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    font-size: 8.5pt;
    color: #475569;
  }}
  .toc-card {{
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    border-left: 3px solid #059669;
    padding: 10px 14px;
    border-radius: 6px;
    margin-bottom: 14px;
    break-inside: avoid;
  }}
  .toc-card h3 {{ margin: 0 0 6px 0; font-size: 10.5pt; color: #064e3b; }}
  .toc-card ul {{ list-style: none; padding: 0; margin: 0; }}
  .toc-card li {{ display: flex; justify-content: space-between; font-size: 9pt; padding: 2px 0; border-bottom: 1px dotted #e2e8f0; }}
  .content-body {{
    column-count: {2 if is_two_col else 1};
    column-gap: 20px;
    column-rule: {"1px solid #cbd5e1" if is_two_col else "none"};
  }}
  .section-heading {{
    font-size: 12.5pt;
    color: #064e3b;
    border-bottom: 1px solid #d1fae5;
    padding-bottom: 3px;
    margin: 14px 0 8px 0;
    break-after: avoid;
  }}
  .question-box {{
    background: #ecfdf5;
    border-left: 3px solid #059669;
    padding: 8px 10px;
    margin: 10px 0;
    border-radius: 4px;
    font-weight: 600;
    break-inside: avoid;
  }}
  .math-chain {{
    background: {"#f8fafc" if is_math else "#fcfdfc"};
    border: 1px solid #d1fae5;
    border-radius: 6px;
    padding: 8px 10px;
    margin: 8px 0 12px 0;
    break-inside: avoid;
  }}
  .math-step {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 4px 0;
    border-bottom: 1px dashed #e2e8f0;
  }}
  .math-step:last-child {{ border-bottom: none; }}
  .step-num {{
    font-size: 8pt;
    color: #059669;
    font-weight: 600;
    min-width: 48px;
  }}
  .step-expr {{
    flex: 1;
    font-family: 'Cambria Math', 'Noto Sans Devanagari', serif;
    font-size: 11pt;
  }}
  .math-warning {{
    font-size: 8pt;
    color: #b45309;
    background: #fffbeb;
    padding: 3px 6px;
    border-radius: 3px;
    margin-top: 2px;
  }}
  .correction-box {{
    background: #fef3c7;
    border-left: 3px solid #d97706;
    padding: 7px 10px;
    margin: 8px 0;
    border-radius: 4px;
    break-inside: avoid;
  }}
  .diagram-box, .snapshot-card {{
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 8px;
    margin: 10px 0;
    text-align: center;
    break-inside: avoid;
  }}
  .diagram-box img, .snapshot-card img, .hybrid-thumb img {{
    max-width: 100%;
    max-height: 260px;
    object-fit: contain;
    border-radius: 4px;
  }}
  .snapshot-head {{
    font-size: 8.5pt;
    font-weight: 600;
    color: #064e3b;
    margin-bottom: 6px;
    text-align: left;
  }}
  .note-block {{
    margin: 6px 0;
    break-inside: avoid;
  }}
  .ts-badge {{
    font-size: 7.5pt;
    color: #047857;
    background: #d1fae5;
    padding: 1px 5px;
    border-radius: 999px;
    margin-left: 6px;
    font-family: monospace;
  }}
  .audio-pill {{
    font-size: 7.5pt;
    background: #e0f2fe;
    color: #0369a1;
    padding: 1px 5px;
    border-radius: 4px;
    font-weight: 600;
  }}
  .doc-footer {{
    margin-top: 18px;
    border-top: 1px solid #e2e8f0;
    padding-top: 6px;
    font-size: 8pt;
    color: #64748b;
    display: flex;
    justify-content: space-between;
  }}
</style>
</head>
<body>
  <header class="doc-header">
    <div class="brand-tag">BoardVerse AI · Visual Lecture Extraction</div>
    <h1 class="doc-title">{safe_title}</h1>
    <div class="meta-grid">
      <span><strong>Subject:</strong> {subject}</span>
      {f"<span><strong>Chapter:</strong> {chapter}</span>" if chapter else ""}
      <span><strong>Instructor / Channel:</strong> {teacher}</span>
      <span><strong>Mode:</strong> {mode}</span>
      <span><strong>Source:</strong> {source_url}</span>
    </div>
  </header>
  {toc_html}
  <main class="content-body">
    {"".join(body_parts)}
  </main>
  <footer class="doc-footer">
    <span>BoardVerse AI · Every Lecture. Every Step. Perfectly Preserved.</span>
    <span>Source-faithful board transcription</span>
  </footer>
</body>
</html>"""


def _find_browser_executable() -> Optional[str]:
    candidates = [
        shutil.which("chrome"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def _render_via_headless_browser(html_content: str, output_pdf: Path, page_size: str, *, has_katex: bool = False) -> bool:
    browser_exe = _find_browser_executable()
    if not browser_exe:
        return False

    with tempfile.TemporaryDirectory() as tmpdir:
        html_file = Path(tmpdir) / "note.html"
        html_file.write_text(html_content, encoding="utf-8")

        # Use direct headless Chromium/Chrome/Edge CLI with strict timeout (avoids Playwright IPC pipe hangs)
        try:
            cmd = [
                browser_exe,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-sync",
                "--metrics-recording-only",
                "--no-first-run",
                "--mute-audio",
                f"--print-to-pdf={output_pdf}",
                "--no-pdf-header-footer",
            ]
            if has_katex:
                cmd.append("--virtual-time-budget=350")
            cmd.append(html_file.as_uri())
            subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=False)
            if output_pdf.exists() and output_pdf.stat().st_size > 500:
                return True
        except Exception:
            pass

    return False


def _register_unicode_font() -> str:
    font_candidates = [
        ("Mangal", r"C:\Windows\Fonts\mangal.ttf"),
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ("NotoSansDevanagari", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
    ]
    for name, fpath in font_candidates:
        if Path(fpath).exists():
            try:
                if name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(name, fpath))
                return name
            except Exception:
                continue
    return "Helvetica"


def _render_via_reportlab(
    title: str,
    metadata: Dict[str, Any],
    blocks: List[Dict[str, Any]],
    output_pdf: Path,
    page_size: str,
) -> None:
    font_name = _register_unicode_font()
    psize = {
        "A4_PORTRAIT": A4,
        "A4_LANDSCAPE": landscape(A4),
        "LETTER": LETTER,
    }.get(page_size, A4)

    doc = SimpleDocTemplate(str(output_pdf), pagesize=psize, leftMargin=42, rightMargin=42, topMargin=42, bottomMargin=42)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("BVTitle", parent=styles["Title"], fontName=font_name, fontSize=18, textColor=colors.HexColor("#064e3b"))
    heading_style = ParagraphStyle("BVH2", parent=styles["Heading2"], fontName=font_name, fontSize=13, textColor=colors.HexColor("#065f46"))
    body_style = ParagraphStyle("BVBody", parent=styles["BodyText"], fontName=font_name, fontSize=10.5, leading=15)
    math_style = ParagraphStyle("BVMath", parent=styles["BodyText"], fontName=font_name, fontSize=11, leading=16, leftIndent=14, textColor=colors.HexColor("#0f172a"))

    story = [
        Paragraph(html.escape(title), title_style),
        Paragraph(
            html.escape(
                f"Subject: {metadata.get('subject', 'General')} | "
                f"Mode: {metadata.get('extraction_mode', 'board_exact')} | "
                f"Source: {metadata.get('teacher_name') or metadata.get('channel_name') or 'Authorized Lecture'}"
            ),
            body_style,
        ),
        Spacer(1, 12),
    ]

    for blk in blocks:
        ts = float(blk.get("timestamp_start", 0.0))
        ts_str = f"[{int(ts // 60):02d}:{int(ts % 60):02d}]"
        btype = blk.get("block_type", "paragraph")
        txt = html.escape(str(blk.get("original_text", "")))
        if btype == "heading":
            story.append(Paragraph(f"{txt} {ts_str}", heading_style))
        elif btype in {"equation", "solution_step"}:
            story.append(Paragraph(f"{txt}  <font color='#059669'>{ts_str}</font>", math_style))
        elif btype == "diagram" and blk.get("source_image_reference") and Path(str(blk["source_image_reference"])).exists():
            story.append(RLImage(str(blk["source_image_reference"]), width=260, height=160, kind="proportional"))
            story.append(Paragraph(f"{txt} {ts_str}", body_style))
        else:
            story.append(Paragraph(f"{txt} <font color='#059669'>{ts_str}</font>", body_style))
        story.append(Spacer(1, 5))

    doc.build(story)


def _slice_preview_pdf(full_pdf: Path, preview_pdf: Path, max_pages: int) -> int:
    reader = PdfReader(str(full_pdf))
    total_pages = len(reader.pages)
    writer = PdfWriter()
    for p_idx in range(min(max_pages, total_pages)):
        writer.add_page(reader.pages[p_idx])
    with preview_pdf.open("wb") as fh:
        writer.write(fh)
    return total_pages


def render_document_pdf(
    *,
    title: str,
    metadata: Dict[str, Any],
    blocks: List[Dict[str, Any]],
    frames: Optional[List[Dict[str, Any]]],
    output_pdf: Path,
    preview_pdf: Path,
    template_name: str = "academic_notes",
    page_size: str = "A4_PORTRAIT",
    hybrid_snapshots: bool = False,
    include_source_timestamps: bool = True,
    include_toc: bool = True,
    preview_page_limit: int = 1,
) -> RenderedPdfArtifact:
    settings = get_settings()
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    renderer_used = "reportlab"
    rendered = False

    if settings.ENABLE_PLAYWRIGHT_PDF:
        _, katex_js = _find_local_katex_assets()
        html_doc = build_pdf_html(
            title=title,
            metadata=metadata,
            blocks=blocks,
            frames=frames,
            template_name=template_name,
            page_size=page_size,
            hybrid_snapshots=hybrid_snapshots,
            include_source_timestamps=include_source_timestamps,
            include_toc=include_toc,
        )
        rendered = _render_via_headless_browser(html_doc, output_pdf, page_size, has_katex=bool(katex_js))
        if rendered:
            renderer_used = "playwright_chromium"

    if not rendered:
        _render_via_reportlab(title, metadata, blocks, output_pdf, page_size)
        renderer_used = "reportlab_unicode"

    total_pages = _slice_preview_pdf(output_pdf, preview_pdf, preview_page_limit)
    return RenderedPdfArtifact(
        file_path=str(output_pdf),
        preview_file_path=str(preview_pdf),
        page_count=total_pages,
        file_size_bytes=output_pdf.stat().st_size,
        renderer_used=renderer_used,
    )
