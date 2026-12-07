"""최종 발표 전체 슬라이드 (12/07). 1장은 make_deck_ch1.py를 그대로 불러 쓰고, 표지·흐름·2~5장을 더한다.
실행 (앱 폴더에서): python docs/발표/make_deck_final.py  →  docs/발표/W07_최종발표_20261207_v1.1.pptx
근거: 최종발표_대응계획_통합.md(폐지 항목 제외), 장려금지급기준_안.md, 경영진보고_장려금정책.md, 정책백테스트_결과.md,
규칙백테스트_결과.md·규칙백테스트_채점_h2.md. 6월분 건수·금액은 앱 상태(7/1 초기, 사건 5개)에서 읽은 값.
발표 15분: 표지·흐름 0:30 · 1장 2:55 · 2장 2:00 · 3장 1:15 · 4장 2:30(영상 포함) · 5장 5:35(영상 포함)."""
import re
from pathlib import Path

HERE = Path(__file__).parent
_ch1 = (HERE / "make_deck_ch1.py").read_text(encoding="utf-8")
_head, _rest = _ch1.split("# ---------------------------------------------------------------- 1. 장 표지")
_ch1_body = _rest.split("prs.save(OUT)")[0]
exec(_head)  # 1차 도형 함수·색 + 1장 표·카드 함수 + 원자료 집계

from pptx.chart.data import CategoryChartData  # noqa: E402,F811
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION  # noqa: E402,F811

OUT = HERE / "W07_최종발표_20261207_v1.1.pptx"
TEAL = "7FD1C7"


def divider(no, head, lines, sub, note):
    s = prs.slides.add_slide(BLANK)
    dark_bg(s)
    text(s, 0.9, 2.0, 11.5, 0.5, f"{no}장 · {head}", size=20, color=TEAL, bold=True)
    text(s, 0.9, 2.7, 11.5, 1.8, lines, size=40, color="FFFFFF", bold=True, name="장 제목")
    text(s, 0.9, 4.9, 11.5, 0.5, sub, size=16, color="AFC3E0")
    notes(s, note)
    return s


def card(s, x, y, w, h, head, body, fill=BG2, head_color=NAVY, size=13, name=None):
    box(s, x, y, w, h, fill, "", name=name or head, radius=0.06)
    text(s, x + 0.22, y + 0.15, w - 0.44, 0.4, head, size=15, color=head_color, bold=True)
    text(s, x + 0.22, y + 0.58, w - 0.44, h - 0.7, body, size=size)


def style_chart(ch, title_txt=None, legend=False, vmax=None, vmin=None, unit=None):
    ch.has_legend = legend
    if legend:
        ch.legend.position = XL_LEGEND_POSITION.TOP
        ch.legend.include_in_layout = False
        ch.legend.font.size, ch.legend.font.name = Pt(12), FONT
    if title_txt:
        ch.has_title = True
        ch.chart_title.text_frame.text = title_txt
        r = ch.chart_title.text_frame.paragraphs[0].runs[0]
        r.font.size, r.font.name, r.font.bold = Pt(13), FONT, True
        r.font.color.rgb = rgb(INK)
    else:
        ch.has_title = False
    va = ch.value_axis
    if vmax is not None:
        va.maximum_scale = vmax
    if vmin is not None:
        va.minimum_scale = vmin
    if unit is not None:
        va.major_unit = unit
    va.has_major_gridlines = True
    va.major_gridlines.format.line.color.rgb = rgb(LINE)
    va.tick_labels.font.size, va.tick_labels.font.name = Pt(11), FONT
    va.tick_labels.font.color.rgb = rgb(GRAY)
    va.format.line.fill.background()
    ca = ch.category_axis
    ca.tick_labels.font.size, ca.tick_labels.font.name = Pt(12), FONT
    ca.tick_labels.font.color.rgb = rgb(INK)
    ca.format.line.color.rgb = rgb(LINE)


def labels(series, fmt='#,##0.0', pos=None, color=INK, size=12, bold=True):
    dl = series.data_labels
    dl.show_value = True
    dl.number_format, dl.number_format_is_linked = fmt, False
    if pos is not None:
        dl.position = pos
    dl.font.size, dl.font.name, dl.font.bold = Pt(size), FONT, bold
    dl.font.color.rgb = rgb(color)


def fill(series, color):
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = rgb(color)


# ---------------------------------------------------------------- 표지
s = prs.slides.add_slide(BLANK)
dark_bg(s)
text(s, 0.9, 1.3, 11.5, 0.4, "AX 과제 W07 · 최종 발표", size=16, color="AFC3E0")
text(s, 0.9, 1.9, 11.5, 1.8, ["판매장려금", "지급 정책 에이전트"], size=44, color="FFFFFF", bold=True, name="프로그램 이름")
text(s, 0.9, 4.0, 11.0, 1.0,
     "Corevia 대리점 판매장려금에서 기준 없는 지급과 쪼개기 의심을 찾아 통제하고, 새 지급 기준의 재무 효과를 계산해 경영진의 선택을 돕는다",
     size=18, color="DCE6F2", name="한 줄 설명")
text(s, 0.9, 6.5, 11.5, 0.4, "[팀명]  ·  2026-12-14", size=14, color="AFC3E0", name="팀명")
notes(s, "10초. 프로그램 이름과 한 줄 설명. [팀명]은 직접 입력.")

# ---------------------------------------------------------------- 발표 흐름
s = prs.slides.add_slide(BLANK)
title(s, "15분 동안 할 이야기", "문제를 찾고(1~2장), 의심 건을 처리하고(3~4장), 지급 기준을 경영진이 고른다(5장)")
flow = [
    ("1", "문제", "장려율에 기준이 없고, G‑01 쪼개기 의심 반기 약 647만원", "3분"),
    ("2", "데이터", "장려금은 매출총이익의 65%, 규칙은 처음 보는 달로 검증", "2분"),
    ("3", "AI", "규칙으로 쓸 수 없는 일만 맡고, 숫자는 코드가 계산", "1분"),
    ("4", "실행 통제", "의심 건은 보류 → 소명 → 사람 확정 (시연)", "2분 30초"),
    ("5", "정책 선택", "이익 연동 C안 연 6,406만원 절감, 경영진이 고름", "5분 30초"),
]
for i, (n, h, body, t) in enumerate(flow):
    x = 0.6 + i * 2.48
    last = i == 4
    box(s, x, 2.0, 2.2, 3.4, NAVY if last else BG2, "", name=f"장{n}")
    text(s, x + 0.2, 2.2, 1.8, 0.6, f"{n}장", size=26, color=TEAL if last else NAVY, bold=True)
    text(s, x + 0.2, 2.85, 1.8, 0.5, h, size=20, color="FFFFFF" if last else INK, bold=True)
    text(s, x + 0.2, 3.5, 1.85, 1.4, body, size=13, color="DCE6F2" if last else INK)
    text(s, x + 0.2, 4.95, 1.8, 0.35, t, size=12, color=TEAL if last else GRAY, bold=True)
    if not last:
        arrow(s, x + 2.22, 3.7, x + 2.46, 3.7, color=GRAY, width=2)
box(s, 0.6, 5.85, 12.15, 0.9, BG2, [[("가장 오래 보는 곳은 5장: ", {"bold": True, "color": NAVY}),
                                     ("지급 기준을 바꾸면 회사 이익이 얼마나 바뀌는지, 그 대가는 무엇인지 숫자로 보고 경영진이 고른다", {"color": INK})]],
    size=16, align=PP_ALIGN.LEFT, name="5장 강조")
notes(s, "20초. 흐름만 짚는다. 앞의 네 장은 5장의 결정을 위한 근거다. 시간도 5장에 가장 많이 쓴다.")

# ---------------------------------------------------------------- 1장 (make_deck_ch1.py 그대로)
exec(_ch1_body)
_times = {2: "5초", 3: "35초", 4: "45초", 5: "40초", 6: "25초", 7: "25초"}  # 1장 6장의 새 시간 (전체 15분에 맞춤)
for i, sl in enumerate(prs.slides):
    if i in _times:
        tf = sl.notes_slide.notes_text_frame
        tf.text = re.sub(r"^\d+초\.", _times[i] + ".", tf.text)

# ---------------------------------------------------------------- 2장 표지
divider(2, "데이터", ["장려금을 회사에 남는 돈으로 다시 보고,", "규칙은 처음 보는 달로 검증했다"],
        "원본 Corevia 파일 7개 + 외부 시장 자료 1개 · 원본은 읽기만 함",
        "5초. 2장은 데이터를 어떻게 다뤘나. 두 가지: 결론을 만든 전처리(65%), 결론을 검증한 전처리(백테스트).")

# ---------------------------------------------------------------- 2-1. 데이터 지도
s = prs.slides.add_slide(BLANK)
title(s, "어느 부서 자료에도 '대리점별로 회사에 남는 이익'은 없었다", "장려금은 대리점 단위, 원가는 제품 단위, 대리점의 제품 구성은 주문 파일에만 있다")
data = [
    ["원본 파일", "건수", "단위", "쓰는 곳"],
    ["sales_rebate_payment_cv", "240건", "대리점 × 월", "장려금·실적·결재 기록"],
    ["m_agency_cv", "50곳", "대리점", "관련자 판정 (대표자·주소·계좌)"],
    ["fin_collection_history_cv", "32건", "입금", "대납 확인 (등록 계좌와 다른 입금)"],
    ["fin_ar_aging_cv", "146건", "채권 (6/30)", "연체 보류"],
    ["fin_income_statement_cv", "180행", "제품 × 월", "원가·매출총이익"],
    ["sales_orders_cv", "19,801건", "주문 (표본)", "대리점별 제품 구성"],
    ["m_product_cv", "6개", "제품", "제품군"],
    ["ext_category_growth (외부)", "-", "제품군", "시장 성장률 (성장 가산 문턱)"],
]
table(s, 0.6, 1.8, 7.7, data, [2.6, 0.9, 1.25, 2.95], row_h=0.5, size=12, name="원본 파일 표")
text(s, 8.7, 1.8, 4.05, 0.4, "원자료를 직접 열어 바로잡은 사실", size=15, color=NAVY, bold=True)
facts = [
    ("채권 파일은 6/30 미결 목록뿐", "지난 달 채권과 실적을 대사할 수 없다 → 연체 숫자는 하한으로 말한다"),
    ("출하 파일은 직거래 고객만", "대리점 주문 0건 → 실적 부풀리기는 대조할 자료가 없어 부정 유형에서 뺐다"),
    ("주문 파일은 표본", "장려금 실적과 맞는 달이 240건 중 105건 → 대리점 간 원가율 차이는 말하지 않는다"),
]
for i, (h, b) in enumerate(facts):
    y = 2.3 + i * 1.5
    box(s, 8.7, y, 4.05, 1.35, BG2, "", name=f"사실{i + 1}", radius=0.08)
    text(s, 8.9, y + 0.13, 3.7, 0.4, h, size=14, color=INK, bold=True)
    text(s, 8.9, y + 0.55, 3.7, 0.8, b, size=12, color=INK)
foot(s, "자료: data/original/01_corevia 7개 파일(2026년 1~6월), rawdata 외부 시장 자료. 원본은 바꾸지 않고 달별로 잘라 읽기만 함")
notes(s, "30초. 에이전트가 보는 자료는 이 여덟 개다. 장려금은 대리점 단위, 원가는 제품 단위라 어느 부서 자료에도 '대리점별로 회사에 남는 이익'이 없다. "
         "원자료를 열어 보고 바로잡은 사실도 있다: 채권 파일은 6/30 미결 목록뿐이고, 출하 파일엔 대리점 주문이 없고, 주문 파일은 표본이다. "
         "그래서 말할 수 있는 것과 없는 것을 나눴다.")

# ---------------------------------------------------------------- 2-2. 전처리 ① 65%
s = prs.slides.add_slide(BLANK)
title(s, "다시 짠 첫 숫자: 장려금은 매출총이익의 65%", "원본은 장려율 12.47%(매출 대비)만 보여 줘서 작아 보인다. 경영자는 회사에 남는 돈으로 판단한다")
cd = CategoryChartData()
cd.categories = ["2026 상반기 (지금)", "2027 하반기 (지금 기준 유지 시 전망)"]
cd.add_series("장려금", (12.5, 12.5))
cd.add_series("회사 몫", (6.8, 4.5))
gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED, Inches(0.6), Inches(1.8), Inches(8.0), Inches(4.4), cd)
gf.name = "100원당 매출총이익 차트"
ch = gf.chart
style_chart(ch, "100원어치 팔 때 남는 돈(매출총이익)을 누가 가져가나 (원)", legend=True, vmin=0, vmax=20, unit=5)
ch.plots[0].gap_width = 60
ch.category_axis.reverse_order = True
fill(ch.plots[0].series[0], WARN)
fill(ch.plots[0].series[1], NAVY)
for ser in ch.plots[0].series:
    labels(ser, '0.0"원"', XL_LABEL_POSITION.CENTER, color="FFFFFF", size=14)
stat(s, 9.0, 1.8, 3.75, "65%", "지금 장려금 ÷ 매출총이익 (반기 2.33억 / 3.60억)", color=WARN, fill=TINT, h=1.55, size=40)
stat(s, 9.0, 3.6, 3.75, "74%", "2027 하반기 전망. 원가가 반기마다 0.8%p씩 오르는데 장려금은 매출에 묶여 그대로", color=WARN, fill=TINT, h=1.75, size=40)
box(s, 9.0, 5.6, 3.75, 0.95, NAVY, [[("문제는 한 그룹이 아니라 ", {"size": 13}), ("기준이 원가를 못 따라가는 구조", {"bold": True, "size": 13, "color": TEAL}), (" → 5장", {"size": 13})]],
    align=PP_ALIGN.LEFT, name="5장 연결")
foot(s, "전망 가정: 원가 추세 지속(반기 −0.81%p, 대부분 PL‑01 원료), 2024~25년 장려율 12.47%. 대리점별 제품 구성은 표본 주문으로 추정. 재현: tools/rebate_burden_trend.py")
notes(s, "45초. 흩어진 세 자료(원가·주문 구성·장려금)를 대리점 단위로 합치면 처음 나오는 숫자다. 100원어치 팔면 남는 돈이 19원인데 장려금이 12.5원, 65%다. "
         "원가가 반기마다 0.8%p씩 오르는데 장려금은 매출 기준이라 줄지 않는다. 지금 기준을 유지하면 2027년 하반기엔 74%, 회사 몫은 4.5원. "
         "말하면 안 되는 것: '장려금 때문에 회사가 흔들린다'(전사 매출의 1% 미만), '과거보다 올랐다'(2024~25 장려율 자료 없음). 숫자는 짚고만 넘기고 5장에서 다시 쓴다.")

# ---------------------------------------------------------------- 2-3. 전처리 ② 백테스트
s = prs.slides.add_slide(BLANK)
title(s, "부정 신호 규칙은 처음 보는 달로 검증했다", "지난 달로 기준값을 정하고 다음 달에 적용한다. 같은 데이터로 맞추고 같은 데이터로 확인하면 성능이 부풀려진다")
box(s, 0.6, 1.8, 6.0, 4.95, BG2, "", name="실제 데이터 카드", radius=0.04)
text(s, 0.85, 1.95, 5.5, 0.4, "1~6월 실제 데이터", size=17, color=NAVY, bold=True)
text(s, 0.85, 2.4, 5.5, 0.4, "학습 기간을 늘려 가며 3번: 1~3월→4월, 1~4월→5월, 1~5월→6월", size=12, color=GRAY)
real = [
    ("의심 건이 자기 기준선을 끌어올린다", "G‑01을 넣고 장려율 평균+2σ를 그으면 기준선이 1.20%p 높아진다"),
    ("보완: 선을 넘는 대리점을 빼고 다시 긋기", "기준선 14.56~14.72%, G‑01을 넣든 빼든 같다 (정답을 보지 않고 분포로만)"),
    ("달별보다 누적 평균으로 판정", "4·5·6월 모두 G‑01 세 곳을 잡고, 그 밖의 경보는 0건"),
]
for i, (h, b) in enumerate(real):
    y = 2.95 + i * 1.2
    text(s, 0.85, y, 5.5, 0.4, h, size=14, color=INK, bold=True)
    text(s, 0.85, y + 0.4, 5.5, 0.7, b, size=13)
box(s, 6.85, 1.8, 5.9, 4.95, "FFFFFF", "", line=LINE, name="가정 데이터 카드", radius=0.04)
text(s, 7.1, 1.95, 5.4, 0.4, "7~12월 가정 데이터", size=17, color=NAVY, bold=True)
text(s, 7.1, 2.4, 5.4, 0.4, "부정 5그룹·함정 8곳을 심고 정답은 봉인, 규칙 고정 뒤 개봉", size=12, color=GRAY)
for i, (big, lab) in enumerate([("3 / 5", "부정 그룹 잡음 (시작 1~2개월 안)"), ("7 / 8", "함정 통과 (정상인데 의심스러운 곳)"), ("1곳", "잘못 잡음 (동명이인의 상대편)")]):
    x = 7.1 + i * 1.85
    text(s, x, 2.95, 1.75, 0.6, big, size=28, color=NAVY, bold=True)
    text(s, x, 3.6, 1.7, 0.8, lab, size=12, color=INK)
text(s, 7.1, 4.6, 5.4, 1.2, [
    [("원본 규칙을 고친 효과: ", {"bold": True}), ("원본 M3(식별정보 2개 이상 일치)로는 관련자가 아닌 N‑02(주소 1개 일치 + 대납·장려율 상승)를 보완 규칙(1개 일치 + 다른 신호)이 잡았다", {})],
], size=13)
text(s, 7.1, 5.85, 5.4, 0.8, [[("놓친 2그룹 ", {"bold": True, "color": WARN}), ("(장려율을 조금씩 올림, 대납만) → 다음 규칙 후보", {})]], size=13)
foot(s, "가정 데이터 결과는 설계 검증이지 성능 주장이 아니다. 기준값은 분포 공식으로만 정하고 G‑01은 보지 않음(순환 논리 방지). 기준 확정은 마스터관리담당")
notes(s, "45초. 1장의 신호 기준값을 어떻게 정했나. 지난 달로 정하고 처음 보는 다음 달에 적용했다. "
         "실제 데이터에서 찾은 것: 의심 건이 들어가면 기준선이 1.2%p 올라가 규칙이 느슨해진다. 그래서 선을 넘는 대리점을 빼고 다시 긋는 공식으로 바꿨고, 누적 평균으로 보니 4~6월 모두 G‑01만 잡았다. "
         "실제 데이터엔 사례가 G‑01 하나라 7~12월 가정 데이터에 부정과 함정을 심고, 정답은 다른 세션이 숨겼다. 5그룹 중 3그룹, 함정 8곳 중 7곳 통과, 잘못 잡음 1곳. "
         "놓친 두 그룹은 숨기지 않고 다음 규칙 후보로 둔다. 가정 데이터라 성능 주장은 아니다.")

# ---------------------------------------------------------------- 3장
divider(3, "AI", ["AI는 규칙으로 쓸 수 없는 일만 맡는다"],
        "형식이 정해지지 않은 입력을 읽거나, 정답이 없는 글을 쓰는 일 · 결정은 권한 있는 사람",
        "5초. 3장은 AI가 어디에 들어가 있나.")

s = prs.slides.add_slide(BLANK)
title(s, "AI가 맡는 네 가지 일", "숫자는 코드가 계산하고, AI는 그 결과를 읽고 쓴다. 결정은 권한 있는 사람이 한다")
data = [
    ["어디서", "AI가 하는 일", "왜 규칙으로 안 되나", "확인·결정"],
    ["결재 (4장)", "규칙에 안 걸린 '확인할 점' 찾기 (지난 회차·마스터 변경 기록)", "위험 유형이 미리 정해져 있지 않음", "영업지원팀·영업임원"],
    ["소명 (4장)", "대리점 회신 서류를 질문별로 나누고 원본과 대조 (일치·불일치)", "서류 형식이 대리점마다 다름", "담당자가 확인 후 접수 · 불일치는 부정 판단이 아님"],
    ["사후검토 (4장)", "이미 지급된 G‑01 1~5월 15건 2,224만원 검토 보고서", "서술형 판단", "영업임원 (사후 승인·회수 협의)"],
    ["정책 (5장)", "경영진 질문을 계산 도구 7개 중 고르고 조건으로 옮긴 뒤, 결과로 답과 정책 메모 쓰기", "질문 형태가 정해져 있지 않음", "경영진이 확정"],
]
table(s, 0.6, 1.8, 12.15, data, [1.75, 4.6, 2.8, 3.0], row_h=0.78, size=13, name="AI 역할 표")
box(s, 0.6, 5.95, 12.15, 0.85, CODE, [[("숫자 안전장치: ", {"bold": True, "color": TEAL}),
                                       ("AI 답 속 숫자를 코드 계산 결과와 자동 대조 → 맞으면 '코드검증', 다르면 경고. 질문 버튼 경로 50개를 시험해 모두 통과", {})]],
    size=15, align=PP_ALIGN.LEFT, name="숫자 대조")
foot(s, "AI 답은 발표 직전 시연 순서대로 한 번 돌려 저장(캐시)한다. 정황 ≠ 부정(M6), 결정은 권한 있는 사람(M1~M4)")
notes(s, "70초. AI는 네 군데에 들어가 있다. 공통점은 규칙으로 미리 쓸 수 없는 일이라는 것: 정해지지 않은 위험 찾기, 형식이 제각각인 서류 읽기, 서술형 판단, 자유 질문. "
         "숫자는 AI가 만들지 않는다. 경영진 질문을 받으면 AI가 계산 도구를 고르고 코드가 계산하고, AI는 그 결과로만 답한다. 답 속 숫자는 계산 결과와 자동으로 대조한다. "
         "AI가 의심을 올려도 부정 판단이 아니고, 결정은 권한 있는 사람이 한다.")

# ---------------------------------------------------------------- 4장
divider(4, "실행 통제", ["의심 건은 보류 → 소명 → 사람 확정"],
        "실제 6월분 장려금 40건으로 시연",
        "5초. 4장은 지금 앱이 의심 건을 어떻게 처리하나. 실제 데이터로 보여 준다.")

s = prs.slides.add_slide(BLANK)
title(s, "6월분 40건이 갈라지는 길", "원본 규칙(관련자 그룹 합산 200만원)과 지급 기준(30일 초과 연체 보류)으로 코드가 나눈다")
box(s, 0.6, 3.0, 2.6, 1.6, NAVY, [[("6월 장려금", {"size": 14})], [("40건", {"bold": True, "size": 26})], [("3,716만원", {"size": 15})]], name="6월분")
lanes = [
    (1.8, OK, "정상 37건 · 3,327만원", "표시 없음", "영업지원팀 일괄 승인"),
    (3.25, WARN, "G‑01 3건 · 389만원", "그룹 합산 > 200만원", "영업임원 결재 → 보류 → 소명 → 확정"),
    (4.7, NAVY, "연체 29곳 · 2,792만원", "약정일 지나 30일 초과", "이체 때 자동 보류, 완납 시 다음 정산 지급"),
]
for y, col, head, why, who in lanes:
    arrow(s, 3.25, 3.8, 4.0, y + 0.55, color=GRAY, width=2)
    box(s, 4.05, y, 3.6, 1.1, col, [[(head, {"bold": True, "size": 16})], [(why, {"size": 12})]], name=head)
    arrow(s, 7.7, y + 0.55, 8.2, y + 0.55, color=GRAY, width=2)
    box(s, 8.25, y, 4.5, 1.1, BG2, [[(who, {"bold": True, "size": 14, "color": INK})]], align=PP_ALIGN.LEFT, name=who)
box(s, 0.6, 6.05, 12.15, 0.75, BG2, [[("지난 일도 본다: ", {"bold": True, "color": NAVY}),
                                      ("G‑01 1~5월 15건 2,224만원은 영업임원 승인 없이 지급됨 → 사후검토 (AI 보고서 → 영업임원 결정)", {"color": INK})]],
    size=14, align=PP_ALIGN.LEFT, name="사후검토")
foot(s, "연체 보류는 결재와 별도로 지급 단계에서 걸린다(G‑01 3곳도 포함). 채권관리팀은 보류 대상을 확인하고, 기록이 틀리면 정정을 요청한다. 금액은 청구 기준")
notes(s, "30초. 6월분 40건을 코드가 나눈다. 정상 37건은 영업지원팀이 한 번에 승인한다. G‑01 세 곳은 각각 200만원 아래지만 그룹으로 합치면 389만원이라 영업임원에게 간다. "
         "연체 29곳은 결재와 따로 지급 단계에서 자동 보류되고, 완납하면 다음 정산에 나간다. 채권관리팀은 결정하지 않고 확인만 한다. "
         "1~5월에 임원 승인 없이 나간 G‑01 15건은 사후검토로 다시 본다.")

s = prs.slides.add_slide(BLANK)
dark_bg(s)
text(s, 0.9, 0.6, 11.5, 0.6, "시연 1 · 지급 통제", size=26, color="FFFFFF", bold=True)
box(s, 0.9, 1.5, 7.9, 4.9, "2A3858", radius=0.04, lines=[[("시연 영상 자리 (약 1분 50초)", {"size": 20, "color": "AFC3E0"})]], name="영상 자리")
scenes = ["① G‑01 상신: 관련자 합산, AI 확인할 점", "② 영업임원 보류 → 대리점 소명 요청", "③ 회신 서류를 AI가 질문별로 대조 → 담당자 확인",
          "④ 같은 결재자에게 돌아와 확정, 모든 판단이 이력에 남음"]
text(s, 9.2, 1.5, 3.6, 0.4, "영상 순서", size=15, color=TEAL, bold=True)
for i, sc in enumerate(scenes):
    text(s, 9.2, 2.05 + i * 1.0, 3.6, 0.9, sc, size=14, color="DCE6F2")
text(s, 0.9, 6.6, 11.5, 0.5, "건별 통제로 의심 건은 처리하지만, '장려율에 기준이 없다'는 뿌리는 남는다 → 5장", size=15, color=TEAL, bold=True)
notes(s, "1분 50초. 영상 재생. 끝나면 한 줄: 건별 통제로 G‑01은 처리하지만 장려율에 기준이 없다는 뿌리 문제는 그대로다. 그래서 5장, 지급 기준 자체를 고른다.")

# ---------------------------------------------------------------- 5장
divider(5, "정책 선택", ["지급 기준을 바꾸면", "회사 이익이 얼마나 바뀌는가"],
        "1~6월 실제 데이터로 계산 · 에이전트는 계산·비교·추천, 결정은 경영진",
        "5초. 마지막 장, 가장 중요한 장. 경영진이 이 회사를 경영한다면 무엇을 고를지.")

# 5-1. 이익 연동의 뜻
s = prs.slides.add_slide(BLANK)
title(s, "장려금을 이익에 연동하면 원가가 올라도 회사 몫이 지켜진다", "100원어치 팔 때 회사에 남는 돈 (매출총이익 − 장려금)")
cd = CategoryChartData()
cd.categories = ["2024 상반기 (원가 상승 전)", "2026 상반기 (지금)", "2027 하반기 (전망)"]
cd.add_series("지금 방식: 매출의 12.47%", (9.9, 6.8, 4.5))
cd.add_series("이익 연동: 매출총이익의 55.7%", (9.9, 8.5, 7.5))
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.75), Inches(7.6), Inches(4.95), cd)
gf.name = "회사 몫 차트"
ch = gf.chart
style_chart(ch, None, legend=True, vmin=0, vmax=12, unit=3)
ch.plots[0].gap_width, ch.plots[0].overlap = 70, -10
fill(ch.plots[0].series[0], "9AA5B8")
fill(ch.plots[0].series[1], AI)
for ser in ch.plots[0].series:
    labels(ser, '0.0"원"', XL_LABEL_POSITION.OUTSIDE_END, size=13)
card(s, 8.55, 1.8, 4.2, 1.55, "왜 55.7%인가", "원가 상승 전(2024 상반기) 장려금이 매출총이익에서 차지하던 비율. 지금은 65%")
card(s, 8.55, 3.5, 4.2, 1.55, "공식이라 자동으로 따라간다", "기본율 = 대리점 채널 매출총이익률 × 55.7% = 지금 10.73%. 원가가 오르면 장려율이 내려간다")
card(s, 8.55, 5.2, 4.2, 1.55, "요율이 높은 게 문제가 아니다", "아모레퍼시픽 특약점 마진 약 14.3%(2014 공정위)와 같은 범위. 이익이 얇은데 매출 기준으로 주는 게 문제")
foot(s, "전망 가정: 원가 추세 지속, 2024년 장려율 12.47%. 원가가 오르는 동안 대리점 공급가도 그대로였다(원가연동 조항 없는 직거래와 단가 차이 0.2%)")
notes(s, "45초. 2장의 65%를 정책으로 바꾼 것이다. 지금은 매출의 12.47%를 주니까 원가가 오르면 회사 몫만 줄어든다: 9.9원 → 6.8원 → 4.5원. "
         "장려금을 매출총이익의 55.7%로 정하면 원가 상승 부담을 대리점과 같은 비율로 나눈다. 55.7%는 원가가 오르기 전에 나누던 비율로 되돌리는 것이다. "
         "공식이라 원가가 더 오르면 장려율이 자동으로 내려가고, 내리면 올라간다.")

# 5-2. 선택지 카드
s = prs.slides.add_slide(BLANK)
title(s, "선택지 네 개를 대가까지 같이 본다", "공통 조건(관련자 그룹 합산 판정, 30일 초과 연체 보류)은 모든 안에 같고, 차이는 장려금 수준뿐이다")
B, W = {"bold": True}, {"bold": True, "color": WARN}
data = [
    ["", "A. 현행 유지", "B. 매출 정률", "C. 이익 연동 55.7% (추천)", "D. 이익 연동 50%"],
    ["기본율", "기준 없음 (10~17%)", "매출의 12.47%", [("매출총이익 × 55.7% = 10.73%", B)], "× 50% = 9.63%"],
    ["장려금 ÷ 매출총이익", "64.8%", "64.8%", [("55.9%", B)], "50.2%"],
    ["연 절감", "0", "0", [("약 6,406만원", W)], "약 1.05억원"],
    ["회사에 남는 이익 (반기)", "1.27억", "1.27억", [("1.59억", B)], "1.79억"],
    ["2027년 장려금 ÷ 매출총이익", "74%", "74%", [("55.7% 유지", B)], "50% 유지"],
    ["대가: 대리점 장려금 변화", "-", "+1.2% (15곳 감소)", [("−12.7% (40곳)", B)], "−21.6% (40곳)"],
    ["대가: 손익분기", "-", "-", [("실적이 20.2% 넘게 줄면 현행보다 손해", B)], "실적 −29.3%"],
    ["G‑01 반기 장려금", "2,613만 (16.6%)", "1,966만 (12.5%)", [("1,692만 (10.7%)", B)], "1,518만 (9.6%)"],
]
table(s, 0.6, 1.8, 12.15, data, [2.85, 2.1, 2.1, 3.0, 2.1], row_h=0.55, size=13, hl_col=3, name="선택지 비교표")
foot(s, "자료: docs/장려금기준_시뮬레이션.md 12장(1~6월 실제 데이터, 확정 규칙으로 재계산). 연 장려금 A 4.66억 · C 4.02억 · D 3.61억. 성장 가산 10% 포함")
notes(s, "60초. 선택지는 네 개다. 차이는 장려금 수준뿐이고 공통 조건은 같다. B는 모두 12.47%로 맞추는 안이라 재량은 없어지지만 총액은 그대로다. "
         "C안은 연 6,406만원을 아끼고 반기 회사 이익이 1.27억에서 1.59억이 된다. 대신 대리점 40곳 장려금이 평균 12.7% 준다. 이 대가를 같이 보여 주는 게 중요하다. "
         "D안은 절감이 더 크지만 대리점 충격이 21.6%다. 그래서 추천은 C, D는 성과를 보고 다음 반기에 정할 수 있다.")

# 5-3. 민감도
s = prs.slides.add_slide(BLANK)
title(s, "경영진이 고를 숫자는 '장려금 몫' 하나다", "C안 기준 민감도: 값을 범위 양 끝으로 바꿀 때 연 회사 이익 변화 (만원)")
cd = CategoryChartData()
cd.categories = ["장려금 몫 50.7% ↔ 60.7%", "채널 이익률 17.76% ↔ 20.76%", "실적 반응 0 ↔ 1%p당 3%", "가산율 5% ↔ 15%", "상한 이익의 60% ↔ 70%"]
cd.add_series("낮은 쪽", (3597, -2482, 0, 48, 6))
cd.add_series("높은 쪽", (-3591, 2482, -1633, -48, 0))
gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.6), Inches(1.75), Inches(7.9), Inches(4.95), cd)
gf.name = "민감도 차트"
ch = gf.chart
style_chart(ch, None, legend=True, vmin=-4500, vmax=4500, unit=1500)
ch.value_axis.tick_labels.number_format, ch.value_axis.tick_labels.number_format_is_linked = '#,##0', False
ch.category_axis.reverse_order = True
ch.category_axis.tick_labels.font.size = Pt(11)
from pptx.enum.chart import XL_TICK_LABEL_POSITION  # noqa: E402
ch.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
ch.plots[0].gap_width, ch.plots[0].overlap = 45, 100
fill(ch.plots[0].series[0], AI)
fill(ch.plots[0].series[1], "9AA5B8")
for ser in ch.plots[0].series:
    ser.invert_if_negative = False
    labels(ser, '+#,##0;−#,##0;""', XL_LABEL_POSITION.OUTSIDE_END, size=11, bold=False)
card(s, 8.85, 1.8, 3.9, 1.55, "가산율·상한은 효과가 거의 없다", "±48만원 이하. 고급 설정으로 접어 두고, 몫 하나만 고르면 된다")
card(s, 8.85, 3.5, 3.9, 1.55, "판매가 줄면 손해 아닌가", "장려율 1%p당 실적 3% 감소를 가정해도 C안이 현행보다 연 4,773만원 이익")
card(s, 8.85, 5.2, 3.9, 1.55, "데이터가 말하는 것", "1~6월 장려율과 실적의 상관 −0.003. 더 준다고 더 팔지 않았다")
foot(s, "채널 이익률은 회사가 고르는 값이 아니라 원가 위험이다. 이익 연동이라 손실의 55.7%를 대리점이 함께 진다. 자료: docs/경영진보고_장려금정책.md 3-1a")
notes(s, "40초. 숫자를 바꿔 보면 회사 이익을 크게 움직이는 건 장려금 몫 하나다. 가산율과 상한은 수십만원 수준이다. "
         "가장 많이 받을 질문 '장려금을 줄이면 대리점이 덜 팔지 않나': 1%p당 실적이 3% 준다고 강하게 가정해도 C안이 연 4,773만원 이익이다. "
         "그리고 1~6월 데이터에선 장려율과 실적이 관계가 없었다.")

# 5-4. 이번 달 적용
s = prs.slides.add_slide(BLANK)
title(s, "이번 달 확정하면 6월분부터 바뀐다", "6월분 미지급 장려금 40건에 C안과 30일 초과 연체 보류를 적용 (만원)")
cd = CategoryChartData()
cd.categories = ["현행 청구", "C안 금액", "연체 보류 (29곳)", "이번에 지급"]
cd.add_series("기준", (0, 0, 832, 0))
cd.add_series("금액", (3716, 3272, 2441, 832))
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, Inches(0.6), Inches(1.75), Inches(7.6), Inches(4.95), cd)
gf.name = "6월분 적용 차트"
ch = gf.chart
style_chart(ch, None, legend=False, vmin=0, vmax=4000, unit=1000)
ch.value_axis.tick_labels.number_format, ch.value_axis.tick_labels.number_format_is_linked = '#,##0', False
ch.plots[0].gap_width = 55
base, amt = ch.plots[0].series
base.format.fill.background()
for i, col in enumerate(["9AA5B8", AI, WARN, NAVY]):
    pt = amt.points[i]
    pt.format.fill.solid()
    pt.format.fill.fore_color.rgb = rgb(col)
labels(amt, '#,##0"만"', XL_LABEL_POSITION.CENTER, color="FFFFFF", size=15)
card(s, 8.55, 1.8, 4.2, 1.35, "보류는 삭감이 아니다", "완납되면 다음 정산에 지급한다. 지급 시점만 옮겨진다")
card(s, 8.55, 3.3, 4.2, 1.35, "G‑01은 6월분 전액 보류", "3곳 모두 장기 연체. 이익 연동만으로도 389만 → 250만원")
card(s, 8.55, 4.8, 4.2, 1.95, "법적 근거와 구별점",
     "대리점법 제5조①7호: 장려금 지급 사항은 계약서에 적어야 한다 → 기준을 부속서로 명문화. "
     "한샘·퍼시스 시정명령(2024)은 완납해도 주지 않은 것(몰수) → 우리는 완납 시 지급", size=12)
foot(s, "29곳이 보류 대상이라 시행 전 회수 독려 기간(예: 3개월)을 권한다. 보류 기준: 약정일(청구 후 60일)이 지나 30일 넘게 연체한 잔액, 연체액 한도")
notes(s, "45초. 이번 달 확정하면 바로 6월분부터 바뀐다. 청구 3,716만원이 C안 금액 3,272만원이 되고, 그중 30일 넘게 연체한 29곳의 2,441만원은 보류, 이번에 832만원이 나간다. "
         "보류는 깎는 게 아니라 완납하면 다음 정산에 준다. 공정위가 문제 삼은 한샘·퍼시스는 완납해도 안 준 것이라 다르다. "
         "대상이 29곳이나 되니 시행 전에 회수 독려 기간을 두는 게 좋다.")

# 5-5. 정책 백테스트
s = prs.slides.add_slide(BLANK)
title(s, "기준을 바꿔도 지금 통제는 그대로 돈다", "엔진과 규칙은 그대로 두고 지급액만 C안으로 바꿔 1~6월 240건을 다시 돌렸다")
data = [
    ["지급 통제 표시", "현행", "C안"],
    ["관련자 그룹 (G‑01 3곳 × 6개월)", "18", "18"],
    ["영업임원 승인 필요", "18", "18"],
    ["90일 초과 미수채권", "21", "21"],
    ["대납 정황", "12", "12"],
    ["권한 미달 승인 (지난 일)", "15", "15"],
]
table(s, 0.6, 1.8, 6.2, data, [3.8, 1.2, 1.2], row_h=0.55, size=14, name="통제 표시 비교표")
text(s, 0.6, 5.25, 6.2, 1.4, [[("G‑01 그룹 합산: ", {"bold": True}), ("현행 월 389만~487만원 → C안 250만~311만원. 여전히 200만원을 넘어 6개월 모두 영업임원 결재", {})]], size=14)
card(s, 7.15, 1.8, 5.6, 1.5, "은퇴하는 신호: 장려율 이탈·한도 근접",
     "모두 같은 기본율이라 이탈이 없고, 금액이 줄어 한도 근처에 드는 건이 없다. 고장이 아니라 정책의 효과", size=13)
card(s, 7.15, 3.45, 5.6, 1.5, "남는 신호: 식별정보 일치·대납",
     "금액과 무관한 관계 신호. 대납 증거가 있는 D‑024가 의심으로 남고, D‑011·D‑037은 관련자 합산 결재로 계속 잡힌다", size=13)
card(s, 7.15, 5.1, 5.6, 1.65, "다음에 볼 곳: 실적",
     "금액 = 기본율 × 실적이면 더 받는 길은 실적 부풀리기뿐. 대리점 출하·반품 데이터가 생기면 감시 대상이 된다",
     fill=TINT, head_color=WARN, size=13)
foot(s, "재현: tools/policy_backtest.py · 성장 가산은 넣지 않음(분기 단위). 7~12월 가정 데이터에서도 남는 의심은 식별정보 일치 + 대납이 겹친 곳")
notes(s, "40초. 예상 질문 '기준을 바꾸면 지금 통제가 쓸모없어지지 않나'에 대한 답. 엔진은 그대로 두고 금액만 바꿔 돌렸더니 지급 통제 표시는 건수 하나 바뀌지 않았다. "
         "G‑01은 금액이 줄어도 여전히 임원 결재로 간다. 부정 신호 중 금액에서 나오던 두 개는 은퇴한다. 재량으로 장려율을 높이는 통로가 닫혔기 때문이다. "
         "그러면 감시 대상은 실적으로 옮겨 간다. 지금은 대조할 데이터가 없어서, 데이터가 생기면 다음에 볼 곳으로 말한다.")

# 5-6. 시연 2
s = prs.slides.add_slide(BLANK)
dark_bg(s)
text(s, 0.9, 0.6, 11.5, 0.6, "시연 2 · 경영진 화면", size=26, color="FFFFFF", bold=True)
box(s, 0.9, 1.5, 7.9, 4.9, "2A3858", radius=0.04, lines=[[("시연 영상 자리 (약 1분)", {"size": 20, "color": "AFC3E0"})]], name="영상 자리")
scenes = ["① 선택지 A~D 비교, AI 추천 C안", "② What‑If: 장려금 몫을 바꾸면 회사 이익이 바로 다시 계산", "③ AI에게 묻기: \"판매가 줄면?\" → 계산 결과로 답, 코드검증 태그",
          "④ 경영진이 안을 고르고 이유를 적어 확정"]
text(s, 9.2, 1.5, 3.6, 0.4, "영상 순서", size=15, color=TEAL, bold=True)
for i, sc in enumerate(scenes):
    text(s, 9.2, 2.05 + i * 1.0, 3.6, 0.9, sc, size=14, color="DCE6F2")
notes(s, "1분. 영상 재생. 마지막 장면은 경영진이 안을 고르고 확정하는 것. AI 추천과 다르게 골라도 되고, 그 이유가 같이 남는다.")

# 5-7. 결정 요청
s = prs.slides.add_slide(BLANK)
dark_bg(s)
text(s, 0.9, 0.6, 11.5, 0.7, "경영진 결정 요청", size=32, color="FFFFFF", bold=True, name="제목")
text(s, 0.9, 1.35, 11.5, 0.4, "에이전트는 계산·비교·추천까지. 아래 세 가지는 경영진이 정한다", size=16, color="AFC3E0")
asks = [
    ("1", "장려금 수준", "C 55.7% (추천, 연 6,406만원 절감)\nD 50% (연 1.05억원, 대리점 −21.6%)\n단계 적용: 첫 반기 C → 성과 보고 D"),
    ("2", "연체 보류", "약정일 지나 30일 초과 연체 시 연체액 한도로 보류, 완납 시 지급 (6월 기준 29곳)\n시행 전 회수 독려 기간을 둘지"),
    ("3", "G‑01 처리", "지급 보류 → 소명 요청 → 확정되면 그룹 기준으로 재계산하고 초과분 환수 요청\n정황이지 확정이 아니다"),
]
for i, (n, h, body) in enumerate(asks):
    x = 0.9 + i * 3.95
    box(s, x, 2.1, 3.7, 3.3, "2A3858", "", name=f"결정{n}", radius=0.06)
    box(s, x + 0.25, 2.3, 0.6, 0.6, TEAL, n, size=20, color=NAVY, bold=True, shape=MSO_SHAPE.OVAL)
    text(s, x + 1.0, 2.38, 2.5, 0.5, h, size=20, color="FFFFFF", bold=True)
    text(s, x + 0.25, 3.15, 3.25, 2.2, body.split("\n"), size=14, color="DCE6F2")
text(s, 0.9, 5.75, 11.6, 0.9, [
    [("확정한 안은 다음 정산부터 적용하고 대리점에 미리 알린다. 반기마다 다시 검토한다. ", {"color": "DCE6F2"}),
     ("매달 볼 지표: 장려금 ÷ 매출총이익, 정책 금액과 다른 지급 건수, 보류·해제액", {"color": TEAL, "bold": True})],
], size=15)
notes(s, "40초. 결정 요청은 세 가지다. 장려금 수준, 연체 보류, G‑01 처리. 에이전트는 계산하고 비교하고 추천하지만 고르는 건 경영진이다. "
         "확정하면 다음 정산부터 그 기준 하나로 매달 똑같이 계산하니, 지금처럼 매달 다른 장려율이 나올 수 없다. 반기마다 다시 본다.")

# 5-8. 마무리: 1~6월 데이터에서 찾은 문제와 해결 (12/07 추가)
s = prs.slides.add_slide(BLANK)
title(s, "1~6월 데이터에서 찾은 문제, 이렇게 풀었다", "1장에서 원자료로 찾은 문제 네 가지와 4·5장의 해결, C안을 적용한 결과")
data = [
    ["찾은 문제 (1장)", "원자료 숫자", "해결", "C안 적용 결과"],
    ["장려율에 기준이 없다", "건별 10.03~17.44%\n실적과 상관 −0.03", "이익 연동 공식\n기본율 = 채널 매출총이익률 × 55.7%", [("모든 대리점 10.73%", {"bold": True}), ("\n상한 매출총이익의 65%", {})]],
    ["G‑01 쪼개기 의심", "반기 약 647만원 초과\n6개월 모두 영업지원팀 전결", "관련자 그룹 합산 결재\n보류 → 소명 → 사람 확정 (4장 시연)", [("그룹 합산 월 250만~311만원", {"bold": True}), ("\n매달 임원 결재, 쪼개기 이득 0", {})]],
    ["연체 중에도 지급", "90일 초과 연체 23곳\n1억 5,478만원", "30일 초과 연체액 한도로 보류\n완납 시 다음 정산에 지급", [("6월분 29곳 2,441만원 보류", {"bold": True}), ("\n삭감이 아니라 지급 시점 이동", {})]],
    ["원가를 못 따라가는 구조", "장려금 = 매출총이익의 65%\n2027 하반기 74% 전망", "기본율을 이익에 연동\n원가가 오르면 장려율이 내려감", [("매출총이익의 약 55.9%", {"bold": True}), ("\n연 약 6,406만원 절감", {})]],
]
table(s, 0.6, 1.75, 12.15, data, [2.45, 2.75, 3.55, 3.4], row_h=0.9, size=13, hl_col=3, name="문제와 해결 표")
text(s, 0.6, 6.5, 12.15, 0.45, [
    [("남는 것: ", {"bold": True}),
     ("D‑024 대납은 소명을 받아 사람이 확정한다(정황 ≠ 부정). 실적 부풀리기는 대리점 출하·반품 데이터가 생기면 볼 곳", {})],
], size=13)
foot(s, "자료: 1장 원자료 집계, 장려금기준_시뮬레이션.md 12장, 정책백테스트_결과.md(tools/policy_backtest.py), 장려금지급기준_안.md §6")
notes(s, "30초. 마지막 정리. 1장에서 원자료로 찾은 문제는 네 가지였다. 장려율 기준이 없다, G‑01 쪼개기 의심, 연체 중 지급, 원가를 못 따라가는 구조. "
         "기준이 없는 문제와 원가 문제는 이익 연동 공식으로, 쪼개기는 그룹 합산 결재와 보류·소명·확정으로, 연체 중 지급은 30일 초과 보류로 풀었다. "
         "C안을 적용하면 모든 대리점이 10.73%를 받고, G‑01은 금액이 줄어도 매달 임원 결재로 가며, 연 약 6,406만원이 남는다. "
         "남는 것은 D‑024 대납 소명과, 데이터가 생기면 볼 실적이다.")

# ---------------------------------------------------------------- 쪽 번호 (어두운 슬라이드 제외)
for i, sl in enumerate(prs.slides, start=1):
    if not any(sh.name == "배경" for sh in sl.shapes):
        page_no(sl, i)

prs.save(OUT)
print(OUT, len(prs.slides), "slides")
