"""시연용 합성 증빙 파일 만들기 (11/21).

S2 변경 사례(D-037 정산계좌 정정: 국민 412-27-556310 → 국민 555-00-000037, 발생 2026-06-15)의 소명 회신에
첨부할 모의 서류를 만든다. 모든 파일에 '[합성] 교육용 모의 서류'를 크게 표시한다 (원본 필수 규칙 M10: 합성 자료를 실제처럼 제시하지 않음).

  python tools/make_mock_evidence.py        → data/mock/evidence/ 에 3개

| 파일 | 내용 | 시연에서 보여 줄 것 |
|---|---|---|
| 증빙A.pdf (일치) | 예금주·계좌·개설일이 정정 값과 같음 | AI가 일치 항목을 짚고 인정 쪽 추천 |
| 증빙B.pdf (불일치) | 계좌번호 끝자리·개설일이 정정 값과 다름 | 파일 이름만 보면 통과할 서류를 AI가 내용 대조로 잡아냄 |
| 증빙C.png (매장 사진) | 매장 사진(그림) | 서류가 소명 사유(은행 변경)를 뒷받침하지 못함 |

파일 이름에는 결과를 짐작할 힌트를 넣지 않는다(AI에 파일 이름도 함께 가므로). 무엇이 어떤 파일인지는 위 표로만 안다.
필요: Pillow(streamlit 설치 시 함께 설치됨), Windows 맑은 고딕 글꼴.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "data" / "mock" / "evidence"
FONT = Path("C:/Windows/Fonts/malgun.ttf")
FONT_B = Path("C:/Windows/Fonts/malgunbd.ttf")
W, H = 1240, 1754  # A4 150dpi


def font(size: int, bold: bool = False):
    p = FONT_B if bold and FONT_B.exists() else FONT
    if not p.exists():
        sys.exit(f"한글 글꼴이 없습니다: {p}")
    return ImageFont.truetype(str(p), size)


def banner(d: ImageDraw.ImageDraw, w: int) -> None:
    d.rectangle([0, 0, w, 90], fill=(200, 30, 30))
    d.text((40, 18), "[합성] 교육용 모의 서류 · 실제 서류 아님 (W07 시연)", font=font(40, True), fill="white")


def bank_letter(path: Path, account: str, opened: str) -> None:
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    banner(d, W)
    d.text((W // 2, 200), "계좌 개설(변경) 확인서", font=font(60, True), fill="black", anchor="mm")
    d.text((W // 2, 270), "국민은행 성남지점 (모의)", font=font(30), fill=(90, 90, 90), anchor="mm")
    rows = [("예금주", "대륙상사37"), ("대표자", "박상현"), ("사업자등록번호", "735-56-72118"),
            ("사업장 주소", "성남시 번영로 77"), ("계좌번호", account), ("계좌 개설일", opened),
            ("용도", "판매장려금 정산 계좌로 변경")]
    y = 380
    for k, v in rows:
        d.rectangle([120, y, 1120, y + 90], outline=(160, 160, 160), width=2)
        d.line([440, y, 440, y + 90], fill=(160, 160, 160), width=2)
        d.text((140, y + 25), k, font=font(32, True), fill="black")
        d.text((470, y + 25), v, font=font(32), fill="black")
        y += 90
    d.text((120, y + 80), "위 계좌가 본 은행에 개설되어 있음을 확인합니다.", font=font(32), fill="black")
    d.text((120, y + 160), "발급일: " + opened, font=font(30), fill="black")
    d.ellipse([880, y + 220, 1060, y + 400], outline=(200, 30, 30), width=6)
    d.text((970, y + 310), "모의\n직인", font=font(34, True), fill=(200, 30, 30), anchor="mm", align="center")
    d.text((W // 2, H - 60), "[합성] 이 서류는 시연용으로 만든 가상 자료입니다", font=font(28), fill=(200, 30, 30), anchor="mm")
    img.save(path, "PDF", resolution=150)


def shop_photo(path: Path) -> None:
    w, h = 1200, 800
    img = Image.new("RGB", (w, h), (210, 225, 240))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 560, w, h], fill=(150, 150, 150))
    d.rectangle([250, 220, 950, 560], fill=(240, 235, 220), outline=(80, 80, 80), width=4)
    d.rectangle([250, 180, 950, 260], fill=(40, 90, 160))
    d.text((600, 220), "대륙상사37", font=font(44, True), fill="white", anchor="mm")
    d.rectangle([540, 380, 660, 560], fill=(120, 80, 50))
    d.rectangle([300, 320, 480, 450], fill=(170, 210, 230), outline=(80, 80, 80), width=3)
    d.rectangle([720, 320, 900, 450], fill=(170, 210, 230), outline=(80, 80, 80), width=3)
    banner(d, w)
    d.text((600, 740), "매장 전경 사진 (합성 그림)", font=font(30), fill="white", anchor="mm")
    img.save(path, "PNG")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.iterdir():  # 예전 이름(힌트가 있던 파일)은 지운다
        old.unlink()
    bank_letter(OUT / "증빙A.pdf", "국민 555-00-000037", "2026-06-15")
    bank_letter(OUT / "증빙B.pdf", "국민 555-00-000073", "2026-07-03")
    shop_photo(OUT / "증빙C.png")
    for p in sorted(OUT.iterdir()):
        print(p.relative_to(OUT.parents[2]), f"{p.stat().st_size:,}바이트")


if __name__ == "__main__":
    main()
