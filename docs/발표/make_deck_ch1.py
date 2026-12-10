"""최종 발표 1장(문제: 기준 없음 + 부정 의심) 슬라이드 (12/06).
1차 make_deck.py의 도형 함수(text·box·arrow·title·foot)를 그대로 쓴다. 모든 그림은 PowerPoint 도형·차트라 직접 고칠 수 있다.
실행 (앱 폴더에서): python docs/발표/make_deck_ch1.py  →  docs/발표/W07_최종발표_1장_20261206_v1.0.pptx
숫자: data/original 원자료 4개 파일 직접 집계 + docs/장려금기준_시뮬레이션.md(647만원). 근거는 최종발표_대응계획_통합.md 1장."""
import csv
import statistics as S
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
src = (HERE / "make_deck.py").read_text(encoding="utf-8")
exec(src.split("# ---------------------------------------------------------------- 표지")[0])  # 공통 도형 함수·색

from pptx.chart.data import CategoryChartData  # noqa: E402
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION  # noqa: E402

OUT = HERE / "W07_최종발표_1장_20261206_v1.0.pptx"
RAW = HERE.parent.parent / "data" / "original" / "01_corevia"
G01 = ["D-011", "D-024", "D-037"]
TINT = "FBEAE8"   # 연한 경고색 카드


def rows(rel):
    with open(RAW / rel, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter="|"))


def notes(s, t):
    s.notes_slide.notes_text_frame.text = t


def dark_bg(s):
    bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
    bg.name = "배경"
    bg.fill.solid()
    bg.fill.fore_color.rgb = rgb(NAVY)
    bg.line.fill.background()
    bg.shadow.inherit = False


def table(slide, x, y, w, data, col_w, row_h=0.42, size=13, hl_col=None, name=None):
    """data[0] = 머리줄. hl_col: 강조할 열 번호(연한 경고색)."""
    shp = slide.shapes.add_table(len(data), len(data[0]), Inches(x), Inches(y), Inches(w), Inches(row_h * len(data)))
    if name:
        shp.name = name
    tb = shp.table
    for j, cw in enumerate(col_w):
        tb.columns[j].width = Inches(cw)
    for i, row in enumerate(data):
        tb.rows[i].height = Inches(row_h)
        for j, val in enumerate(row):
            c = tb.cell(i, j)
            c.margin_left = c.margin_right = Inches(0.1)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            c.fill.solid()
            if i == 0:
                c.fill.fore_color.rgb = rgb(NAVY)
            elif hl_col is not None and j == hl_col:
                c.fill.fore_color.rgb = rgb(TINT)
            else:
                c.fill.fore_color.rgb = rgb("FFFFFF" if i % 2 else BG2)
            tf = c.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            parts = val if isinstance(val, list) else [(val, {})]
            for t, o in parts:
                r = p.add_run()
                r.text = t
                r.font.name = FONT
                r.font.size = Pt(o.get("size", size))
                r.font.bold = o.get("bold", i == 0 or j == 0)
                r.font.color.rgb = rgb("FFFFFF" if i == 0 else o.get("color", INK))
            p.alignment = o.get("align", PP_ALIGN.LEFT) if parts else PP_ALIGN.LEFT
    return shp


def stat(slide, x, y, w, big, label, color=NAVY, fill=BG2, h=1.5, size=34):
    box(slide, x, y, w, h, fill, "", name="카드")
    text(slide, x + 0.25, y + 0.18, w - 0.5, 0.75, big, size=size, color=color, bold=True)
    text(slide, x + 0.25, y + 0.95, w - 0.5, h - 1.05, label, size=13, color=INK)


# ---------------------------------------------------------------- 데이터
rb = rows("sales/sales_rebate_payment_cv.csv")
sales, reb = defaultdict(int), defaultdict(int)
for r in rb:
    sales[r["agency_id"]] += int(r["sales_performance_krw"])
    reb[r["agency_id"]] += int(r["rebate_amount_krw"])
rate = {k: reb[k] / sales[k] * 100 for k in sales}
claim_rates = [int(r["rebate_amount_krw"]) / int(r["sales_performance_krw"]) * 100 for r in rb]
others = [k for k in sales if k not in G01]
corr = S.correlation([sales[k] for k in others], [rate[k] for k in others])
order = sorted(rate, key=lambda k: -rate[k])
g_month = defaultdict(dict)
for r in rb:
    if r["agency_id"] in G01:
        g_month[r["period_ym"]][r["agency_id"]] = int(r["rebate_amount_krw"])

# ---------------------------------------------------------------- 1. 장 표지
s = prs.slides.add_slide(BLANK)
dark_bg(s)
text(s, 0.9, 2.0, 11.5, 0.5, "1장 · 문제", size=20, color="7FD1C7", bold=True)
text(s, 0.9, 2.7, 11.5, 1.8, ["장려금에 기준이 없고,", "그 틈에서 부정이 의심된다"], size=40, color="FFFFFF", bold=True, name="장 제목")
text(s, 0.9, 4.9, 11.5, 0.5, "Corevia 대리점 판매장려금 · 2026년 1~6월 240건 · 원자료 직접 확인", size=16, color="AFC3E0")
notes(s, "10초. 1장은 문제 정의. 두 가지를 말한다: 장려금 기준이 없다, 그 틈에서 쪼개기 부정이 의심되는 곳이 있다.")

# ---------------------------------------------------------------- 2. 기준 없음
s = prs.slides.add_slide(BLANK)
title(s, "장려율에 기준이 없다", "같은 회사 대리점 40곳의 장려율이 제각각이고, 실적 규모와도 관계가 없다")
cd = CategoryChartData()
cd.categories = order
cd.add_series("반기 장려율(%)", [round(rate[k], 2) for k in order])
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(0.6), Inches(1.75), Inches(8.3), Inches(4.9), cd)
gf.name = "대리점별 장려율 차트"
ch = gf.chart
ch.has_legend = False
ch.has_title = True
ch.chart_title.text_frame.text = "대리점별 반기 장려율 (장려금 ÷ 실적, 높은 순)"
tp = ch.chart_title.text_frame.paragraphs[0]
tp.runs[0].font.size, tp.runs[0].font.name, tp.runs[0].font.bold = Pt(13), FONT, True
tp.runs[0].font.color.rgb = rgb(INK)
plot = ch.plots[0]
plot.gap_width = 40
ser = plot.series[0]
ser.format.fill.solid()
ser.format.fill.fore_color.rgb = rgb("9AA5B8")
for i, k in enumerate(order):
    if k in G01:
        pt = ser.points[i]
        pt.format.fill.solid()
        pt.format.fill.fore_color.rgb = rgb(WARN)
va = ch.value_axis
va.minimum_scale, va.maximum_scale, va.major_unit = 0, 18, 3
va.has_major_gridlines = True
va.major_gridlines.format.line.color.rgb = rgb(LINE)
va.tick_labels.font.size, va.tick_labels.font.name = Pt(11), FONT
va.tick_labels.font.color.rgb = rgb(GRAY)
va.format.line.fill.background()
ca = ch.category_axis
ca.tick_labels.font.size, ca.tick_labels.font.name = Pt(8), FONT
ca.tick_labels.font.color.rgb = rgb(GRAY)
ca.format.line.color.rgb = rgb(LINE)
text(s, 1.3, 2.35, 3.2, 0.6, [[("G‑01 세 곳 ", {"bold": True, "color": WARN}), (f"{rate['D-024']:.1f}~{rate['D-037']:.1f}%", {"color": WARN})]], size=13)
text(s, 3.6, 3.1, 4.5, 0.4, f"나머지 37곳 {min(rate[k] for k in others):.1f}~{max(rate[k] for k in others):.1f}%, 근거 없이 흩어짐", size=13, color=GRAY)
stat(s, 9.3, 1.75, 3.45, f"{min(claim_rates):.2f}~{max(claim_rates):.2f}%", "건별 장려율 범위 (240건)", size=28)
stat(s, 9.3, 3.45, 3.45, f"{corr:+.2f}", "실적과 장려율의 상관 (G‑01 제외) → 많이 판다고 더 받지 않음")
stat(s, 9.3, 5.15, 3.45, "없음", "문서화된 장려율 기준, 대상 여부(rebate_eligible) 설명", color=WARN, fill=TINT)
foot(s, "자료: sales_rebate_payment_cv 240건(2026년 1~6월). 장려율 = 대리점별 반기 장려금 합 ÷ 반기 실적 합")
notes(s, "40초. 회사 전체 장려율은 12.47%인데 대리점마다 11~13%로 흩어져 있고, 실적이 크다고 더 받지도 않는다(상관 거의 0). "
         "지급 기준 문서가 없어 왜 이 장려율인지 아무도 설명하지 못한다. 그 가운데 빨간 막대 세 개가 G‑01, 혼자 16%대.")

# ---------------------------------------------------------------- 3. 부정의 정의
s = prs.slides.add_slide(BLANK)
title(s, "무엇을 부정으로 볼 것인가: 쪼개기", "관련 대리점으로 나눠 임원 결재를 피하고, 그 사이 높은 장려율을 받는다")
steps = [
    ("① 나눈다", "수단", "같은 사람이 대리점 여러 곳으로 실적을 나눈다"),
    ("② 결재를 피한다", "목적", "곳마다 월 200만원 이하 → 영업지원팀 전결. 합치면 영업임원 승인 대상"),
    ("③ 높은 장려율 통과", "결과", "임원이 보지 않는 사이 16.6% 장려율이 그대로 지급"),
]
for i, (h, tag, body) in enumerate(steps):
    x = 0.6 + i * 4.2
    last = i == 2
    box(s, x, 1.9, 3.75, 2.35, TINT if last else BG2, "", name=f"단계{i + 1}")
    box(s, x + 0.25, 2.1, 0.9, 0.32, WARN if last else NAVY, tag, size=12, bold=True, radius=0.5)
    text(s, x + 0.25, 2.6, 3.3, 0.5, h, size=20, color=WARN if last else NAVY, bold=True)
    text(s, x + 0.25, 3.2, 3.3, 0.95, body, size=14)
    if not last:
        arrow(s, x + 3.8, 3.07, x + 4.15, 3.07, color=GRAY, width=2.5)
box(s, 9.0, 4.45, 3.75, 0.75, WARN, [[("반기 약 647만원 초과 지급", {"bold": True, "size": 17})]], name="결과 금액")
text(s, 9.0, 5.25, 3.75, 0.4, "회사 평균 장려율(12.47%) 적용 대비", size=11, color=GRAY)
box(s, 0.6, 4.45, 8.1, 1.2, BG2, "", name="해석 카드")
text(s, 0.85, 4.58, 7.7, 1.0, [
    [("지금 구조에서는 쪼개도 장려금이 늘지 않는다. ", {"bold": True}), ("초과분은 장려율 자체에서 나온다. 쪼개기는 그 장려율이 임원 눈에 띄지 않게 하는 수단이다.", {})],
], size=14)
box(s, 0.6, 5.85, 12.15, 0.85, "FFFFFF", "", line=LINE, name="구간형 카드")
text(s, 0.85, 5.97, 11.7, 0.65, [
    [("기준을 구간형으로 바꾸면(예: 매출 5억 이상 ○%) 쪼개기가 곧 돈이 된다. ", {"bold": True}),
     ("20억을 5억×4회로 나눠 네 번 받는 식이다. 그래서 새 기준에는 관련자 그룹 합산 판정이 반드시 따라가야 한다.", {})],
], size=14)
foot(s, "정황 ≠ 부정: 프로그램은 의심과 근거를 올리고, 부정 확정은 권한 있는 사람이 한다(M6). 647만원: docs/장려금기준_시뮬레이션.md")
notes(s, "60초. 이사님 질문 '같은 대표자·계좌·주소의 회사가 왜 거래를 쪼갰을까'에 대한 답. "
         "지금 Corevia 구조(구간·상한 없음)에서는 쪼갠다고 장려금이 늘지 않는다. 쪼개는 이유는 곳마다 200만원 아래로 내려 임원 결재를 피하는 것. "
         "그 사이 16.6%라는 높은 장려율이 아무도 묻지 않고 나갔다. 이사님 예시(5억 이상 ○% → 20억을 5억×4회)는 '구간형 기준이었다면'의 설명으로 쓴다.")

# ---------------------------------------------------------------- 4. G-01 사례
s = prs.slides.add_slide(BLANK)
title(s, "G‑01: 대리점 세 곳, 대표자는 한 사람", "곳마다 200만원 아래, 합치면 매달 임원 승인 대상이었다")
pos = {"D-011": (2.05, 1.9), "D-024": (0.6, 4.35), "D-037": (3.5, 4.35)}
info = {"D-011": "금강상사11", "D-024": "성일상사24", "D-037": "대륙상사37"}
for k, (x, y) in pos.items():
    box(s, x, y, 2.0, 0.95, WARN, [[(k, {"bold": True, "size": 16})], [(info[k], {"size": 12})]], name=k)
arrow(s, 2.4, 2.85, 1.6, 4.35, color=INK, width=2)
arrow(s, 3.7, 2.85, 4.5, 4.35, color=INK, width=2)
text(s, 0.2, 3.25, 1.45, 0.7, ["대표자 같음", "주소 같음"], size=12, color=INK, bold=True, align=PP_ALIGN.RIGHT)
text(s, 4.5, 3.25, 1.5, 0.7, ["대표자 같음", "계좌 같음"], size=12, color=INK, bold=True)
text(s, 0.6, 5.45, 4.9, 0.4, "세 곳 모두 대표자 박상현 · 원본 M3 규칙(2개 이상 일치)으로 한 그룹", size=12, color=GRAY)
box(s, 0.6, 6.0, 4.9, 0.8, TINT, [[("대납 2건: ", {"bold": True}), ("D‑024의 입금(3월 1,136만원, 4월 623만원)이 D‑011·D‑037 공동 계좌에서 나옴", {})]],
    size=12, color=INK, align=PP_ALIGN.LEFT, name="대납")
data = [["월", "D‑011", "D‑024", "D‑037", "그룹 합산", "결재"]]
for m in sorted(g_month):
    v = g_month[m]
    data.append([f"{int(m[5:])}월"] + [f"{v[k] / 1e4:,.0f}만" for k in G01]
                + [[(f"{sum(v.values()) / 1e4:,.0f}만", {"bold": True, "color": WARN})], "영업임원"])
table(s, 6.1, 1.9, 6.65, data, [0.8, 1.05, 1.05, 1.05, 1.3, 1.4], row_h=0.48, size=13, hl_col=4, name="월별 장려금 표")
text(s, 6.1, 5.4, 6.65, 1.0, [
    [("곳마다 최대 187만원 → 6개월 모두 영업지원팀 전결로 처리", {})],
    [("합산하면 389만~487만원 → 원래는 6개월 모두 영업임원 승인 대상", {"bold": True, "color": WARN})],
], size=14)
foot(s, "자료: m_agency_cv, sales_rebate_payment_cv, fin_collection_history_cv. 6월분은 아직 미지급(결재 전). 전결 한도: 대리점별 월 200만원")
notes(s, "50초. 세 곳은 대표자가 같고, D‑011을 사이에 두고 주소·계좌가 겹친다. 원본 규칙(식별정보 2개 이상 일치 = 관련자)으로 한 그룹이다. "
         "곳마다 200만원 아래라 6개월 내내 영업지원팀이 전결했지만, 합치면 매달 400만원 안팎으로 임원 승인 대상이었다. "
         "게다가 D‑024의 외상값을 D‑011·D‑037 공동 계좌가 대신 갚았다. 실제 주인이 같다는 증거다.")

# ---------------------------------------------------------------- 5. 50곳 대조
s = prs.slides.add_slide(BLANK)
title(s, "50곳을 다 봤다: 신호가 겹치는 곳은 G‑01 하나", "다른 대리점은 신호가 하나씩 따로 나올 뿐이라 부정 의심으로 올리지 않는다")
data = [
    ["신호", "G‑01 (D‑011·024·037)", "그 밖의 대리점"],
    ["식별정보 일치", "대표자 같음, 주소·계좌도 겹침", "D‑034·D‑041 대표자 이름만 같음 → 도시·계좌·사업자번호 다름, 동명이인"],
    ["장려율", "16.3~16.8%, 1~3위", "4위부터 12.8% 이하"],
    ["한도 근접 (150만~200만원)", "6건", "5곳에 1~2건씩 흩어짐"],
    ["대납 입금", "2건", "없음 (다른 계좌 입금은 전체 32건 중 이 2건뿐)"],
    ["장기 연체", "162~176일", "23곳에 있음 → 다음 장의 '기준의 빈틈'"],
]
table(s, 0.6, 1.8, 12.15, data, [3.1, 3.6, 5.45], row_h=0.58, size=14, hl_col=1, name="신호 대조표")
for i, (h, body) in enumerate([
    ("정의는 사례가 아니라 기준", "신호(식별정보·장려율·한도 근접·대납)로 매달 점검한다. 이번 6개월에 걸린 것이 G‑01"),
    ("하나로 좁혀진 것이 결과", "단일 신호만으로 의심하지 않는다. 정황 ≠ 부정(M6), 확정은 사람이"),
]):
    x = 0.6 + i * 6.15
    box(s, x, 5.55, 6.0, 1.2, BG2, "", name=f"메시지{i + 1}")
    text(s, x + 0.25, 5.68, 5.5, 0.4, h, size=16, color=NAVY, bold=True)
    text(s, x + 0.25, 6.1, 5.5, 0.6, body, size=13)
foot(s, "자료: 원자료 4개 파일(대리점 마스터·장려금·입금·채권). 장려금·입금은 1~6월 전부, 채권·마스터는 6/30 한 시점")
notes(s, "40초. 의심을 G‑01 하나로 찍은 게 아니라 50곳 전부를 같은 신호로 대조했다. 신호가 겹치는 곳은 G‑01뿐이다. "
         "D‑034·D‑041은 대표자 이름만 같고 나머지가 다 달라 동명이인으로 봤다. "
         "검토 후 제외한 유형: 실적 부풀리기(대리점 출하·반품 데이터 없음), 내부 공모(거래처 부정이 아님).")

# ---------------------------------------------------------------- 6. 기준의 빈틈
s = prs.slides.add_slide(BLANK)
title(s, "회사 전체의 문제는 기준의 빈틈이다", "물건값을 안 낸 대리점에도 장려금이 그대로 나간다")
stat(s, 0.6, 1.85, 3.85, "23 / 40곳", "90일 넘게 연체된 채권이 있는 장려금 대상 대리점", color=WARN, fill=TINT, h=1.75, size=30)
stat(s, 4.75, 1.85, 3.85, "1억 5,478만원", "90일 초과 미회수 채권 합계 (6/30 기준)", color=WARN, fill=TINT, h=1.75, size=30)
stat(s, 8.9, 1.85, 3.85, "22건 2,516만원", "지급일에 이미 만기 후 90일 지난 채권이 있던 승인 건 (14곳, 하한)", color=WARN, fill=TINT, h=1.75, size=30)
box(s, 0.6, 3.95, 5.9, 1.55, BG2, "", name="부정 카드")
text(s, 0.85, 4.08, 5.4, 0.4, "부정 의심", size=15, color=GRAY, bold=True)
text(s, 0.85, 4.5, 5.4, 0.9, [[("한 그룹(G‑01)", {"bold": True, "color": WARN}), ("에 몰려 있다 → 보류·소명·사람 확정으로 처리 (4장)", {})]], size=16)
box(s, 6.85, 3.95, 5.9, 1.55, BG2, "", name="빈틈 카드")
text(s, 7.1, 4.08, 5.4, 0.4, "기준의 빈틈", size=15, color=GRAY, bold=True)
text(s, 7.1, 4.5, 5.4, 0.9, [[("회사 전체", {"bold": True, "color": NAVY}), ("에 퍼져 있다: 근거 없는 장려율, 연체 중 지급", {})]], size=16)
box(s, 0.6, 5.8, 12.15, 0.95, NAVY, [[("그래서 5장: ", {"bold": True, "color": "7FD1C7"}),
                                      ("지급 기준을 바꾸면 회사 이익이 얼마나 바뀌는가", {"bold": True})]], size=20, name="5장 연결")
foot(s, "자료: fin_ar_aging_cv(6/30 미결 채권, 대리점분), sales_rebate_payment_cv 1~5월 승인 건. 6/30에 남은 채권만 세므로 실제보다 적게 잡힌 숫자")
notes(s, "40초. 연체는 G‑01만의 일이 아니다. 장려금 대상 40곳 중 23곳이 90일 넘게 못 받은 돈이 있고, 그 상태에서 장려금이 나간 건이 22건 2,516만원이다. "
         "이건 대리점 한 곳의 부정이 아니라 '연체해도 장려금을 준다'는 기준의 빈틈이다. "
         "그래서 건별 통제(4장)와 함께 지급 기준 자체를 다시 짜야 하고(5장), 그때 회사 이익이 얼마나 바뀌는지가 경영진의 질문이다.")

prs.save(OUT)
print(OUT)
