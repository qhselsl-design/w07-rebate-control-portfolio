"""시연 영상 만들기: 01.png~13.png(세로 1080×1920)를 실제로 조작하듯 이어 붙인다.

장면마다 커서가 설명할 곳으로 움직이고, 그곳을 밝게 강조하고, 아래 자막으로 설명한 뒤, 버튼을 눌러 다음 화면으로 넘어간다.
좌표는 모두 화면 그림(1080×1920) 기준. python make_video.py → 영상/W07_시연영상.mp4
"""
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
OUT = HERE / "영상" / "W07_시연영상.mp4"
FPS = 30
CW, CH = 1080, 1920                       # 영상 크기 (세로)
SC = 0.88                                  # 화면 축소 비율 → 아래에 자막 자리
SW, SH = round(1080 * SC), round(1920 * SC)
OX, OY = (CW - SW) // 2, 28
BG = (22, 30, 52)
ACC = (245, 158, 11)                       # 강조 테두리 (주황)
F = "C:/Windows/Fonts/malgun.ttf"
FB = "C:/Windows/Fonts/malgunbd.ttf"
f_cap = ImageFont.truetype(F, 36)
f_tag = ImageFont.truetype(FB, 26)
f_big = ImageFont.truetype(FB, 64)
f_mid = ImageFont.truetype(F, 34)

TAG = {"S1": ("S1 정상", (37, 99, 235)), "S2": ("S2 변경 · 마스터 정정", (109, 75, 176)),
       "S3": ("S3 정보 부족 · 건별 보류", (194, 65, 12)), "끝": ("마무리 · 지급", (22, 163, 74))}

# (그림, 장면 태그, [(강조 사각형 or None, 자막, 초, 클릭?)])  마지막 클릭이 다음 화면으로 가는 버튼
SCENES = [
    ("01.png", "S1", [(None, "6월분 장려금 40건 · 원본 파일 3개를 불러옵니다", 2.6, False),
                      ((847, 270, 1017, 362), "규칙 판정 실행 — 판정은 코드가 합니다", 2.2, True),
                      ((38, 463, 1042, 751), "정상 19건 · 예외 21건(관련자 3 · 90일 초과 18) · AI 확인할 점 5건", 3.6, False),
                      ((38, 776, 1042, 1706), "관련자는 그룹 합산으로, 규칙이 못 잡은 위험은 AI가 표시", 3.0, False),
                      ((878, 1750, 1019, 1796), "결재 생성", 1.6, True)]),
    ("02.png", "S1", [((38, 112, 1042, 205), "40건이 부서별 결재·작업 4건으로 나뉘었습니다", 2.6, False),
                      ((38, 246, 1042, 1097), "정상 → 묶음 승인 · 예외 → 예외 승인 · 관련자 → 영업임원 상신 · 연체 → 채권 협의", 3.8, False),
                      ((409, 346, 1015, 463), "영업지원팀의 첫 업무: 정상 19건 묶음 승인", 2.0, True)]),
    ("03.png", "S1", [((38, 212, 1042, 512), "규칙을 통과한 정상 19건도 AI가 다시 봅니다", 3.0, False),
                      ((66, 650, 1014, 1400), "규칙 근처 위험 5건 — 지급일 기준 연체 · 대표자 이름 같음 · 미회수 규모", 3.8, False),
                      ((846, 554, 1014, 596), "AI 추천을 가지고 결재 화면으로", 1.8, True)]),
    ("04.png", "S1", [((38, 212, 1042, 462), "시스템 규칙은 '승인', AI는 '건별 처리'를 추천", 2.8, False),
                      ((66, 592, 1014, 1342), "AI 추천이 결정 칸에 미리 채워짐 — 연체 3건 조건부 승인, 2건 확인 체크", 3.8, False),
                      ((66, 1358, 1014, 1434), "확인할 점 없는 14곳은 한 번에 승인", 2.2, False),
                      ((820, 1612, 1014, 1664), "확정은 사람 — 영업지원팀이 결정 제출 (M4)", 2.2, True)]),
    ("05.png", "S1", [((38, 212, 1042, 296), "결정 · 시각 · 결정자가 이력에 남습니다", 2.4, False),
                      ((38, 320, 1042, 620), "16건 지급예정 · 조건부 3건은 조건 이행 뒤 지급", 2.8, False),
                      ((38, 644, 1042, 1074), "조건 확인 업무는 채권관리팀으로 자동 배정", 2.8, False),
                      ((239, 22, 313, 66), "다음 결재: 관련자 그룹 G-01", 1.8, True)]),
    ("06.png", "S1", [((38, 108, 1042, 357), "3곳 합산 389만원 — 한 곳씩은 한도 안, 합치면 한도의 194%", 3.4, False),
                      ((38, 381, 1042, 731), "이름은 달라도 대표자·주소·계좌로 이어진 한 그룹 (M3)", 3.4, False),
                      ((38, 755, 1042, 1115), "1~5월에도 매달 한도 초과 — 지난 지급은 사후검토로", 2.8, False),
                      ((38, 1369, 1042, 1654), "AI가 상신 의견 초안 작성 → 영업지원팀이 확인", 2.8, False),
                      ((788, 1579, 1015, 1630), "영업임원에게 상신", 1.8, True)]),
    ("07.png", "S1", [(None, "영업임원 화면 — 합산이 한도를 넘어 결재 권한이 올라갔습니다 (M2)", 2.8, False),
                      ((38, 212, 1042, 462), "AI 최종 추천: 조건부 승인 (합본 소명 회신 제출)", 2.8, False),
                      ((66, 1098, 1014, 1256), "영업임원은 성일상사24만 건별 보류 — AI와 다르게 고르면 사유 필수", 3.8, False),
                      ((820, 1446, 1014, 1498), "보류 1건만 멈추고 나머지는 진행 (M7)", 2.2, True)]),
    ("08.png", "S1", [((38, 320, 1042, 620), "조건부 승인 2건 · 건별 보류 1건", 2.6, False),
                      ((38, 644, 1042, 1074), "합본 소명 요청이 3곳에 한 번에 — 기한 7/9, 지나면 상위자에게", 3.6, False)]),
    ("09.png", "S2", [(None, "다음 날, 마스터관리담당이 대륙상사37 정산계좌를 정정합니다", 3.0, False),
                      ((38, 212, 1042, 442), "결재가 진행 중인 관련자 그룹 구성원", 2.6, False),
                      ((600, 578, 930, 626), "정산계좌 국민 ···556310 → 국민 555-00-000037", 2.8, False),
                      ((784, 1196, 1014, 1246), "저장하면 자동으로 다시 판정", 1.8, True)]),
    ("10.png", "S2", [((38, 212, 1042, 296), "정정 직후 G-01 자동 재판정", 2.4, False),
                      ((38, 320, 1042, 680), "계좌가 달라져 일치 정보가 2개 → 1개", 3.0, False),
                      ((38, 704, 1042, 1034), "그래도 그룹 유지 + 보류 (R9) — 정보를 바꿔 권한을 피하는 길을 막음", 4.0, False),
                      ((38, 1058, 1042, 1528), "AI 부서 신호 종합 — 마스터·채권·영업·회계 신호가 한 그룹에 겹침", 4.0, False),
                      ((740, 1350, 992, 1400), "정정 사유를 소명 질문으로 추가", 2.0, True)]),
    ("11.png", "S3", [((38, 212, 1042, 462), "대리점 회신 도착 — AI가 증빙을 질문별로 대조", 3.0, False),
                      ((66, 938, 1014, 1056), "Q4 통장 번호가 정정 값과 다름 → 불일치", 3.0, False),
                      ((38, 1210, 1042, 1610), "AI 추천: Q1~Q3 인정, Q4만 추가자료 요청 — 확정은 사람", 3.4, False),
                      ((820, 1500, 1014, 1552), "결정 제출", 1.6, True)]),
    ("12.png", "S3", [((38, 212, 1042, 296), "추가자료 기한이 지나 영업임원에게 자동으로 올라옴", 3.0, False),
                      ((38, 320, 1042, 650), "회신 없음 — 그동안 지급은 계속 보류", 2.8, False),
                      ((66, 732, 532, 844), "AI는 '연장 + 독촉'을 추천, 고르는 건 영업임원", 3.2, False),
                      ((820, 1160, 1014, 1212), "결정 제출", 1.6, True)]),
    ("13.png", "끝", [((38, 212, 1042, 296), "8월 4일 회차 — 회계팀이 은행 결과를 입력", 2.8, False),
                      ((38, 594, 1042, 864), "결재 승인 → 조건 이행 → 지급예정 → 이체 → 지급완료", 3.2, False),
                      ((38, 888, 1042, 1528), "정상 19건 모두 지급완료", 2.6, False),
                      ((38, 1552, 1042, 1772), "소명이 끝나지 않은 G-01 3곳은 이번 회차 제외 → 다음 회차로", 3.8, False)]),
]


def to_canvas(x, y):
    return OX + x * SC, OY + y * SC


def wrap(text, font, width):
    lines, cur = [], ""
    for word in text.split(" "):
        test = (cur + " " + word).strip()
        if font.getlength(test) <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    return lines + [cur]


def base_frame(screen, tag, cap, rect, strength=1.0):
    """화면 + (강조) + 자막 한 장. strength 0~1 = 강조 진하기."""
    im = Image.new("RGB", (CW, CH), BG)
    im.paste(screen, (OX, OY))
    if rect and strength > 0:
        x0, y0 = to_canvas(rect[0] - 8, rect[1] - 8)
        x1, y1 = to_canvas(rect[2] + 8, rect[3] + 8)
        dim = Image.new("RGBA", (SW, SH), (10, 15, 30, int(120 * strength)))
        hole = Image.new("L", (SW, SH), 255)
        ImageDraw.Draw(hole).rounded_rectangle((x0 - OX, y0 - OY, x1 - OX, y1 - OY), 14, fill=0)
        dim.putalpha(Image.composite(dim.getchannel("A"), Image.new("L", (SW, SH), 0), hole))
        im.paste(dim, (OX, OY), dim)
        ImageDraw.Draw(im).rounded_rectangle((x0, y0, x1, y1), 14, outline=ACC + (0,) if False else ACC,
                                             width=max(1, int(5 * strength)))
    d = ImageDraw.Draw(im)
    # 자막 칸
    top = OY + SH + 22
    label, col = TAG[tag]
    tw = f_tag.getlength(label) + 36
    d.rounded_rectangle((OX, top, OX + tw, top + 44), 22, fill=col)
    d.text((OX + 18, top + 7), label, font=f_tag, fill="white")
    y = top + 58
    for line in wrap(cap, f_cap, SW)[:2]:
        d.text((OX, y), line, font=f_cap, fill="white")
        y += 48
    return im


def cursor(im, x, y, click=0.0):
    d = ImageDraw.Draw(im)
    if click > 0:
        r = 14 + 46 * click
        d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 255, 255), width=max(1, int(6 * (1 - click))))
    pts = [(x, y), (x, y + 40), (x + 11, y + 30), (x + 20, y + 48), (x + 28, y + 44), (x + 19, y + 27), (x + 33, y + 27)]
    d.polygon(pts, fill="white", outline="black")
    d.line(pts + [pts[0]], fill="black", width=2)


def ease(t):
    return t * t * (3 - 2 * t)


def title_card(lines, sub):
    im = Image.new("RGB", (CW, CH), BG)
    d = ImageDraw.Draw(im)
    y = 760
    for ln in lines:
        d.text((CW / 2, y), ln, font=f_big, fill="white", anchor="mm")
        y += 90
    d.text((CW / 2, y + 30), sub, font=f_mid, fill=(175, 195, 224), anchor="mm")
    return im


def main():
    OUT.parent.mkdir(exist_ok=True)
    w = imageio_ffmpeg.write_frames(str(OUT), (CW, CH), fps=FPS, codec="libx264", pix_fmt_out="yuv420p",
                                    macro_block_size=8, quality=8)
    w.send(None)
    put = lambda im, n=1: [w.send(im.tobytes()) for _ in range(n)]

    def fade(a, b, sec=0.5):
        n = int(FPS * sec)
        for i in range(n):
            put(Image.blend(a, b, ease((i + 1) / n)))

    start = title_card(["판매장려금", "지급통제 시연"], "S1 정상 · S2 변경 · S3 정보 부족·건별 보류")
    put(start, int(FPS * 2.2))
    prev = start
    cx, cy = CW / 2, CH * 0.6
    for si, (img, tag, beats) in enumerate(SCENES):
        screen = Image.open(HERE / img).convert("RGB").resize((SW, SH), Image.LANCZOS)
        plain = base_frame(screen, tag, beats[0][1], None)
        fade(prev, plain, 0.55)
        last = plain
        for rect, cap, sec, click in beats:
            target = base_frame(screen, tag, cap, rect)
            if rect:
                tx, ty = to_canvas((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2) if click else \
                    to_canvas(rect[0] + 40, rect[1] + 30)
            else:
                tx, ty = cx, cy
            # 커서 이동 + 강조 서서히
            n = int(FPS * 0.6)
            for i in range(n):
                k = ease((i + 1) / n)
                fr = base_frame(screen, tag, cap, rect, k) if rect else target.copy()
                cursor(fr, cx + (tx - cx) * k, cy + (ty - cy) * k)
                put(fr)
            cx, cy = tx, ty
            if click:
                for i in range(int(FPS * 0.35)):
                    fr = target.copy()
                    cursor(fr, cx, cy, (i + 1) / (FPS * 0.35))
                    put(fr)
            hold = target.copy()
            cursor(hold, cx, cy)
            put(hold, int(FPS * sec))
            last = hold
        prev = last
    end = title_card(["코드가 판정하고", "AI가 찾고 추천하고", "결정은 권한 있는 사람이"], "W07 판매장려금 지급통제")
    fade(prev, end, 0.7)
    put(end, int(FPS * 2.6))
    w.close()
    print(OUT)


if __name__ == "__main__":
    main()
