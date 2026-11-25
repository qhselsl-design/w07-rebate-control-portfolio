"""1차 발표 PPT 초안 만들기 (11/25). 모든 그림은 PowerPoint 도형이라 직접 고칠 수 있다.
실행: python docs/발표/make_deck.py  →  docs/발표/AuroraHoldings_W07_1차발표_20261125_v1.0.pptx
숫자는 앱 데이터(data/w07.db, 7/1 초기 상태) 기준."""
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

OUT = Path(__file__).with_name("AuroraHoldings_W07_1차발표_20261125_v1.0.pptx")
FONT = "맑은 고딕"
NAVY, INK, GRAY, LINE = "1F2A44", "2B2B2B", "6B6F76", "D5D8DE"
BG2 = "F3F5F8"          # 연한 카드 배경
CODE, AI, HUMAN = "1F2A44", "0F7C80", "B35C1E"   # 코드=남색, AI=청록, 사람=주황
OK, WARN = "2E7D32", "C0392B"

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]


def rgb(h):
    return RGBColor.from_string(h)


def text(slide, x, y, w, h, runs, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, name=None):
    """runs: 문자열 또는 [(글, {size,color,bold})...] 줄 목록. 줄마다 문단 하나."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    lines = runs if isinstance(runs, list) else [runs]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        parts = line if isinstance(line, list) else [(line, {})]
        for t, o in parts:
            r = p.add_run()
            r.text = t
            r.font.name = FONT
            r.font.size = Pt(o.get("size", size))
            r.font.bold = o.get("bold", bold)
            r.font.color.rgb = rgb(o.get("color", color))
        if i < len(lines) - 1:
            p.space_after = Pt(4)
    return tb


def box(slide, x, y, w, h, fill, lines, size=14, color="FFFFFF", line=None, bold=False, align=PP_ALIGN.CENTER,
        shape=MSO_SHAPE.ROUNDED_RECTANGLE, name=None, radius=0.12):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        s.name = name
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    s.fill.solid()
    s.fill.fore_color.rgb = rgb(fill)
    if line:
        s.line.color.rgb = rgb(line)
        s.line.width = Pt(1.25)
    else:
        s.line.fill.background()
    s.shadow.inherit = False
    tf = s.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.12)
    tf.margin_top = tf.margin_bottom = Inches(0.06)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    ls = lines if isinstance(lines, list) else [lines]
    for i, line_ in enumerate(ls):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        parts = line_ if isinstance(line_, list) else [(line_, {})]
        for t, o in parts:
            r = p.add_run()
            r.text = t
            r.font.name = FONT
            r.font.size = Pt(o.get("size", size))
            r.font.bold = o.get("bold", bold)
            r.font.color.rgb = rgb(o.get("color", color))
    return s


def arrow(slide, x1, y1, x2, y2, color=GRAY, width=2.0, dash=False):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = rgb(color)
    c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()
    if dash:
        d = etree.SubElement(ln, qn("a:prstDash"))
        d.set("val", "dash")
    tail = etree.SubElement(ln, qn("a:tailEnd"))
    tail.set("type", "triangle")
    return c


def title(slide, t, sub=None):
    text(slide, 0.6, 0.45, 12.1, 0.7, t, size=30, color=NAVY, bold=True, name="제목")
    if sub:
        text(slide, 0.6, 1.15, 12.1, 0.4, sub, size=15, color=GRAY, name="부제")


def page_no(slide, n):
    text(slide, 12.2, 7.0, 0.6, 0.3, str(n), size=10, color=GRAY, align=PP_ALIGN.RIGHT)


def foot(slide, t):
    text(slide, 0.6, 7.0, 11.4, 0.3, t, size=10, color=GRAY, name="각주")


# ---------------------------------------------------------------- 표지
s = prs.slides.add_slide(BLANK)
bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
bg.name = "배경"
bg.fill.solid()
bg.fill.fore_color.rgb = rgb(NAVY)
bg.line.fill.background()
bg.shadow.inherit = False
text(s, 0.9, 1.3, 11.5, 0.4, "AX 과제 W07 · 1차 발표", size=16, color="AFC3E0")
text(s, 0.9, 1.9, 11.5, 1.8, ["관련 대리점·판매장려금", "지급통제 시스템"], size=44, color="FFFFFF", bold=True, name="프로그램 이름")
text(s, 0.9, 4.0, 11.0, 1.0,
     "판매장려금을 지급하기 전에 코드가 관련자·채권 위험을 판정하고, AI가 확인할 점을 찾아 추천하면, 권한 있는 사람이 결정하는 지급통제 업무 앱",
     size=18, color="DCE6F2", name="한 줄 설명")
text(s, 0.9, 5.4, 6.0, 0.4, "정상은 빠르게, 예외는 정확하게", size=18, color="7FD1C7", bold=True)
text(s, 0.9, 6.5, 11.5, 0.4, "[팀명]  ·  2026-11-26", size=14, color="AFC3E0", name="팀명")
s.notes_slide.notes_text_frame.text = "5초. 프로그램 이름과 한 줄 설명. [팀명]은 직접 입력."

# ---------------------------------------------------------------- 1. 주요 문제 정의
s = prs.slides.add_slide(BLANK)
title(s, "주요 문제 정의", "원본 규칙 · 1~5월 지급 데이터 · 원본 업무 흐름을 맞대어 문제 세 가지를 정의")
# 왼쪽: 어떻게 찾았나 (세 가지 출처)
text(s, 0.6, 1.8, 2.6, 0.35, "어떻게 찾았나", size=14, color=GRAY, bold=True)
srcs = [("원본 규칙", "결재 권한표 · 관련자 정의 (M1~M10)"),
        ("1~5월 데이터", "장려금 200건 · 매출채권 · 입금 내역"),
        ("원본 업무 흐름", "W07 7단계 흐름도와 실제 처리 비교")]
for i, (h, d) in enumerate(srcs):
    y = 2.25 + i * 1.6
    box(s, 0.6, y, 2.6, 1.15, BG2, [[(h, {"bold": True, "size": 14, "color": NAVY})], [(d, {"size": 11, "color": GRAY})]],
        color=INK, name=f"출처 {h}")
    arrow(s, 3.25, y + 0.57, 3.65, y + 0.57, color=LINE, width=1.75)
# 오른쪽: 문제 세 가지
probs = [
    (WARN, "① 관련자 합산 누락 → 권한 없는 승인",
     "1~5월 200건 승인자 모두 영업지원팀. 같은 그룹 3곳은 5개월 내내 한도를 넘었는데 영업임원 결재 0건",
     "2,224만원", "15건 권한 미달 지급"),
    (HUMAN, "② 부서 간 정보 단절 → 복합 위험의 미탐지·방치",
     "채권(연체)·마스터(계좌 정정)·영업(상신) 정보가 부서마다 따로 관리됨. 하나씩은 규칙을 통과해도 한 대리점에 위험 신호가 겹치면 "
     "아무도 알아채지 못하고 지속됨. 예: 미회수 채권과 상계 검토 없이 장려금 지급",
     "21곳", "90일 초과 연체 대리점 전원 지급 승인"),
    (NAVY, "③ 업무 흐름의 빈칸과 인계 누락",
     "원본 흐름은 승인 예/아니오뿐. 소명·보류 뒤 후속 확인이 없고, 부서 사이에 넘긴 일이 받는 쪽에서 시작되지 않아도 드러나지 않음",
     "예/아니오", "보류·조건부·소명 단계 없음"),
]
for i, (c, h, d, num, cap) in enumerate(probs):
    y = 1.8 + i * 1.6
    box(s, 3.75, y, 9.0, 1.4, "FFFFFF", "", line=LINE, radius=0.06, name=f"문제 {i + 1}")
    text(s, 4.0, y + 0.18, 5.9, 0.4, h, size=17, color=c, bold=True)
    text(s, 4.0, y + 0.62, 8.5, 0.7, d, size=13, color=INK)
foot(s, "자료: Corevia 교육용 원본 데이터(04_원본데이터) · 숫자는 W07 앱 계산값 · 연체 90일 기준은 우리 가정(G5)")
page_no(s, 2)
s.notes_slide.notes_text_frame.text = (
    "40초. 원본 규칙·1~5월 데이터·업무 흐름을 맞대어 문제를 정의했다. "
    "① 가장 큰 문제: 같은 그룹이 5개월 내내 한도를 넘었는데 영업지원팀 전결 → 2,224만원. "
    "② 부서 간 정보 단절: 채권·마스터·영업 정보가 따로 놀아 위험 신호가 겹쳐도 방치됨(대표 사례: 상계 검토 없이 지급, 대손 위험). "
    "③ 흐름에 소명·보류 후속이 없고 부서 간 인계 누락이 드러나지 않음.")

# ---------------------------------------------------------------- 2. 해결 구조 (문제 ①②③이 풀리는 지점)
PERSON = "6A4C93"   # 사람 상자 (문제 ② 주황과 겹치지 않게)
P1C, P2C, P3C = WARN, HUMAN, NAVY   # 1장 문제 카드 색과 같게


def badge(slide, x, y, n, c):
    o = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(0.34), Inches(0.34))
    o.name = f"문제 배지 {n}"
    o.fill.solid()
    o.fill.fore_color.rgb = rgb(c)
    o.line.color.rgb = rgb("FFFFFF")
    o.line.width = Pt(1.5)
    o.shadow.inherit = False
    tf = o.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p_ = tf.paragraphs[0]
    p_.alignment = PP_ALIGN.CENTER
    r = p_.add_run()
    r.text = "①②③"[n - 1]
    r.font.name = FONT
    r.font.size = Pt(13)
    r.font.bold = True
    r.font.color.rgb = rgb("FFFFFF")


s = prs.slides.add_slide(BLANK)
title(s, "해결 구조")
for i, (c, t_) in enumerate([(CODE, "코드"), (AI, "AI"), (PERSON, "사람")]):
    box(s, 8.95 + i * 0.8, 0.6, 0.72, 0.3, c, t_, size=11, bold=True)
text(s, 11.4, 0.63, 1.4, 0.3, "①②③ = 1장 문제", size=10, color=GRAY)
# 입력
box(s, 0.6, 3.0, 1.45, 1.2, BG2, [[("6월 장려금", {"color": GRAY, "size": 11})], [("40건", {"bold": True, "size": 20, "color": INK})]], color=INK)
arrow(s, 2.1, 3.6, 2.4, 3.6)
# 코드: 지급 전 판정 (두 칸)
box(s, 2.45, 1.8, 3.55, 3.65, CODE, "", radius=0.05, name="코드 판정")
text(s, 2.65, 1.92, 3.2, 0.35, "코드 · 지급 전 규칙 판정", size=14, color="FFFFFF", bold=True)
box(s, 2.65, 2.4, 3.15, 1.4, "34425F", [[("관련자 그룹 자동 판정", {"bold": True, "size": 13})],
                                        [("2개 이상 일치 · 전이 연결로 묶음", {"size": 11})],
                                        [("그룹 합산 200만원 초과 → 영업임원", {"size": 11})]], name="관련자 판정")
badge(s, 5.55, 2.28, 1, P1C)
box(s, 2.65, 3.9, 3.15, 1.4, "34425F", [[("매출채권 대조", {"bold": True, "size": 13})],
                                        [("90일 초과 연체 → 채권관리팀 협의", {"size": 11})],
                                        [("상계 후 지급 여부를 먼저 결정", {"size": 11})]], name="매출채권 대조")
badge(s, 5.55, 3.78, 2, P2C)
# 정상 갈래
arrow(s, 6.05, 2.6, 6.4, 2.25, color=OK)
text(s, 6.45, 1.55, 2.0, 0.28, "정상 19건", size=11, color=OK, bold=True)
box(s, 6.45, 1.85, 4.3, 0.85, "E8F3EA", [[("빠르게 · 묶음 승인 1번 (영업지원팀)", {"bold": True, "color": OK, "size": 13})],
                                        [("AI가 규칙 근처 위험 5건 표시", {"color": INK, "size": 11})]], name="정상 갈래")
# 예외 갈래: AI → 사람
arrow(s, 6.05, 4.0, 6.4, 3.75, color=WARN)
text(s, 6.45, 2.98, 2.0, 0.28, "예외 21건", size=11, color=WARN, bold=True)
box(s, 6.45, 3.28, 2.05, 1.6, AI, [[("AI", {"bold": True, "size": 14})], [("확인할 점 · 최종 추천", {"size": 11})],
                                  [("90일 직전 연체도 표시", {"size": 11})], [("✓ 코드가 답을 재확인", {"size": 10})]], name="AI")
badge(s, 8.2, 3.16, 2, P2C)
arrow(s, 8.55, 4.08, 8.75, 4.08)
box(s, 8.8, 3.28, 1.95, 1.6, PERSON, [[("사람", {"bold": True, "size": 14})], [("권한 있는 결재자", {"size": 11})],
                                     [("승인 · 조건부", {"size": 11})], [("건별 보류 · 반려", {"size": 11})]], name="사람")
badge(s, 10.45, 3.16, 3, P3C)
# 소명 되돌이
arrow(s, 9.775, 4.93, 9.775, 5.2, color=GRAY, width=1.25, dash=True)
text(s, 6.45, 5.22, 4.3, 0.3, "소명 요청 → 회신 → AI 분류 → 사람 확인 → 원래 결재로 복귀", size=10, color=INK, align=PP_ALIGN.RIGHT)
text(s, 6.45, 5.47, 4.3, 0.3, "기한이 지나면 상위자에게 · 보류 뒤에도 후속 확인 남음", size=10, color=GRAY, align=PP_ALIGN.RIGHT)
badge(s, 10.85, 5.27, 3, P3C)
# 결과
arrow(s, 10.8, 2.27, 11.05, 2.7, color=GRAY)
arrow(s, 10.8, 4.08, 11.05, 3.75, color=GRAY)
box(s, 11.1, 2.45, 1.65, 1.6, "FFFFFF", [[("지급예정", {"size": 11})], [("조건 이행 후 지급", {"size": 11})],
                                         [("채권 상계 후 지급", {"size": 11})]], color=INK, line=LINE, name="결과")
# 사후검토
box(s, 0.6, 5.9, 12.15, 0.6, "FBEDEA", [[("사후검토  ", {"bold": True, "color": WARN, "size": 13}),
                                          ("정보가 바뀌면 이미 지급한 건도 다시 판정 → 1~5월 장려금 200건 중 15건(2,224만원) 권한 미달 발견 → 영업임원 사후 결정",
                                           {"color": INK, "size": 12})]], align=PP_ALIGN.LEFT, name="사후검토")
badge(s, 12.3, 5.78, 1, P1C)
text(s, 0.6, 6.62, 12.1, 0.3,
     "보완장치: AI 답의 숫자·번호를 원본과 대조 · 규칙보다 느슨한 추천 금지 · AI 처리 수준 상한 · 모든 판정·추천·결정은 이력으로 · 최종 결정은 사람 (M4)",
     size=10, color=GRAY, name="보완장치")
page_no(s, 3)
s.notes_slide.notes_text_frame.text = (
    "50초. 1장 문제 번호가 어디서 풀리는지: ① 관련자 그룹 자동 판정 + 사후검토, ② 매출채권 대조(채권관리팀 협의·상계) + AI가 90일 직전도 표시, "
    "③ 사람이 네 가지로 결정하고 소명 뒤 원래 결재로 복귀. 정상 19건은 묶음 승인 1번. 말로: 정상은 빠르게, 예외는 정확하게.")

# ---------------------------------------------------------------- 주요 기능
s = prs.slides.add_slide(BLANK)
title(s, "주요 기능")
feats = [
    ("대기 업무", "부서별 업무와 기한을 한 화면에. 기한이 지나면 상위자에게 자동으로", [3], "0:00"),
    ("규칙 자동 판정", "관련자 그룹·합산으로 결재권 지정, 매출채권 연체·입금 계좌 대조", [1, 2], "0:45 · 1:15"),
    ("AI 확인할 점·최종 추천", "규칙 근처 위험을 찾아 표시하고 건별 처리를 미리 채움. 코드가 답을 재확인", [2], "0:15 · 2:10"),
    ("결재", "상신, 승인·조건부·건별 보류·반려. 다르게 고르면 사유를 남김", [3], "0:45 · 1:55"),
    ("소명·채권 협의", "소명 요청 → 회신을 AI가 질문별로 분류 → 사람 확인. 채권관리팀 상계 협의", [2, 3], "1:30 · 2:10"),
    ("사후검토·이력", "정보가 바뀌면 지급한 건도 다시 판정해 AI 보고서. 모든 판정·결정은 이력으로", [1], "0:45 (이력)"),
]
for i, (n, d, ps, tm) in enumerate(feats):
    x = 0.6 + (i % 3) * 4.1
    y = 1.55 + (i // 3) * 2.65
    box(s, x, y, 3.8, 2.4, BG2, "", radius=0.05, name=f"기능 {i + 1}")
    text(s, x + 0.25, y + 0.22, 0.6, 0.45, f"{i + 1:02d}", size=20, color="A0A7B4", bold=True)
    text(s, x + 0.85, y + 0.26, 2.8, 0.45, n, size=17, color=NAVY, bold=True)
    text(s, x + 0.25, y + 0.9, 3.3, 1.0, d, size=13, color=INK)
    for j, pn in enumerate(ps):
        badge(s, x + 0.25 + j * 0.42, y + 1.85, pn, (P1C, P2C, P3C)[pn - 1])
    text(s, x + 1.9, y + 1.9, 1.65, 0.3, "영상 " + tm, size=11, color=GRAY, align=PP_ALIGN.RIGHT)
foot(s, "①②③ = 주요 문제 정의의 문제 번호 · '영상'은 시연 영상에서 그 기능이 나오는 시각")
page_no(s, 4)
s.notes_slide.notes_text_frame.text = "40초. 기능 6가지를 문제 번호와 함께. 자세한 모습은 바로 다음 영상에서."

# ---------------------------------------------------------------- 3. 시연 영상
s = prs.slides.add_slide(BLANK)
title(s, "시연 영상", "필수 시연 S1 정상 · S2 변경 · S3 정보 부족·건별 보류 (화면 위 자막이 장면 설명)")
box(s, 0.6, 1.75, 8.0, 4.5, "E9ECF1", [[("시연 영상 넣을 자리", {"bold": True, "size": 18, "color": GRAY})],
                                       [("삽입 → 비디오 → 이 상자 크기에 맞추기 (16:9)", {"size": 12, "color": GRAY})]],
    color=GRAY, name="영상 자리")
scenes = [("0:00", "S1 · 대기 업무", "6월 장려금 40건 접수, 부서별 대기 업무"),
          ("0:15", "S1 · 정상 19건 묶음 승인", "AI가 규칙 근처 위험 표시 → 한 번에 승인"),
          ("0:45", "S1 · 관련자 그룹 결재", "3곳 합산 389만원 → 영업임원 조건부 승인 (M2·M3)"),
          ("1:15", "S2 · 마스터 정정 입력", "대륙상사37 계좌 정정 → 자동 재판정"),
          ("1:30", "S2 · 결론 유지와 근거", "일치 정보가 줄어도 그룹 유지(R9) → 합본 소명"),
          ("1:55", "S3 · 건별 보류", "성일상사24만 보류, 나머지는 진행 (M7)"),
          ("2:10", "S3 · 증빙 부족", "AI '추가자료 요청' 제안 → 사람 확정, 기한 지나면 상위자")]
for i, (t, n, d) in enumerate(scenes):
    y = 1.75 + i * 0.68
    box(s, 8.9, y, 0.75, 0.55, NAVY, t, size=11, bold=True)
    text(s, 9.8, y + 0.02, 3.0, 0.6, [[(n, {"bold": True, "size": 13})], [(d, {"size": 10, "color": GRAY})]], size=13)
foot(s, "사후검토(1~5월 2,224만원)는 해결 구조에서 설명 · 질의응답용으로 앱도 함께 켜 둠")
page_no(s, 5)
s.notes_slide.notes_text_frame.text = "2분 50초. 영상은 소리 없이, 장면 전환마다 자막을 읽어 주듯 설명."

# ---------------------------------------------------------------- 4. 돈 낼 이유
s = prs.slides.add_slide(BLANK)
title(s, "도입 효과", "정상 건은 사람 손을 덜고, 예외 건은 놓치지 않고, 모든 판단은 설명할 수 있게")
cards = [
    (OK, "빠르게", "19건 → 1번", "정상 19건을 묶음 승인 1번으로",
     ["건별 검토 대신 한 번에 승인", "AI가 규칙 근처 위험만 골라 표시"]),
    (WARN, "놓치지 않게", "2,224만원", "권한 미달 지급 발견",
     ["관련자 합산으로 결재권 자동 판정", "정보가 바뀌면 지급한 건도 다시 판정"]),
    (NAVY, "설명할 수 있게", "100%", "판정·추천·결정 이력",
     ["누가·언제·왜 결정했는지 남음", "감사·내부통제 점검에 그대로 사용"]),
]
for i, (c, h, num, cap, pts) in enumerate(cards):
    x = 0.6 + i * 4.1
    box(s, x, 1.85, 3.8, 4.6, BG2, "", name=f"카드 {h}", radius=0.05)
    text(s, x + 0.3, 2.1, 3.2, 0.4, h, size=16, color=c, bold=True)
    text(s, x + 0.3, 2.6, 3.2, 0.9, num, size=36, color=c, bold=True)
    text(s, x + 0.3, 3.5, 3.2, 0.4, cap, size=14, color=INK, bold=True)
    text(s, x + 0.3, 4.15, 3.2, 1.6, [[("· " + p, {})] for p in pts], size=14, color=INK)
foot(s, "'100%'는 앱의 모든 판정·결정이 이력 표에 남는다는 뜻 (처리 시간 절감 수치는 측정 전)")
page_no(s, 6)
s.notes_slide.notes_text_frame.text = "50초. 세 카드 순서대로. 숫자는 시연에서 본 것과 같음을 강조."

# ---------------------------------------------------------------- 5. 시행착오 · 한계 · 다음 단계
s = prs.slides.add_slide(BLANK)
title(s, "시행착오와 다음 단계")
cols = [
    (AI, "시행착오", ["AI에게만 위험 찾기를 맡김",
                    "→ 채권 위험 13건을 모두 놓침",
                    "→ 코드가 후보를 계산하고 AI가 판단하도록 바꿈"]),
    (GRAY, "한계", ["승인 당시 관계는 데이터로 확인 불가 (현재 마스터 기준으로 판정)",
                  "증빙 원본은 회사 자료에 없음 → 모의 증빙",
                  "은행 회신도 모의 (교육용 가정, M10)",
                  "판매실적-주문 불일치는 자동으로 못 찾음 (실적 근거 요구·증빙 후 지급은 가능)"]),
    (NAVY, "다음 단계 (2차)", ["판매실적-주문-수금 자동 대사",
                           "채권 협의: 회수 계획 확인을 AI가 정리",
                           "관련자 판정·정보 변경에 AI 역할 확대",
                           "실제 증빙·은행 자료 연동"]),
]
for i, (c, h, pts) in enumerate(cols):
    x = 0.6 + i * 4.1
    box(s, x, 1.55, 3.8, 4.0, BG2, "", radius=0.05, name=f"칸 {h}")
    box(s, x + 0.25, 1.8, 3.3, 0.55, c, h, size=16, bold=True)
    text(s, x + 0.3, 2.6, 3.2, 2.9, [[(p, {"bold": j == 0 and i == 0})] for j, p in enumerate(pts)], size=15, color=INK)
box(s, 0.6, 5.85, 12.1, 0.8, AI, [[("교훈  ", {"bold": True, "size": 18}), ("AI는 '계산'이 아니라 '판단'에 쓴다 — 계산은 코드가, 판단은 AI가, 결정은 사람이", {"size": 17})]],
    name="교훈")
page_no(s, 7)
s.notes_slide.notes_text_frame.text = "50초. 시행착오 한 개를 이야기로(문제→원인→극복). 한계는 솔직하게, 다음 단계로 마무리."

# ---------------------------------------------------------------- 부록: 보완장치
s = prs.slides.add_slide(BLANK)
title(s, "부록 · AI 보완장치", "질의응답용 (발표 장수에는 넣지 않음)")
rows = [("숫자·번호 대조", "AI가 쓴 금액·건수·대리점 번호가 원본과 다르면 그 항목을 뺌"),
        ("규칙 바닥선", "AI 추천이 회사 규칙보다 느슨하면 규칙 쪽으로 올림 (예: 규칙이 조건부면 승인 추천 불가)"),
        ("처리 수준 상한", "AI가 낼 수 있는 처리: 확인 표시 / 건별 조건 / 건별 보류까지, 전체 지급 중단 불가 (M7)"),
        ("금지 표현", "'부정' 같은 단정 표현 금지, 정황은 소명·확인 대상 (M6)"),
        ("사람 확정", "AI 추천은 결정 칸에 미리 채울 뿐, 제출은 권한 있는 사람 · 다르게 고르면 사유 (M1·M4)"),
        ("이력", "AI 원문·코드가 맞춘 것·사람의 최종 결정을 모두 기록")]
for i, (k, v) in enumerate(rows):
    y = 1.75 + i * 0.8
    box(s, 0.6, y, 2.6, 0.62, AI, k, size=14, bold=True)
    text(s, 3.45, y + 0.08, 9.3, 0.6, v, size=14, color=INK, anchor=MSO_ANCHOR.MIDDLE)
page_no(s, 8)

prs.save(OUT)
print(OUT)
