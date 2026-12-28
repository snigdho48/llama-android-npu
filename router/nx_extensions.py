#!/usr/bin/env python3
"""
NX-AI Extensions Module
- File Generation & Downloads (DOCX, PDF, HTML, MD, Plan, TXT, CSV, JSON, XLSX)
- Web Search & Page Fetch (DuckDuckGo + BeautifulSoup)
- DeepSeek Harness (dsh 0.3.0-rc.4) Headless Streaming
- Chat Session Persistence & CRUD (/sdcard/Download/ai/chats)
"""

import csv
import datetime
import html as html_lib
import io
import json
import mimetypes
import os
import re
import shlex
import signal
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.sax.saxutils as xml_utils
import zipfile

AI_DIR = os.environ.get("NX_AI_DIR", "/sdcard/Download/ai")
FILES_DIR = os.path.join(AI_DIR, "generated", "files")
CHATS_DIR = os.path.join(AI_DIR, "chats")
CHAT_FILES_DIR = os.path.join(CHATS_DIR, "files")

MIME_MAP = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "plan": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

SUPPORTED_FORMATS = ["docx", "pdf", "md", "html", "plan", "txt", "csv", "json", "xlsx"]


def _ensure_dirs():
    for d in (FILES_DIR, CHATS_DIR, CHAT_FILES_DIR):
        os.makedirs(d, exist_ok=True)


def _safe_slug(name: str, fallback: str = "document") -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", (name or "").strip()).strip("-._")
    return s[:64] if s else fallback


def _pdf_clean_text(text: str) -> str:
    repl = {
        "\u2014": "--", "\u2013": "-", "\u2018": "'", "\u2019": "'",
        "\u201c": '"', "\u201d": '"', "\u2022": "*", "\u2026": "...",
        "\u00a0": " ", "\u2192": "->", "\u2190": "<-", "\u2194": "<->",
        "\u2713": "[x]", "\u2714": "[x]", "\u2717": "[ ]", "\u2610": "[ ]",
        "\u2611": "[x]", "\u00b7": "*", "\u2212": "-", "\u00d7": "x",
        "\u2264": "<=", "\u2265": ">=", "\u2260": "!=",
    }
    for k, v in repl.items():
        text = text.replace(k, v)
    out = []
    for ch in text:
        code = ord(ch)
        if 32 <= code <= 126 or ch in ("\n", "\t") or 160 <= code <= 255:
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


def _pdf_escape(s: str) -> str:
    s = _pdf_clean_text(s)
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _strip_md_inline(s: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s


def _parse_markdown_blocks(text: str):
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append({"type": "code", "lang": lang, "text": "\n".join(code_lines)})
            continue
        if re.match(r"^([-*_])\1{2,}$", stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m:
            lvl = min(len(m.group(1)), 3)
            blocks.append({"type": f"h{lvl}", "text": m.group(2).strip()})
            i += 1
            continue
        if "|" in stripped and i + 1 < n and re.match(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1]):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows = []
            while i < n and "|" in lines[i].strip() and lines[i].strip():
                row = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                while len(row) < len(header):
                    row.append("")
                rows.append(row[:len(header)])
                i += 1
            blocks.append({"type": "table", "header": header, "rows": rows})
            continue
        m = re.match(r"^[-*+]\s+(.+)$", stripped)
        if m:
            blocks.append({"type": "bullet", "text": m.group(1).strip()})
            i += 1
            continue
        m = re.match(r"^(\d+)[.)]\s+(.+)$", stripped)
        if m:
            blocks.append({"type": "numbered", "num": m.group(1), "text": m.group(2).strip()})
            i += 1
            continue
        if stripped.startswith(">"):
            q_lines = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append({"type": "quote", "text": " ".join(q_lines)})
            continue
        p_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt or nxt.startswith(("#", "```", ">", "- ", "* ", "+ ")) or re.match(r"^\d+[.)]\s+", nxt):
                break
            if "|" in nxt and i + 1 < n and re.match(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1]):
                break
            p_lines.append(nxt)
            i += 1
        blocks.append({"type": "p", "text": " ".join(p_lines)})
    return blocks


def _build_pdf_bytes(title: str, content: str, one_page: bool = False) -> bytes:
    data, pages = _render_pdf(title, content, 1.0)
    if one_page and pages > 1:
        for scale in (0.95, 0.9, 0.85, 0.8, 0.75, 0.7):
            data, pages = _render_pdf(title, content, scale)
            if pages <= 1:
                break
    return data


def _render_pdf(title: str, content: str, scale: float = 1.0):
    blocks = _parse_markdown_blocks(content)
    page_w, page_h = 612.0, 792.0
    margin_x, margin_top, margin_bottom = 54.0, 62.0, 56.0
    if scale < 1.0:
        margin_top = max(40.0, margin_top * scale)
        margin_bottom = max(40.0, margin_bottom * scale)
    usable_w = page_w - 2 * margin_x

    def S(v):
        return v * scale

    pages = []
    cmds = []
    y = page_h - margin_top

    def new_page():
        nonlocal cmds, y
        if cmds:
            pages.append("\n".join(cmds))
        cmds = []
        y = page_h - margin_top

    def ensure_space(needed: float):
        needed = needed * scale
        if y - needed < margin_bottom:
            new_page()

    def wrap_text(txt: str, font_size: float, max_w: float, mono: bool = False):
        font_size = font_size * scale
        avg_char = font_size * (0.60 if mono else 0.50)
        max_chars = max(16, int(max_w / avg_char))
        words = txt.split(" ")
        lines_out = []
        cur = ""
        for w in words:
            if not cur:
                if len(w) > max_chars:
                    while len(w) > max_chars:
                        lines_out.append(w[:max_chars])
                        w = w[max_chars:]
                    cur = w
                else:
                    cur = w
            elif len(cur) + 1 + len(w) <= max_chars:
                cur = cur + " " + w
            else:
                lines_out.append(cur)
                cur = w
        if cur:
            lines_out.append(cur)
        return lines_out or [""]

    def draw_text(x: float, yy: float, txt: str, font: str = "F1", size: float = 10.5, rgb=(0.16, 0.14, 0.12)):
        size = size * scale
        cmds.append(f"{rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f} rg")
        cmds.append(f"BT /{font} {size:.1f} Tf {x:.2f} {yy:.2f} Td ({_pdf_escape(txt)}) Tj ET")

    if title:
        cmds.append("0.706 0.325 0.184 rg")
        cmds.append(f"{margin_x:.2f} {y - 3:.2f} {usable_w:.2f} 2.5 re f")
        y -= S(20)
        for tl in wrap_text(_strip_md_inline(title), 18, usable_w):
            draw_text(margin_x, y, tl, "F2", 18, (0.12, 0.10, 0.09))
            y -= S(22)
        date_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M") + "  |  Generated by NX-AI"
        draw_text(margin_x, y, date_str, "F1", 8.5, (0.46, 0.41, 0.36))
        y -= S(20)

    for b in blocks:
        btype = b["type"]
        if btype == "hr":
            ensure_space(16)
            y -= S(6)
            cmds.append("0.84 0.80 0.76 RG 0.6 w")
            cmds.append(f"{margin_x:.2f} {y:.2f} m {page_w - margin_x:.2f} {y:.2f} l S")
            y -= S(10)
        elif btype in ("h1", "h2", "h3"):
            sz = {"h1": 15.0, "h2": 12.5, "h3": 11.0}[btype]
            lh = sz * scale + 5.0 * scale
            lines = wrap_text(_strip_md_inline(b["text"]), sz, usable_w)
            ensure_space(len(lines) * lh + 12)
            y -= S(8)
            for ln in lines:
                draw_text(margin_x, y, ln, "F2", sz, (0.15, 0.12, 0.10))
                y -= S(lh)
            y -= S(2)
        elif btype == "p":
            lines = wrap_text(_strip_md_inline(b["text"]), 10.5, usable_w)
            for ln in lines:
                ensure_space(15)
                draw_text(margin_x, y, ln, "F1", 10.5)
                y -= S(14.5)
            y -= S(5)
        elif btype == "quote":
            lines = wrap_text(_strip_md_inline(b["text"]), 10.0, usable_w - 18)
            h_tot = (len(lines) * 14 + 4) * scale
            ensure_space(h_tot + 6)
            cmds.append("0.706 0.325 0.184 rg")
            cmds.append(f"{margin_x + 2:.2f} {y - h_tot + 11:.2f} 2.5 {h_tot:.2f} re f")
            for ln in lines:
                draw_text(margin_x + 12, y, ln, "F3", 10.0, (0.36, 0.32, 0.28))
                y -= S(14)
            y -= S(6)
        elif btype in ("bullet", "numbered"):
            prefix = f"{b['num']}." if btype == "numbered" else "*"
            lines = wrap_text(_strip_md_inline(b["text"]), 10.5, usable_w - 18)
            ensure_space(len(lines) * 14.5 + 3)
            draw_text(margin_x + 4, y, prefix, "F2", 10.5, (0.706, 0.325, 0.184))
            for idx, ln in enumerate(lines):
                if idx > 0:
                    ensure_space(14.5)
                draw_text(margin_x + 18, y, ln, "F1", 10.5)
                y -= S(14.5)
            y -= S(2)
        elif btype == "code":
            raw_lines = b["text"].split("\n")
            wrapped = []
            for rl in raw_lines:
                if not rl:
                    wrapped.append("")
                else:
                    wrapped.extend(wrap_text(rl, 8.8, usable_w - 16, mono=True))
            box_h = (len(wrapped) * 12.0 + 12.0) * scale
            if box_h > page_h - margin_top - margin_bottom - 20:
                for ln in wrapped:
                    ensure_space(14)
                    cmds.append("0.945 0.922 0.886 rg")
                    cmds.append(f"{margin_x:.2f} {y - 3:.2f} {usable_w:.2f} 12.5 re f")
                    draw_text(margin_x + 8, y, ln, "F4", 8.8, (0.18, 0.16, 0.14))
                    y -= S(12.0)
                y -= S(6)
            else:
                ensure_space(box_h + 6)
                cmds.append("0.945 0.922 0.886 rg")
                cmds.append(f"{margin_x:.2f} {y - box_h + 10:.2f} {usable_w:.2f} {box_h:.2f} re f")
                y -= S(4)
                for ln in wrapped:
                    draw_text(margin_x + 8, y, ln, "F4", 8.8, (0.18, 0.16, 0.14))
                    y -= S(12.0)
                y -= S(10)
        elif btype == "table":
            cols = max(1, len(b["header"]))
            col_w = usable_w / cols
            all_rows = [b["header"]] + b["rows"]
            for r_idx, row in enumerate(all_rows):
                row_h = 18.0 * scale
                ensure_space(row_h + 4)
                if r_idx == 0:
                    cmds.append("0.93 0.89 0.84 rg")
                    cmds.append(f"{margin_x:.2f} {y - 5:.2f} {usable_w:.2f} {row_h:.2f} re f")
                cmds.append("0.82 0.78 0.73 RG 0.5 w")
                cmds.append(f"{margin_x:.2f} {y - 5:.2f} {usable_w:.2f} {row_h:.2f} re S")
                for c_idx, cell in enumerate(row[:cols]):
                    cx = margin_x + c_idx * col_w
                    if c_idx > 0:
                        cmds.append(f"{cx:.2f} {y - 5:.2f} m {cx:.2f} {y - 5 + row_h:.2f} l S")
                    max_c = max(6, int((col_w - 8) / 4.8))
                    txt = _strip_md_inline(cell)
                    if len(txt) > max_c:
                        txt = txt[:max_c - 2] + ".."
                    draw_text(cx + 4, y + 1, txt, "F2" if r_idx == 0 else "F1", 9.0)
                y -= S(row_h)
            y -= S(8)

    if cmds or not pages:
        pages.append("\n".join(cmds))

    total_pages = len(pages)
    final_streams = []
    for idx, p_cmd in enumerate(pages, 1):
        footer = (
            f"\n0.50 0.45 0.40 rg\n"
            f"BT /F1 8.5 Tf {margin_x:.2f} 30 Td ({_pdf_escape(title[:60])}) Tj ET\n"
            f"BT /F1 8.5 Tf {page_w - margin_x - 56:.2f} 30 Td (Page {idx} of {total_pages}) Tj ET\n"
        )
        final_streams.append((p_cmd + footer).encode("latin-1", errors="replace"))

    objs = []
    def add_obj(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    add_obj(b"")
    add_obj(b"")
    f1 = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    f3 = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Oblique /Encoding /WinAnsiEncoding >>")
    f4 = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")

    page_ids = []
    for stream_bytes in final_streams:
        c_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        p_id = add_obj(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R /F3 {f3} 0 R /F4 {f4} 0 R >> >> "
            f"/Contents {c_id} 0 R >>".encode("ascii")
        )
        page_ids.append(p_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{idx} 0 obj\n".encode("ascii"))
        out.write(body)
        out.write(b"\nendobj\n")
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n".encode("ascii"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return out.getvalue(), len(page_ids)


def _docx_runs_xml(text: str) -> str:
    pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)")
    parts = pattern.split(text or "")
    out = []
    for part in parts:
        if not part:
            continue
        rpr = ""
        val = part
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            val = part[2:-2]
            rpr = "<w:rPr><w:b/></w:rPr>"
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            val = part[1:-1]
            rpr = '<w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/><w:shd w:val="clear" w:fill="EFE9DF"/><w:sz w:val="19"/></w:rPr>'
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            val = part[1:-1]
            rpr = "<w:rPr><w:i/></w:rPr>"
        esc = xml_utils.escape(val)
        out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{esc}</w:t></w:r>')
    return "".join(out) or "<w:r><w:t></w:t></w:r>"


def _build_docx_bytes(title: str, content: str) -> bytes:
    blocks = _parse_markdown_blocks(content)
    if title and blocks and blocks[0].get("type") in ("h1", "h2", "h3", "p"):
        if _norm_title(blocks[0].get("text", "")) == _norm_title(title):
            blocks = blocks[1:]
    body_parts = []

    if title:
        esc_title = xml_utils.escape(title)
        body_parts.append(
            f'<w:p><w:pPr><w:pStyle w:val="Title"/><w:spacing w:after="80"/></w:pPr>'
            f'<w:r><w:rPr><w:b/><w:sz w:val="40"/><w:color w:val="2A241F"/></w:rPr>'
            f'<w:t>{esc_title}</w:t></w:r></w:p>'
        )
        meta = f"Generated by NX-AI on {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}"
        body_parts.append(
            f'<w:p><w:pPr><w:spacing w:after="240"/><w:pBdr><w:bottom w:val="single" w:sz="12" w:space="6" w:color="B4532F"/></w:pBdr></w:pPr>'
            f'<w:r><w:rPr><w:sz w:val="18"/><w:color w:val="75695D"/></w:rPr>'
            f'<w:t>{xml_utils.escape(meta)}</w:t></w:r></w:p>'
        )

    for b in blocks:
        bt = b["type"]
        if bt == "hr":
            body_parts.append(
                '<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="D5CEC4"/></w:pBdr></w:pPr></w:p>'
            )
        elif bt in ("h1", "h2", "h3"):
            lvl = bt[1]
            sz = {"1": "32", "2": "26", "3": "22"}[lvl]
            body_parts.append(
                f'<w:p><w:pPr><w:pStyle w:val="Heading{lvl}"/><w:spacing w:before="220" w:after="100"/></w:pPr>'
                f'<w:r><w:rPr><w:b/><w:sz w:val="{sz}"/><w:color w:val="2A241F"/></w:rPr>'
                f'<w:t xml:space="preserve">{xml_utils.escape(_strip_md_inline(b["text"]))}</w:t></w:r></w:p>'
            )
        elif bt == "p":
            body_parts.append(
                f'<w:p><w:pPr><w:spacing w:after="140" w:line="276" w:lineRule="auto"/></w:pPr>'
                f'{_docx_runs_xml(b["text"])}</w:p>'
            )
        elif bt == "quote":
            body_parts.append(
                '<w:p><w:pPr><w:ind w:left="360"/><w:pBdr><w:left w:val="single" w:sz="18" w:space="8" w:color="B4532F"/></w:pBdr>'
                f'<w:spacing w:after="140"/></w:pPr><w:r><w:rPr><w:i/><w:color w:val="5E544A"/></w:rPr>'
                f'<w:t xml:space="preserve">{xml_utils.escape(_strip_md_inline(b["text"]))}</w:t></w:r></w:p>'
            )
        elif bt in ("bullet", "numbered"):
            marker = f"{b['num']}. " if bt == "numbered" else "\u2022  "
            body_parts.append(
                f'<w:p><w:pPr><w:ind w:left="360" w:hanging="180"/><w:spacing w:after="80"/></w:pPr>'
                f'<w:r><w:rPr><w:b/><w:color w:val="B4532F"/></w:rPr><w:t xml:space="preserve">{xml_utils.escape(marker)}</w:t></w:r>'
                f'{_docx_runs_xml(b["text"])}</w:p>'
            )
        elif bt == "code":
            code_lines = b["text"].split("\n")
            for idx, cl in enumerate(code_lines):
                after = "140" if idx == len(code_lines) - 1 else "0"
                body_parts.append(
                    f'<w:p><w:pPr><w:shd w:val="clear" w:fill="F1EBE1"/><w:ind w:left="180" w:right="180"/><w:spacing w:after="{after}"/></w:pPr>'
                    f'<w:r><w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/><w:sz w:val="18"/><w:color w:val="2A241F"/></w:rPr>'
                    f'<w:t xml:space="preserve">{xml_utils.escape(cl)}</w:t></w:r></w:p>'
                )
        elif bt == "table":
            rows_xml = []
            all_rows = [b["header"]] + b["rows"]
            for r_idx, row in enumerate(all_rows):
                cells_xml = []
                for cell in row:
                    shd = '<w:shd w:val="clear" w:fill="EFE9DF"/>' if r_idx == 0 else ""
                    rpr = "<w:rPr><w:b/></w:rPr>" if r_idx == 0 else ""
                    cells_xml.append(
                        f'<w:tc><w:tcPr>{shd}<w:tcMar><w:top w:w="80" w:type="dxa"/><w:bottom w:w="80" w:type="dxa"/>'
                        f'<w:left w:w="120" w:type="dxa"/><w:right w:w="120" w:type="dxa"/></w:tcMar></w:tcPr>'
                        f'<w:p><w:r>{rpr}<w:t xml:space="preserve">{xml_utils.escape(_strip_md_inline(cell))}</w:t></w:r></w:p></w:tc>'
                    )
                rows_xml.append("<w:tr>" + "".join(cells_xml) + "</w:tr>")
            body_parts.append(
                '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/>'
                '<w:tblBorders><w:top w:val="single" w:sz="4" w:color="CFC7BC"/>'
                '<w:bottom w:val="single" w:sz="4" w:color="CFC7BC"/>'
                '<w:left w:val="single" w:sz="4" w:color="CFC7BC"/>'
                '<w:right w:val="single" w:sz="4" w:color="CFC7BC"/>'
                '<w:insideH w:val="single" w:sz="4" w:color="DFD8CE"/>'
                '<w:insideV w:val="single" w:sz="4" w:color="DFD8CE"/></w:tblBorders></w:tblPr>'
                + "".join(rows_xml)
                + "</w:tbl>"
            )

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(body_parts)
        + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080"/></w:sectPr>'
        "</w:body></w:document>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:docDefaults><w:rPrDefault><w:rPr>'
        '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
        '<w:sz w:val="22"/><w:color w:val="2A241F"/>'
        "</w:rPr></w:rPrDefault></w:docDefaults>"
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/></w:style>'
        "</w:styles>"
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        "</Types>"
    )

    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )

    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/styles.xml", styles_xml)
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def _build_html_bytes(title: str, content: str) -> bytes:
    low = (content or "").lstrip().lower()
    if low.startswith("<!doctype html") or low.startswith("<html"):
        return content.encode("utf-8")
    try:
        import markdown as md_lib
        body_html = md_lib.markdown(
            content or "",
            extensions=["tables", "fenced_code", "nl2br", "sane_lists"],
        )
    except Exception:
        body_html = "<pre>" + html_lib.escape(content or "") + "</pre>"

    safe_title = html_lib.escape(title or "NX-AI Document")
    gen_date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{safe_title}</title>
<style>
  :root {{
    --bg: #F7F3EC; --surface: #FCFAF6; --surface2: #EFE9DF;
    --text: #2A241F; --muted: #75695D; --accent: #B4532F; --border: rgba(42,36,31,0.12);
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #111110; --surface: #191917; --surface2: #22221F;
      --text: #ECEAE4; --muted: #8A857C; --accent: #D97745; --border: rgba(236,234,228,0.10);
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 2rem 1.25rem; background: var(--bg); color: var(--text);
    font-family: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    line-height: 1.65;
  }}
  main {{
    max-width: 780px; margin: 0 auto; background: var(--surface);
    border: 1px solid var(--border); border-radius: 16px; padding: 2.25rem 2rem;
  }}
  header {{ border-bottom: 2px solid var(--accent); padding-bottom: 1rem; margin-bottom: 1.5rem; }}
  header h1 {{ margin: 0 0 0.25rem; font-size: 1.75rem; letter-spacing: -0.02em; }}
  header .meta {{ font-size: 0.85rem; color: var(--muted); }}
  h1, h2, h3 {{ letter-spacing: -0.015em; margin-top: 1.5rem; }}
  code {{ font-family: "JetBrains Mono", ui-monospace, monospace; background: var(--surface2); padding: 0.15em 0.35em; border-radius: 5px; font-size: 0.9em; }}
  pre {{ background: var(--surface2); padding: 1rem; border-radius: 10px; overflow-x: auto; border: 1px solid var(--border); }}
  pre code {{ background: none; padding: 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 1rem 0; font-size: 0.92rem; }}
  th, td {{ border: 1px solid var(--border); padding: 0.5rem 0.75rem; text-align: left; }}
  th {{ background: var(--surface2); font-weight: 600; }}
  blockquote {{ border-left: 3px solid var(--accent); margin: 1rem 0; padding: 0.25rem 1rem; color: var(--muted); }}
  a {{ color: var(--accent); }}
  @media print {{ body {{ background: #fff; padding: 0; }} main {{ border: none; padding: 0; }} }}
</style>
</head>
<body>
<main>
  <header>
    <h1>{safe_title}</h1>
    <div class="meta">Generated by NX-AI &middot; {gen_date}</div>
  </header>
  {body_html}
</main>
</body>
</html>
"""
    return page.encode("utf-8")


def _extract_table_rows(content: str):
    s = (content or "").strip()
    if s.startswith("[") or s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, list) and obj and isinstance(obj[0], dict):
                keys = list(obj[0].keys())
                rows = [keys]
                for item in obj:
                    rows.append([str(item.get(k, "")) for k in keys])
                return rows
            if isinstance(obj, list) and obj and isinstance(obj[0], list):
                return [[str(c) for c in r] for r in obj]
        except Exception:
            pass
    blocks = _parse_markdown_blocks(s)
    for b in blocks:
        if b["type"] == "table":
            return [b["header"]] + b["rows"]
    reader = csv.reader(io.StringIO(s))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if rows:
        return rows
    return [["Content"], [s]]


def _build_csv_bytes(content: str) -> bytes:
    rows = _extract_table_rows(content)
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def _build_xlsx_bytes(title: str, content: str) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = _safe_slug(title, "Sheet1")[:30]
    rows = _extract_table_rows(content)
    header_fill = PatternFill(start_color="EFE9DF", end_color="EFE9DF", fill_type="solid")
    header_font = Font(bold=True, color="2A241F")
    for r_idx, row in enumerate(rows, 1):
        for c_idx, val in enumerate(row, 1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            if r_idx == 1:
                cell.fill = header_fill
                cell.font = header_font
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 4, 12), 48)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_PROMPT_START_RE = re.compile(
    r"^\s*(please\s+|kindly\s+|can you\s+|could you\s+)?(write|create|make|generate|draft|build|prepare|produce|export|give me|compose|design)\b",
    re.I,
)


def _looks_like_request(title: str) -> bool:
    t = (title or "").strip()
    if not t or t.lower() in ("new chat", "nx-ai document", "untitled"):
        return True
    if t.endswith("\u2026") or t.endswith("..."):
        return True
    return bool(_PROMPT_START_RE.match(t))


def _norm_title(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _strip_md_inline(s or "").lower()).strip()


def _resolve_doc_title(title: str, content: str):
    """Pick the document's own title instead of a chat title / truncated request.

    Returns (title, drop_first_heading).
    """
    title = (title or "").strip()
    text = (content or "").strip()
    doc_title = None
    doc_is_heading = False
    m = re.search(r"<title[^>]*>\s*([^<]+?)\s*</title>", text, re.I)
    if m and m.group(1).strip():
        doc_title = m.group(1).strip()
    if not doc_title:
        m = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.I | re.S)
        if m:
            doc_title = re.sub(r"<[^>]+>", "", m.group(1)).strip() or None
    if not doc_title:
        for ln in text.splitlines():
            st = ln.strip()
            if not st:
                continue
            hm = re.match(r"^#{1,3}\s+(.+?)\s*#*$", st)
            if hm:
                doc_title = _strip_md_inline(hm.group(1)).strip()
                doc_is_heading = True
            elif len(st) <= 80 and not st.endswith((".", ":", ",")) and not re.match(r"^([-*+]|\d+[.)])\s", st) and "|" not in st:
                doc_title = _strip_md_inline(st.strip("*_ ")).strip()
                doc_is_heading = True
            break
    if doc_title:
        doc_title = doc_title[:120]
    if _looks_like_request(title):
        if doc_title:
            return doc_title, doc_is_heading
        qm = re.search(r"(?:titled|called|named|entitled)\s*[:\-]?\s*[\"'\u201c\u2018]([^\"'\u201d\u2019\u2026]+)", title, re.I)
        if qm and qm.group(1).strip() and not title.rstrip().endswith(("\u2026", "...")):
            return qm.group(1).strip(), False
        return (title if title and not title.endswith(("\u2026", "...")) else "NX-AI Document"), False
    if doc_title and doc_is_heading and _norm_title(doc_title) == _norm_title(title):
        return title, True
    return title, False


def _drop_leading_heading(content: str, title: str = "") -> str:
    lines = (content or "").split("\n")
    norm_t = _norm_title(title) if title else ""
    for i, ln in enumerate(lines):
        st = ln.strip()
        if st:
            is_h = bool(re.match(r"^#{1,3}\s+", st))
            is_same = bool(norm_t and _norm_title(st.strip("*_ #")) == norm_t)
            if is_h or is_same:
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                return "\n".join(lines[:i] + lines[j:])
            break
    return content


def generate_file(req: dict):
    _ensure_dirs()
    fmt = str(req.get("format") or "md").strip().lower().lstrip(".")
    if fmt == "doc":
        fmt = "docx"
    if fmt == "markdown":
        fmt = "md"
    if fmt == "text":
        fmt = "txt"
    if fmt not in SUPPORTED_FORMATS:
        return 400, {"error": f"Unsupported format '{fmt}'. Supported: {', '.join(SUPPORTED_FORMATS)}"}

    req_title = str(req.get("title") or "NX-AI Document").strip()
    content = str(req.get("content") or "")
    title, _drop_h = _resolve_doc_title(req_title, content)
    body_content = _drop_leading_heading(content, title) if _drop_h else content
    one_page = bool(req.get("one_page")) or bool(re.search(r"\b(one|single|1)[ -]?page\b", req_title + " " + str(req.get("prompt") or ""), re.I))
    raw_name = str(req.get("filename") or "").strip()

    ext = "md" if fmt == "plan" else fmt
    if fmt == "plan" and req.get("subformat") in ("docx", "pdf", "html", "md"):
        ext = str(req["subformat"])
        fmt = ext

    base = _safe_slug(os.path.splitext(raw_name)[0] if raw_name else title, "nx-doc")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    fname = f"{base}-{stamp}.{ext}"
    fpath = os.path.join(FILES_DIR, fname)

    try:
        if fmt == "docx":
            data = _build_docx_bytes(title, body_content)
        elif fmt == "pdf":
            data = _build_pdf_bytes(title, body_content, one_page=one_page)
        elif fmt == "html":
            data = _build_html_bytes(title, body_content)
        elif fmt == "csv":
            data = _build_csv_bytes(content)
        elif fmt == "json":
            try:
                parsed = json.loads(content)
                data = (json.dumps(parsed, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            except Exception:
                data = (json.dumps({"title": title, "content": content}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        elif fmt == "xlsx":
            data = _build_xlsx_bytes(title, content)
        elif fmt == "plan":
            md_text = content.strip()
            if not md_text.startswith("#"):
                md_body = body_content.strip()
                md_text = f"# {title}\n\n_Created: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}_\n\n{md_body}\n"
            data = md_text.encode("utf-8")
        elif fmt == "md":
            md_text = content
            if title and not md_text.lstrip().startswith("#"):
                md_text = f"# {title}\n\n{body_content.lstrip()}"
            data = md_text.encode("utf-8")
        else:
            data = (content or "").encode("utf-8")

        with open(fpath, "wb") as f:
            f.write(data)

        st = os.stat(fpath)
        mime = MIME_MAP.get(ext, "application/octet-stream")
        return 200, {
            "ok": True,
            "filename": fname,
            "title": title,
            "format": ext,
            "size": st.st_size,
            "path": fpath,
            "mime": mime,
            "url": f"/api/files/{urllib.parse.quote(fname)}",
            "download_url": f"/api/files/{urllib.parse.quote(fname)}?download=1",
            "created_at": int(st.st_mtime),
        }
    except Exception as e:
        return 500, {"error": f"Failed to generate {fmt}: {e}"}


def list_files():
    _ensure_dirs()
    items = []
    try:
        for fname in os.listdir(FILES_DIR):
            fpath = os.path.join(FILES_DIR, fname)
            if not os.path.isfile(fpath) or fname.startswith("."):
                continue
            st = os.stat(fpath)
            ext = os.path.splitext(fname)[1].lstrip(".").lower()
            items.append({
                "filename": fname,
                "format": ext,
                "size": st.st_size,
                "path": fpath,
                "mime": MIME_MAP.get(ext, mimetypes.guess_type(fname)[0] or "application/octet-stream"),
                "url": f"/api/files/{urllib.parse.quote(fname)}",
                "download_url": f"/api/files/{urllib.parse.quote(fname)}?download=1",
                "created_at": int(st.st_mtime),
            })
        items.sort(key=lambda x: x["created_at"], reverse=True)
    except Exception:
        pass
    return 200, {"files": items, "dir": FILES_DIR, "formats": SUPPORTED_FORMATS}


def delete_file(fname: str):
    _ensure_dirs()
    safe = os.path.basename(fname or "")
    fpath = os.path.join(FILES_DIR, safe)
    if not safe or not os.path.isfile(fpath):
        return 404, {"error": "File not found"}
    try:
        os.remove(fpath)
        return 200, {"ok": True, "filename": safe}
    except Exception as e:
        return 500, {"error": str(e)}


def get_file_path(fname: str):
    safe = os.path.basename(urllib.parse.unquote(fname or ""))
    fpath = os.path.join(FILES_DIR, safe)
    if not safe or not os.path.isfile(fpath):
        return None, None, None
    ext = os.path.splitext(safe)[1].lstrip(".").lower()
    mime = MIME_MAP.get(ext, mimetypes.guess_type(safe)[0] or "application/octet-stream")
    return fpath, safe, mime


# ---------------------------------------------------------------------------
# Web Search & Page Fetch
# ---------------------------------------------------------------------------

UA_HEADER = (
    "Mozilla/5.0 (Linux; Android 15; NX789J) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)


def _unwrap_ddg_url(href: str) -> str:
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urllib.parse.urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = urllib.parse.parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return qs["uddg"][0]
    return href


def web_search(query: str, max_results: int = 6):
    q = (query or "").strip()
    if not q:
        return 400, {"error": "query is required"}
    max_results = max(1, min(int(max_results or 6), 12))
    results = []
    source = "duckduckgo"

    try:
        from bs4 import BeautifulSoup
        url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(q)
        req = urllib.request.Request(url, headers={"User-Agent": UA_HEADER, "Accept-Language": "en-US,en;q=0.9"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        soup = BeautifulSoup(raw, "html.parser")
        for res in soup.select(".result"):
            a = res.select_one(".result__a")
            if not a:
                continue
            href = _unwrap_ddg_url(a.get("href", ""))
            if not href.startswith("http"):
                continue
            title = a.get_text(" ", strip=True)
            snip_el = res.select_one(".result__snippet")
            snippet = snip_el.get_text(" ", strip=True) if snip_el else ""
            results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= max_results:
                break
    except Exception:
        pass

    if not results:
        try:
            from bs4 import BeautifulSoup
            source = "duckduckgo-lite"
            data = urllib.parse.urlencode({"q": q}).encode("utf-8")
            req = urllib.request.Request(
                "https://lite.duckduckgo.com/lite/",
                data=data,
                headers={"User-Agent": UA_HEADER, "Content-Type": "application/x-www-form-urlencoded"},
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            soup = BeautifulSoup(raw, "html.parser")
            for a in soup.select("a.result-link"):
                href = _unwrap_ddg_url(a.get("href", ""))
                if not href.startswith("http"):
                    continue
                title = a.get_text(" ", strip=True)
                tr = a.find_parent("tr")
                snippet = ""
                if tr and tr.find_next_sibling("tr"):
                    sn = tr.find_next_sibling("tr").select_one(".result-snippet")
                    if sn:
                        snippet = sn.get_text(" ", strip=True)
                results.append({"title": title, "url": href, "snippet": snippet})
                if len(results) >= max_results:
                    break
        except Exception:
            pass

    if not results:
        try:
            source = "wikipedia"
            wiki_url = (
                "https://en.wikipedia.org/w/api.php?action=opensearch&format=json&limit="
                + str(max_results)
                + "&search="
                + urllib.parse.quote_plus(q)
            )
            req = urllib.request.Request(wiki_url, headers={"User-Agent": UA_HEADER})
            with urllib.request.urlopen(req, timeout=10) as resp:
                arr = json.loads(resp.read().decode("utf-8", errors="replace"))
            titles, descs, links = arr[1], arr[2], arr[3]
            for t, d, u in zip(titles, descs, links):
                results.append({"title": t, "url": u, "snippet": d})
        except Exception as e:
            return 502, {"error": f"Web search failed: {e}", "query": q, "results": []}

    return 200, {"ok": True, "query": q, "source": source, "results": results}


def web_fetch(url: str, max_chars: int = 12000):
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return 400, {"error": "URL must start with http:// or https://"}
    max_chars = max(500, min(int(max_chars or 12000), 40000))
    try:
        req = urllib.request.Request(
            u,
            headers={
                "User-Agent": UA_HEADER,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read(512 * 1024)
            text_raw = raw.decode("utf-8", errors="replace")
            status = getattr(resp, "status", 200)
            final_url = resp.geturl()
    except Exception as e:
        return 502, {"error": f"Failed to fetch URL: {e}", "url": u}

    title = ""
    if "html" in ctype.lower() or "<html" in text_raw[:500].lower():
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(text_raw, "html.parser")
            if soup.title and soup.title.string:
                title = soup.title.string.strip()
            for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "aside", "iframe"]):
                tag.decompose()
            main = soup.find("main") or soup.find("article") or soup.body or soup
            lines = [ln.strip() for ln in main.get_text("\n").splitlines()]
            cleaned = "\n".join(ln for ln in lines if ln)
        except Exception:
            cleaned = re.sub(r"<[^>]+>", " ", text_raw)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
    else:
        cleaned = text_raw

    truncated = len(cleaned) > max_chars
    cleaned = cleaned[:max_chars]
    return 200, {
        "ok": True,
        "url": final_url,
        "status": status,
        "title": title,
        "text": cleaned,
        "chars": len(cleaned),
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# Chat Session Persistence & CRUD
# ---------------------------------------------------------------------------

def _safe_chat_id(cid: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "", (cid or "").strip())
    return s[:64] if s else ""


def list_chats():
    _ensure_dirs()
    sessions = []
    try:
        for fn in os.listdir(CHATS_DIR):
            if not fn.endswith(".json"):
                continue
            fp = os.path.join(CHATS_DIR, fn)
            if not os.path.isfile(fp):
                continue
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    obj = json.load(f)
                msgs = obj.get("messages") or []
                sessions.append({
                    "id": obj.get("id") or fn[:-5],
                    "title": obj.get("title") or "New Chat",
                    "model": obj.get("model"),
                    "pinned": bool(obj.get("pinned", False)),
                    "updatedAt": obj.get("updatedAt") or int(os.path.getmtime(fp) * 1000),
                    "messageCount": len(msgs),
                    "preview": (msgs[-1].get("content", "")[:100] if msgs else ""),
                })
            except Exception:
                continue
        sessions.sort(key=lambda x: (1 if x["pinned"] else 0, x["updatedAt"]), reverse=True)
    except Exception:
        pass
    return 200, {"chats": sessions}


def get_chat(cid: str):
    _ensure_dirs()
    safe = _safe_chat_id(cid)
    if not safe:
        return 400, {"error": "Invalid chat id"}
    fp = os.path.join(CHATS_DIR, f"{safe}.json")
    if not os.path.isfile(fp):
        return 404, {"error": "Chat not found"}
    try:
        with open(fp, "r", encoding="utf-8") as f:
            return 200, json.load(f)
    except Exception as e:
        return 500, {"error": str(e)}


def save_chat(cid: str, payload: dict):
    _ensure_dirs()
    safe = _safe_chat_id(cid or payload.get("id") or f"chat-{uuid.uuid4().hex[:10]}")
    if not safe:
        return 400, {"error": "Invalid chat id"}
    payload = dict(payload or {})
    payload["id"] = safe
    if not payload.get("title"):
        payload["title"] = "New Chat"
    if not payload.get("updatedAt"):
        payload["updatedAt"] = int(time.time() * 1000)
    if "messages" not in payload or not isinstance(payload["messages"], list):
        payload["messages"] = []
    fp = os.path.join(CHATS_DIR, f"{safe}.json")
    # Never let a stale browser copy erase results the server saved while the browser was closed.
    try:
        if os.path.isfile(fp):
            with open(fp, "r", encoding="utf-8") as f:
                stored = json.load(f)
            by_id = {m.get("id"): m for m in (stored.get("messages") or []) if isinstance(m, dict)}
            for m in payload["messages"]:
                old_m = by_id.get(m.get("id")) if isinstance(m, dict) else None
                if not old_m or m.get("role") != "assistant":
                    continue
                for key in ("generatedImage", "generatedVideo", "generatedFiles"):
                    if old_m.get(key) and not m.get(key):
                        m[key] = old_m[key]
                        if not (m.get("content") or "").strip() and old_m.get("content"):
                            m["content"] = old_m["content"]
                if not (m.get("content") or "").strip() and (old_m.get("content") or "").strip() \
                        and not m.get("videoJob") and not m.get("imageJob"):
                    m["content"] = old_m["content"]
                    if old_m.get("reasoning") and not m.get("reasoning"):
                        m["reasoning"] = old_m["reasoning"]
    except Exception:
        pass
    tmp = fp + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, fp)
        return 200, {"ok": True, "id": safe, "updatedAt": payload["updatedAt"]}
    except Exception as e:
        return 500, {"error": str(e)}


def delete_chat(cid: str):
    _ensure_dirs()
    safe = _safe_chat_id(cid)
    if not safe:
        return 400, {"error": "Invalid chat id"}
    fp = os.path.join(CHATS_DIR, f"{safe}.json")
    if not os.path.isfile(fp):
        return 404, {"error": "Chat not found"}
    try:
        os.remove(fp)
        return 200, {"ok": True, "id": safe}
    except Exception as e:
        return 500, {"error": str(e)}


# ---------------------------------------------------------------------------
# DeepSeek Harness (dsh 0.3.0-rc.4) Agent Streaming
# ---------------------------------------------------------------------------

DSH_BIN = "/data/data/com.termux/files/usr/lib/node_modules/@deepseek-ai/dsh/lib/bin.js"
DSH_NODE = "/data/data/com.termux/files/usr/bin/node"
DSH_URL_FILE = os.path.join(AI_DIR, "dsh", "dsh-web.url")


def dsh_status():
    installed = os.path.isfile(DSH_BIN) and os.path.isfile(DSH_NODE)
    web_url = None
    if os.path.isfile(DSH_URL_FILE):
        try:
            web_url = open(DSH_URL_FILE, "r", encoding="utf-8").read().strip()
        except Exception:
            pass
    return 200, {
        "installed": installed,
        "bin": DSH_BIN,
        "web_url": web_url,
    }


def run_dsh_stream(task: str, write_sse, model: str = None, session_id: str = None, on_proc=None, cancel_check=None):
    task = (task or "").strip()
    if not task:
        write_sse({"type": "error", "error": "Task is empty"})
        return

    extra = ""
    if session_id:
        extra += f" --session-id {shlex.quote(session_id)}"

    inner_cmd = (
        "export PREFIX=/data/data/com.termux/files/usr; "
        "export HOME=/data/data/com.termux/files/home; "
        "export DSH_HOME=$HOME/.dsh; "
        "export NX_LOCAL_API_KEY=local; "
        "export PATH=$PREFIX/bin:$PATH; "
        "export LD_LIBRARY_PATH=$PREFIX/lib; "
        f"{DSH_NODE} {DSH_BIN} headless "
        f"--permission-mode danger-full-access --approval-policy never --json{extra} "
        f"{shlex.quote(task)}"
    )

    cmd = [
        "/system/bin/su",
        "-g", "10667",
        "-G", "3003",
        "-G", "9997",
        "-G", "20667",
        "-G", "50667",
        "10667",
        "-c", inner_cmd,
    ]

    write_sse({"type": "status", "message": "Starting DeepSeek Harness (dsh)...", "model": model})
    t0 = time.monotonic()
    final_text = ""

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            start_new_session=True,
        )
        if on_proc:
            try:
                on_proc(proc)
            except Exception:
                pass
    except Exception as e:
        write_sse({"type": "error", "error": f"Failed to launch dsh: {e}"})
        return

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            if cancel_check and cancel_check():
                raise RuntimeError("__NX_CANCELLED__")
            line = raw_line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                write_sse({"type": "log", "text": line})
                continue

            ev_type = str(ev.get("type") or ev.get("event") or "event")
            if ev_type in ("text", "message", "assistant", "delta", "content_delta", "message.delta"):
                chunk = ev.get("text") or ev.get("delta") or ev.get("content") or ""
                if isinstance(chunk, str) and chunk:
                    final_text += chunk
                    write_sse({"type": "text", "text": chunk})
            elif "tool" in ev_type.lower():
                write_sse({
                    "type": "tool",
                    "subtype": ev_type,
                    "name": ev.get("name") or ev.get("tool") or ev.get("toolName") or "tool",
                    "input": ev.get("input") or ev.get("args") or ev.get("arguments"),
                    "output": ev.get("output") or ev.get("result"),
                    "status": ev.get("status") or ("done" if "end" in ev_type or "result" in ev_type else "running"),
                    "raw": ev,
                })
            elif ev_type in ("final", "result", "completed", "done", "run.completed"):
                msg = ev.get("output") or ev.get("message") or ev.get("text") or ev.get("content") or ""
                if isinstance(msg, dict):
                    msg = msg.get("content") or msg.get("text") or ""
                if isinstance(msg, str) and msg and not final_text:
                    final_text = msg
                    write_sse({"type": "text", "text": msg})
                write_sse({"type": "event", "event": ev_type, "raw": ev})
            else:
                msg = ev.get("message") or ev.get("text") or ""
                if isinstance(msg, dict):
                    msg = msg.get("content") or msg.get("text") or ""
                if isinstance(msg, str) and msg and ev_type in ("assistant_message", "turn_completed"):
                    if not final_text:
                        final_text = msg
                        write_sse({"type": "text", "text": msg})
                write_sse({"type": "event", "event": ev_type, "raw": ev})

        stderr_out = proc.stderr.read() if proc.stderr else ""
        rc = proc.wait(timeout=30)
        dur = round(time.monotonic() - t0, 2)
        if rc != 0 and not final_text:
            err_msg = (stderr_out.strip() or f"dsh exited with code {rc}")[-1200:]
            write_sse({"type": "error", "error": err_msg, "exit_code": rc, "duration_s": dur})
        else:
            write_sse({"type": "done", "exit_code": rc, "duration_s": dur, "text": final_text})
    except Exception as e:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        if str(e) == "__NX_CANCELLED__" or (cancel_check and cancel_check()):
            write_sse({"type": "error", "error": "Agent run cancelled"})
            return
        write_sse({"type": "error", "error": str(e)})
