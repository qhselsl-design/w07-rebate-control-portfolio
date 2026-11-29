"""시연용 모의 증빙 txt → PDF (11/29). 같은 폴더에 같은 이름의 .pdf를 만든다.

실행: python tools/make_mock_pdf.py [폴더]   (기본: data/mock/evidence_s3)
글꼴: Windows 맑은 고딕. 위쪽에 '모의 증빙 · 시연용 합성 자료' 띠를 넣어 실제 서류로 오해하지 않게 한다.
"""
import sys
from pathlib import Path

import fitz  # PyMuPDF

FONT = Path("C:/Windows/Fonts/malgun.ttf")
FONT_B = Path("C:/Windows/Fonts/malgunbd.ttf")


def make(txt: Path) -> Path:
    lines = txt.read_text(encoding="utf-8").splitlines()
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # A4
    page.insert_font(fontname="kr", fontfile=str(FONT))
    page.insert_font(fontname="krb", fontfile=str(FONT_B))
    page.draw_rect(fitz.Rect(0, 0, 595, 36), color=None, fill=(0.99, 0.93, 0.85))
    page.insert_text((40, 24), "모의 증빙 · 시연용 합성 자료 (실제 서류 아님)", fontname="krb", fontsize=10, color=(0.6, 0.25, 0))
    kind = next((l.split(":", 1)[1].strip() for l in lines if l.startswith("서류 종류")), txt.stem)
    page.insert_text((40, 80), kind, fontname="krb", fontsize=18)
    page.draw_line((40, 92), (555, 92), color=(0.12, 0.23, 0.54), width=1.2)
    y = 120
    for l in lines:
        if l.startswith("[모의 증빙") or l.startswith("서류 종류"):
            continue
        if not l.strip():
            y += 10
            continue
        while l:  # 긴 줄은 접는다 (한글 약 45자)
            part, l = l[:45], l[45:]
            page.insert_text((48, y), part, fontname="kr", fontsize=11)
            y += 20
    page.insert_text((40, 810), f"파일: {txt.stem}.pdf · W07 지급통제 시연", fontname="kr", fontsize=8, color=(0.5, 0.5, 0.5))
    out = txt.with_suffix(".pdf")
    doc.subset_fonts()  # 쓰는 글자만 넣어 크기를 줄인다 (전체 글꼴이면 26MB)
    doc.save(out, garbage=4, deflate=True)
    return out


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/mock/evidence_s3")
    for t in sorted(folder.glob("*.txt")):
        print(make(t))
