"""내려받기 문서를 PDF로 (11/29). 보고서·요청서는 지금처럼 마크다운으로 만들고, 내려받을 때만 PDF로 바꾼다.

쓰는 마크다운: 제목(#·##·###), 목록(- ), 굵게(**), 표(| … |), 문단. 그 밖의 문법은 글자 그대로 보인다.
글꼴: Windows 맑은 고딕 (없으면 PyMuPDF 기본 글꼴 — 한글이 깨질 수 있음). 쓰는 글자만 넣어 크기를 줄인다.
"""
from __future__ import annotations

import html
import os
import re
from functools import lru_cache
from pathlib import Path

import pymupdf as fitz

# 배포 서버(리눅스)는 W07_FONT_DIR에 malgun.ttf·malgunbd.ttf 이름으로 한글 글꼴을 둔다 (Dockerfile 참고)
FONT_DIR = Path(os.environ.get("W07_FONT_DIR") or "C:/Windows/Fonts")
CSS = """
@font-face { font-family: kr; src: url(malgun.ttf); }
@font-face { font-family: kr; src: url(malgunbd.ttf); font-weight: bold; }
body { font-family: kr; font-size: 10pt; line-height: 1.55; color: #1f2937; }
h1 { font-size: 16pt; color: #1E3A8A; border-bottom: 1px solid #1E3A8A; padding-bottom: 4px; margin: 0 0 10px 0; }
h2 { font-size: 12.5pt; color: #1E3A8A; margin: 14px 0 6px 0; }
h3 { font-size: 11pt; margin: 10px 0 4px 0; }
p { margin: 4px 0; }
ul { margin: 2px 0 6px 0; padding-left: 16px; }
li { margin: 1px 0; }
table { border-collapse: collapse; margin: 6px 0; width: 100%; }
th, td { border: 1px solid #cbd5e1; padding: 3px 5px; font-size: 9pt; }
th { background-color: #eef2f7; }
.band { background-color: #fdecd9; color: #9a3412; font-size: 8.5pt; padding: 3px 6px; margin-bottom: 10px; }
"""


def _inline(t: str) -> str:
    t = html.escape(t)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)


def md_to_html(md: str) -> str:
    out, in_ul, table = [], False, []

    def flush_table():
        nonlocal table
        if table:
            rows = [r for r in table if not re.fullmatch(r"\|?\s*:?-{2,}.*", r.strip())]
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            body = "".join("<tr>" + "".join(f"<{'th' if i == 0 else 'td'}>{_inline(c)}</{'th' if i == 0 else 'td'}>"
                                            for c in row) + "</tr>" for i, row in enumerate(cells))
            out.append(f"<table>{body}</table>")
            table = []

    for line in md.splitlines():
        s = line.rstrip()
        if s.strip().startswith("|"):
            table.append(s)
            continue
        flush_table()
        if s.startswith("- ") or s.startswith("* "):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline(s[2:])}</li>")
            continue
        if in_ul:
            out.append("</ul>")
            in_ul = False
        m = re.match(r"^(#{1,3})\s+(.*)", s)
        if m:
            n = len(m.group(1))
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
        elif s.strip():
            out.append(f"<p>{_inline(s)}</p>")
    flush_table()
    if in_ul:
        out.append("</ul>")
    return "\n".join(out)


@lru_cache(maxsize=64)  # 12/01 같은 글이면 다시 만들지 않음 (채권 검토 상세가 렌더마다 PDF 2개+미리보기를 새로 만들어 5초+ 걸림)
def md_to_pdf(md: str, band: str = "W07 판매장려금 지급통제 · 교육용 모의 문서") -> bytes:
    """마크다운 → PDF 바이트 (A4)."""
    doc_html = (f'<div class="band">{html.escape(band)}</div>' if band else "") + md_to_html(md)
    archive = fitz.Archive(str(FONT_DIR)) if (FONT_DIR / "malgun.ttf").exists() else None
    story = fitz.Story(html=doc_html, user_css=CSS, archive=archive)
    buf = fitz.io.BytesIO() if hasattr(fitz, "io") else __import__("io").BytesIO()
    writer = fitz.DocumentWriter(buf)
    page = fitz.paper_rect("a4")
    where = page + (48, 48, -48, -48)
    more = True
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    doc = fitz.open("pdf", buf.getvalue())
    doc.subset_fonts()  # 쓰는 글자만 (전체 글꼴이면 수십 MB)
    return doc.tobytes(garbage=4, deflate=True)


def preview_png(pdf: bytes, dpi: int = 90, max_pages: int = 3) -> list[bytes]:
    """PDF 미리보기: 쪽마다 PNG (화면에 그대로 보임)."""
    return list(_preview_png(pdf, dpi, max_pages))


@lru_cache(maxsize=32)
def _preview_png(pdf: bytes, dpi: int, max_pages: int) -> tuple[bytes, ...]:
    doc = fitz.open("pdf", pdf)
    return tuple(doc[i].get_pixmap(dpi=dpi).tobytes("png") for i in range(min(len(doc), max_pages)))


def show_preview(st, pdf: bytes, dpi: int = 60) -> None:
    """11/30 미리보기: 두 쪽씩 나란히 (1쪽 왼쪽, 2쪽 오른쪽 …). 한 쪽짜리는 왼쪽에만."""
    imgs = preview_png(pdf, dpi=dpi)
    for i in range(0, len(imgs), 2):
        cols = st.columns(2)
        for c, img in zip(cols, imgs[i:i + 2]):
            c.image(img, width="stretch")
