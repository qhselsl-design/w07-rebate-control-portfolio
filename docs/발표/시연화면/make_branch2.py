"""시연 영상용 화면: 분기 2 · AI 확인 (정상 19건) — 세로 1080×1920, 공통 화면(6월 장려금 적재·판정)과 같은 모양.

숫자·대리점·확인할 점은 앱 DB(data/w07.db, AP-0001의 AI 확인 결과)에서 옮겨 적은 값이다.
python make_branch2.py → 분기2_AI확인.pptx (모든 도형 수정 가능)
"""
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Pt

OUT = Path(__file__).with_name("분기2_AI확인.pptx")
FONT = "맑은 고딕"
W, H = 1080, 1920
SLIDE_W = Emu(int(19 / 2.54 * 914400))
PX = SLIDE_W / W  # 1px 당 EMU


def rgb(h):
    return RGBColor.from_string(h)


NAVY, BLUE, BG, CARD, LINE = "1E3A8A", "2563EB", "F3F5F9", "FFFFFF", "E3E7EE"
INK, GRAY, LGRAY = "1F2937", "6B7280", "9CA3AF"
GREEN, RED, ORANGE = "16A34A", "DC2626", "EA8A0C"
AI_LVL = {"확인 표시": "C2700A", "건별 조건": "C2410C", "건별 보류": "B91C1C"}
KIND = {"시점 위험": ("FFF1E6", "C2410C"), "관계 위험": ("F3EEFC", "6D4BB0"), "규모 위험": ("FEF6DC", "A16207")}

prs = Presentation()
prs.slide_width, prs.slide_height = SLIDE_W, Emu(int(PX * H))
s = prs.slides.add_slide(prs.slide_layouts[6])


def E(v):
    return Emu(int(v * PX))


def rect(x, y, w, h, fill, line=None, r=None, name=None, shape=None):
    shp = s.shapes.add_shape(shape or (MSO_SHAPE.ROUNDED_RECTANGLE if r else MSO_SHAPE.RECTANGLE), E(x), E(y), E(w), E(h))
    if r:
        shp.adjustments[0] = r
    if fill:
        shp.fill.solid()
        shp.fill.fore_color.rgb = rgb(fill)
    else:
        shp.fill.background()
    if line:
        shp.line.color.rgb = rgb(line)
        shp.line.width = Pt(0.75)
    else:
        shp.line.fill.background()
    shp.shadow.inherit = False
    if name:
        shp.name = name
    return shp


def txt(x, y, w, h, runs, size=14, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, shp=None, name=None):
    """runs: 문자열, 또는 [(글자, {size,color,bold}), ...] 한 줄, 또는 그런 줄들의 목록."""
    if shp is None:
        shp = s.shapes.add_textbox(E(x), E(y), E(w), E(h))
    if name:
        shp.name = name
    tf = shp.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    if isinstance(runs, str):
        runs = [[(runs, {})]]
    elif runs and isinstance(runs[0], tuple):
        runs = [runs]
    for i, line in enumerate(runs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        for t, o in line:
            r = p.add_run()
            r.text = t
            r.font.name = FONT
            r.font.size = Pt(o.get("size", size) * 7.48 * 72 / 1080)  # px → pt (가로 19cm = 1080px)
            r.font.bold = o.get("bold", bold)
            r.font.color.rgb = rgb(o.get("color", color))
    return shp


def pill(x, y, w, h, t, fill, color, size=13, bold=True, line=None):
    b = rect(x, y, w, h, fill, line=line, r=0.3)
    txt(0, 0, 0, 0, t, size=size, color=color, bold=bold, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, shp=b)
    return b


# ---------------------------------------------------------------- 배경 · 위쪽 메뉴
rect(0, 0, W, H, BG, name="배경")
rect(0, 0, W, 88, NAVY, name="메뉴 띠")
rect(32, 26, 36, 36, "3B82F6", r=0.25)
txt(80, 24, 260, 40, "판매장려금 지급통제", size=22, color="FFFFFF", bold=True, anchor=MSO_ANCHOR.MIDDLE)
for m, mx, w in [("오늘 할 일", 330, 92), ("장려금 적재", 446, 100), ("결재·작업", 570, 96), ("이력", 690, 40)]:
    if m == "결재·작업":
        pill(mx - 12, 22, w + 24, 44, m, BLUE, "FFFFFF", size=17)
    else:
        txt(mx, 22, w, 44, m, size=17, color="C7D2FE", anchor=MSO_ANCHOR.MIDDLE)
txt(830, 22, 110, 44, "07-01 (수)", size=15, color="DBEAFE", anchor=MSO_ANCHOR.MIDDLE)
c = rect(952, 24, 40, 40, "93C5FD", shape=MSO_SHAPE.OVAL)
txt(0, 0, 0, 0, "영", size=15, color=NAVY, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, shp=c)
txt(1000, 22, 80, 44, "영업지원팀", size=14, color="FFFFFF", anchor=MSO_ANCHOR.MIDDLE)

# ---------------------------------------------------------------- 제목 · 단계
txt(38, 116, 400, 24, "결재·작업 › 정상 일괄 결재", size=14, color=GRAY)
txt(38, 142, 560, 50, "정상 19건 · AI 확인", size=34, bold=True)
steps = [("✓", "규칙 판정", BLUE), ("✓", "AI 확인", BLUE), ("3", "결재", "D1D5DB")]
sx = 640
for i, (mk, lb, col) in enumerate(steps):
    o = rect(sx, 138, 32, 32, col, shape=MSO_SHAPE.OVAL)
    txt(0, 0, 0, 0, mk, size=15, color="FFFFFF" if col == BLUE else GRAY, bold=True, align=PP_ALIGN.CENTER,
        anchor=MSO_ANCHOR.MIDDLE, shp=o)
    txt(sx + 40, 138, 90, 32, lb, size=15, color=BLUE if col == BLUE else LGRAY, anchor=MSO_ANCHOR.MIDDLE)
    if i < 2:
        rect(sx + 40 + len(lb) * 16 + 6, 153, 24, 2, "D1D5DB")
    sx += 40 + len(lb) * 16 + 38

# ---------------------------------------------------------------- 카드 1: AI 확인 결과 요약
rect(38, 212, 1004, 300, CARD, line=LINE, r=0.04, name="AI 확인 결과")
txt(66, 236, 400, 30, "AI 확인 결과", size=19, bold=True, color=NAVY)
txt(640, 238, 374, 30, "규칙 표시 없는 정상 19건을 AI가 다시 봄", size=14, color=GRAY, align=PP_ALIGN.RIGHT)
tiles = [("4B5563", "정상", "19건", "16,353,042원", "결재자 영업지원팀"),
         (GREEN, "확인할 점 없음 → 묶음 승인", "14건", "11,773,181원", "①  한 번에 승인"),
         (ORANGE, "시점 위험 · 채권", "3건", "2,755,794원", "②  건별 조건·보류"),
         ("6D4BB0", "관계 · 규모 위험", "2건", "1,824,067원", "③  확인 표시")]
for i, (col, h, n, amt, cap) in enumerate(tiles):
    x = 66 + i * 244
    rect(x, 278, 228, 204, "FBFCFE", line=LINE, r=0.06)
    rect(x, 278, 228, 6, col)
    txt(x + 18, 300, 200, 24, h, size=14, color=GRAY)
    txt(x + 18, 330, 200, 56, n, size=40, bold=True, color=col if i else INK)
    txt(x + 18, 394, 200, 24, amt, size=15, color=INK)
    txt(x + 18, 430, 200, 24, cap, size=14, color=GRAY)

# ---------------------------------------------------------------- 카드 2: AI가 찾은 확인할 점
rect(38, 536, 1004, 780, CARD, line=LINE, r=0.025, name="AI가 찾은 확인할 점")
txt(66, 560, 500, 30, "AI가 찾은 확인할 점 5건", size=19, bold=True, color=NAVY)
txt(600, 562, 414, 30, "규칙은 통과했지만 규칙 근처에 있는 위험", size=14, color=GRAY, align=PP_ALIGN.RIGHT)
rect(66, 606, 948, 44, "EEF1F6")
for x, w, t, al in [(80, 220, "대리점", PP_ALIGN.LEFT), (300, 110, "금액", PP_ALIGN.RIGHT), (430, 420, "AI 확인할 점", PP_ALIGN.LEFT),
                    (870, 130, "AI 추천", PP_ALIGN.CENTER)]:
    txt(x, 606, w, 44, t, size=15, bold=True, align=al, anchor=MSO_ANCHOR.MIDDLE)
rows = [
    ("삼정상사31(D-031)", "803,242", "시점 위험", "지급일 기준 연체 119일 (90일 기준 넘음)", "채권관리팀 회수 계획 확인", "건별 조건"),
    ("대성상사48(D-048)", "1,181,298", "시점 위험", "지급일 기준 연체 107일 (90일 기준 넘음)", "채권관리팀 회수 계획 확인", "건별 조건"),
    ("한라인상사17(D-017)", "771,254", "시점 위험", "지급일 기준 연체 113일 + 5월 반려 이력", "신호 2개 겹침 · 반려 사유 확인", "건별 보류"),
    ("금강상사41(D-041)", "902,052", "관계 위험", "D-034와 대표자 이름만 같음", "주소·계좌·사업자번호는 다름 → 동명이인 가능", "확인 표시"),
    ("동양상사22(D-022)", "922,015", "규모 위험", "미회수 채권이 장려금의 17.6배, 회수율 60%", "90일 이하 연체 · 회수 계획 확인", "확인 표시"),
]
for i, (ag, amt, kind, pt, sub, lvl) in enumerate(rows):
    y = 650 + i * 104
    if i:
        rect(66, y, 948, 1, LINE)
    txt(80, y, 220, 104, ag, size=16, anchor=MSO_ANCHOR.MIDDLE)
    txt(300, y, 110, 104, amt, size=16, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
    kf, kc = KIND[kind]
    pill(430, y + 18, 96, 28, kind, kf, kc, size=13)
    txt(536, y + 18, 320, 28, pt, size=15, color=kc, anchor=MSO_ANCHOR.MIDDLE)
    txt(430, y + 56, 430, 28, "확인 필요: " + sub, size=13, color=GRAY, anchor=MSO_ANCHOR.MIDDLE)
    lc = AI_LVL[lvl]
    pill(880, y + 34, 112, 36, "● " + lvl, "FFFFFF", lc, size=14, line=lc)
rect(66, 1172, 948, 1, LINE)
txt(80, 1188, 920, 110,
    [[("확인할 점 없음 14곳  ", {"bold": True, "color": GREEN}),
      ("한라인상사3 · 대륙상사8 · 미래상사13 · 신원상사14 · 신원상사16 · 대성상사19 · 한라인상사21 · 신원상사23 · "
       "태평상사27 · 우성상사29 · 태평상사33 · 태평상사39 · 태평상사43 · 한라인상사49", {"color": GRAY})]],
    size=14)
txt(80, 1262, 920, 30, [[("AI  ", {"bold": True, "color": "0F7C80"}),
                         ("●", {"color": AI_LVL["확인 표시"]}), (" 확인 표시   ", {}),
                         ("●", {"color": AI_LVL["건별 조건"]}), (" 건별 조건   ", {}),
                         ("●", {"color": AI_LVL["건별 보류"]}), (" 건별 보류      ", {}),
                         ("AI 처리는 건별 보류까지 · 전체 지급 중단 불가 (M7)", {"color": GRAY})]], size=13)

# ---------------------------------------------------------------- 카드 3: 건별 화면으로 갈라짐
rect(38, 1340, 1004, 404, CARD, line=LINE, r=0.04, name="갈라지는 길")
txt(66, 1364, 500, 30, "다음 화면 · 경우별로 갈라짐", size=19, bold=True, color=NAVY)
br = [("①", "확인할 점 없음 14곳", "묶음 승인 1번", "영업지원팀 일괄 승인 → 지급예정", GREEN, "EAF6EE"),
      ("②", "시점 위험 · 삼정상사31", "건별 조건: 회수 계획 확인", "승인 → 채권관리팀 이행 → 지급예정", "C2410C", "FFF1E6"),
      ("③", "관계 위험 · 금강상사41", "확인 체크 후 승인", "더 무겁게 보면: 건별 보류 → 대표자 확인 소명", "6D4BB0", "F3EEFC")]
for i, (no, h, act, nxt, col, fill) in enumerate(br):
    x = 66 + i * 320
    rect(x, 1412, 300, 300, fill, line=col, r=0.06)
    o = rect(x + 20, 1432, 40, 40, col, shape=MSO_SHAPE.OVAL)
    txt(0, 0, 0, 0, no, size=18, color="FFFFFF", bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, shp=o)
    txt(x + 72, 1432, 220, 40, h, size=15, color=col, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    txt(x + 20, 1496, 264, 70, act, size=21, bold=True, color=INK)
    rect(x + 20, 1592, 260, 1, LINE)
    txt(x + 20, 1608, 264, 90, nxt, size=14, color=GRAY)

# ---------------------------------------------------------------- 아래 띠: 기록 · 다음 버튼
rect(38, 1768, 1004, 88, CARD, line=LINE, r=0.12)
txt(66, 1768, 740, 88, [[("AI ", {"bold": True, "color": "0F7C80"}), ("07-01 09:05 정상 19건 확인 · 확인할 점 5건 · ", {"color": GRAY}),
                         ("✓ 숫자 코드 재확인", {"color": GREEN, "bold": True})],
                        [("추천은 결정 칸에 미리 채울 뿐, 확정은 영업지원팀 (M4)", {"color": GRAY})]],
    size=14, anchor=MSO_ANCHOR.MIDDLE)
pill(830, 1788, 186, 48, "결재 화면 →", BLUE, "FFFFFF", size=17)

prs.save(OUT)
print(OUT)
