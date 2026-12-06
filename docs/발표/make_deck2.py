"""2차 발표 PPT (12/02). 1차 make_deck.py의 도형 함수(text·box·arrow·title·foot·page_no)를 그대로 쓴다.
실행 (앱 폴더에서): python docs/발표/make_deck2.py  →  docs/발표/Corevia_W07_2차발표_20261202_v1.0.pptx
숫자는 docs/가정목록.md 확정값(C2·C3·C6·C7·C21·X4·X5). 교육용 가정 데이터."""
from pathlib import Path

from PIL import Image

HERE = Path(__file__).parent
src = (HERE / "make_deck.py").read_text(encoding="utf-8")
exec(src.split("# ---------------------------------------------------------------- 표지")[0])  # 공통 도형 함수·색

OUT = HERE / "Corevia_W07_2차발표_20261202_v1.0.pptx"
FIG = HERE.parent / "그림"
TMP = HERE / "_tmp"
TMP.mkdir(exist_ok=True)


def notes(s, t):
    s.notes_slide.notes_text_frame.text = t


def chip(slide, x, y, w, t, fill, color="FFFFFF", size=11):
    return box(slide, x, y, w, 0.3, fill, t, size=size, color=color, bold=True, radius=0.5)


def dark_bg(s):
    bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height)
    bg.name = "배경"
    bg.fill.solid()
    bg.fill.fore_color.rgb = rgb(NAVY)
    bg.line.fill.background()
    bg.shadow.inherit = False


# ---------------------------------------------------------------- 1. 표지
s = prs.slides.add_slide(BLANK)
dark_bg(s)
text(s, 0.9, 1.3, 11.5, 0.4, "AX 과제 W07 · 2차 발표", size=16, color="AFC3E0")
text(s, 0.9, 1.9, 11.5, 1.8, ["판매장려금", "지급통제 시스템"], size=44, color="FFFFFF", bold=True, name="프로그램 이름")
text(s, 0.9, 4.0, 11.0, 0.5, "Aurora Holdings · Corevia", size=20, color="DCE6F2", name="회사")
text(s, 0.9, 4.7, 11.0, 0.5, "규칙이 판정하고, AI가 짚고, 사람이 결정한다", size=22, color="7FD1C7", bold=True)
text(s, 0.9, 6.5, 11.5, 0.4, "[팀명]  ·  2026-12-03", size=14, color="AFC3E0", name="팀명")
notes(s, "5초. 프로그램 이름과 한 줄. [팀명]은 직접 입력.")

def plain(slide, x1, y1, x2, y2, color=GRAY, width=2.0, dash=False):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = rgb(color)
    c.line.width = Pt(width)
    if dash:
        d = etree.SubElement(c.line._get_or_add_ln(), qn("a:prstDash"))
        d.set("val", "dash")
    return c


# ---------------------------------------------------------------- 2. 세계관 + 기존 구조
s = prs.slides.add_slide(BLANK)
title(s, "Corevia 판매장려금 — 기존 구조")
text(s, 0.6, 1.35, 12.1, 1.3, [
    [("Aurora Holdings 계열사 Corevia", {"bold": True}), ("는 대리점 50곳에 매달 판매장려금을 지급 (1~6월 240건)", {})],
    [("지급 권한: ", {"bold": True}), ("대리점별 월 200만원 이하 영업지원팀 전결, 초과는 영업임원 승인 · 관련자는 합산", {})],
    [("관련 부서: ", {"bold": True}), ("영업지원팀(정산·전결) · 영업임원(한도 초과 승인) · 회계·자금(지급·대사)", {})]],
    size=15)
text(s, 0.6, 2.85, 6.0, 0.4, "기존 구조 (주최 측 기본 흐름)", size=16, color=NAVY, bold=True)
AS = [("영업지원팀", ["정산 요청 접수", "대리점·지급표 취합"]),
      ("영업지원팀 · 영업임원", ["등록정보·한도 검토", "전결 또는 임원 승인"]),
      ("회계·자금", ["지급 반영 → 이체", "지급 결과 대사"])]
for k, (who, lines) in enumerate(AS):
    bx = 0.6 + k * 4.15
    box(s, bx, 3.35, 3.7, 0.45, GRAY, who, size=13, bold=True)
    box(s, bx, 3.8, 3.7, 1.0, "FFFFFF", lines, size=14, color=INK, line=GRAY)
    if k < 2:
        arrow(s, bx + 3.72, 4.3, bx + 4.13, 4.3, color=GRAY)
page_no(s, 2)
notes(s, "25초. Corevia는 대리점 50곳에 매달 장려금을 줌. 권한은 200만원 기준, 관련자는 합산(원본 규칙). "
         "기존 흐름은 주최 측 기본 흐름 그대로: 영업지원팀 취합 → 한도 검토·승인 → 회계·자금 지급·대사. "
         "다음 장에서 이 흐름의 어디서 돈이 새는지 숫자로.")

# ---------------------------------------------------------------- 2. 세계관 + 주요 문제
s = prs.slides.add_slide(BLANK)
title(s, "주요 문제")
P = [("P1", ["관련자 합산 누락", "→ 결재 권한 밖 지급"],
      ["· G-01 3곳 관련자 그룹", "· 각각 200만원 이하 → 전결", "· 합산 월 389만~487만원", "· 1~5월 2,224만원 권한 밖"]),
     ("P2", ["연체 대리점에", "장려금 계속 지급"],
      ["· 90일 초과 연체 1.5억", "· 연체 21곳에 1.1억 지급", "· 지급 전 채권 확인 없음"]),
     ("P3", ["입금 기록과", "채권·마스터 불일치"],
      ["· 다른 대리점 계좌로 입금", "· 입금 ≠ 회수액 32건", "· 청구 전 입금 10건"])]
for i, (no, head, lines) in enumerate(P):
    x = 0.6 + i * 4.1
    box(s, x, 1.45, 3.9, 4.6, BG2, "", line=LINE, name=f"{no} 카드")
    chip(s, x + 0.25, 1.65, 0.55, no, WARN)
    text(s, x + 0.25, 2.1, 3.5, 1.0, head, size=22, color=NAVY, bold=True)
    text(s, x + 0.25, 3.45, 3.5, 3.2, lines, size=19, color=INK)
page_no(s, 3)
notes(s, "50초. 세계관 한 줄 → 문제 세 개. P1 결재 쪼개기(영업+마스터), P2 연체인데 지급(영업+채권), "
         "P3 입금 기록 불일치(회계+마스터·채권). 결론: 각 부서는 규칙을 지켰지만 합쳐 봐야 보인다.")

# ---------------------------------------------------------------- 3. 원본 규칙 + 가정
s = prs.slides.add_slide(BLANK)
text(s, 0.6, 1.0, 4.6, 0.6, "원본 규칙", size=26, color=NAVY, bold=True)
for i, (m, t) in enumerate([("M2", ["대리점별 월 200만원 초과는", "영업임원 승인 (이하는 영업지원팀 전결)"]),
                            ("M3", ["관련자는 합산해서 한도 적용", "대표자·주소·정산계좌 중 2개 이상 일치,", "이어서 연결 (A-B, A-C → A·B·C)"])]):
    y = 2.0 + i * 2.0
    box(s, 0.6, y, 4.6, 1.75, "FFFFFF", "", line=NAVY)
    chip(s, 0.8, y + 0.2, 0.6, m, NAVY)
    text(s, 1.55, y + 0.18, 3.5, 1.4, t, size=14)
text(s, 5.7, 1.0, 7.0, 0.6, "우리 가정", size=26, color=HUMAN, bold=True)
G = [("P1", "G6·G8", ["정보를 바꿔 그룹에서 빠지려 해도", "소명 확인 전까지 원래 그룹·합산 유지", "관계 해소는 영업임원만"],
      "계좌 하나만 바꿔 합산을 피하는 길을 막음"),
     ("P2", "G5·G54", ["90일 초과 연체면 지급 전 채권관리팀 상계 검토",
                       "남은 연체는 AI 회수 계획"],
      "원본에 없는 '연체와 지급의 연결'을 채움")]
for i, (p, g, t, why) in enumerate(G):
    y = 2.0 + i * 2.0
    box(s, 5.7, y, 7.0, 1.75, "FFF8F2", "", line=HUMAN)
    chip(s, 5.9, y + 0.2, 0.5, p, WARN, size=10)
    chip(s, 6.45, y + 0.2, 0.95, g, HUMAN, size=10)
    text(s, 7.6, y + 0.18, 4.95, 1.1, t, size=14)
    text(s, 7.6, y + 1.32, 4.95, 0.3, why, size=12, color=GRAY)
text(s, 0.6, 6.25, 12.1, 0.4,
     "AI는 추천, 결정은 권한 있는 사람(M1·M4) · 원본에 없는 것은 가정으로 정의하고 근거와 함께 기록(M9) · 기준값은 설정으로 바꿀 수 있음",
     size=12, color=GRAY)
page_no(s, 4)
notes(s, "35초. 왼쪽 원본 규칙 두 개(M2 200만원, M3 관련자 합산). 오른쪽은 원본이 비워 둔 곳을 채운 가정 두 개(P1·P2). "
         "질문 대비: P3는 판단 규칙보다 확인 절차(구조 ②의 기록 불일치 확인, AI 브리핑의 입금 정황)로 다룸. "
         "입금 계좌는 보조 정황으로만 씀(G3·G3-1, 원본 M5 구체화). 가정은 docs/가정목록.md에 근거와 함께 기록.")


# ---------------------------------------------------------------- 4·5. 구조 ①·②
def flow(s, steps, y=1.55, h=3.0, w=2.88, size=12):
    gap, x = 0.19, 0.6
    for i, (fill, head, who, lines) in enumerate(steps):
        box(s, x, y, w, 0.5, fill, head, size=15, bold=True)
        text(s, x, y + 0.55, w, 0.3, who, size=11, color=fill, bold=True, align=PP_ALIGN.CENTER)
        box(s, x, y + 0.88, w, h - 0.88, "FFFFFF", "", line=fill)
        text(s, x + 0.13, y + 0.98, w - 0.26, h - 1.0, lines, size=size)
        if i < len(steps) - 1:
            arrow(s, x + w + 0.01, y + 0.25, x + w + gap - 0.01, y + 0.25, color=GRAY)
        x += w + gap


def panel(s, x, y, w, h, head):
    box(s, x, y, w, h, BG2, "", line=LINE)
    text(s, x + 0.2, y + 0.12, w - 0.4, 0.35, head, size=14, color=NAVY, bold=True)


s = prs.slides.add_slide(BLANK)
title(s, "구조 ① 결재 — 규칙이 판정하고, AI가 짚고, 사람이 결정한다", "영업지원팀 · 영업임원")
flow(s, [(CODE, "1. 시스템 판정", "규칙 (코드)", ["· 관련자 그룹 판정", "· 그룹 합산 → 결재 권한", "· 90일 초과 → 채권 검토", "· 입금·정보 변경 정황"]),
         (AI, "2. AI 브리핑", "AI 추천", ["· 부서별 신호 종합", "· AI 브리핑", "· 결정 추천"]),
         (HUMAN, "3. 사람 결정", "영업지원팀 → 영업임원", ["· 200만원 이하 → 전결", "· 200만원 초과 → 상신", "· 영업임원 결재"]),
         (OK, "4. 결과", "다음 단계", ["· 승인 → 지급예정", "· 조건부 → 소명", "· 보류 → 다시 결재"])], size=16)
# 아래 왼쪽: 관련자 판정 원리
panel(s, 0.6, 4.75, 5.9, 2.15, "관련자 판정 (M3)")
text(s, 0.8, 5.1, 5.5, 0.3, "대표자·주소·정산계좌 중 2개 이상 같으면 관련자, 관계는 이어서 연결", size=11, color=GRAY)
pts = {"A": (1.35, 6.25), "B": (3.55, 5.7), "C": (5.75, 6.25)}
plain(s, 1.75, 6.15, 3.15, 5.8, color=CODE, width=2.5)
plain(s, 3.95, 5.8, 5.35, 6.15, color=CODE, width=2.5)
plain(s, 1.75, 6.45, 5.35, 6.45, color=GRAY, width=1.5, dash=True)
text(s, 1.45, 5.62, 1.5, 0.3, "대표자·주소", size=11, color=CODE, bold=True)
text(s, 4.55, 5.62, 1.6, 0.3, "대표자·정산계좌", size=11, color=CODE, bold=True)
text(s, 2.55, 6.5, 2.0, 0.3, "직접은 안 겹쳐도 한 그룹", size=10, color=GRAY, align=PP_ALIGN.CENTER)
for k, (cx, cy) in pts.items():
    box(s, cx - 0.4, cy - 0.25, 0.8, 0.5, "FFFFFF", k, size=15, color=NAVY, line=NAVY, bold=True,
        shape=MSO_SHAPE.OVAL)
# 아래 오른쪽: 합산 → 결재 권한
panel(s, 6.8, 4.75, 5.9, 2.15, "결재 권한: 대리점별이 아니라 그룹 월 합산으로 (M2)")
base, sc = 6.65, 1.25 / 400  # 400만원 = 1.25인치
lim_y = base - 200 * sc
for k, (lab, v) in enumerate([("A", 137), ("B", 119), ("C", 133)]):
    bx = 7.15 + k * 0.75
    hgt = v * sc
    box(s, bx, base - hgt, 0.5, hgt, AI, "", radius=0.05)
    text(s, bx - 0.1, base + 0.02, 0.7, 0.25, f"{lab} {v}만", size=10, color=GRAY, align=PP_ALIGN.CENTER)
arrow(s, 9.4, base - 0.4, 9.95, base - 0.4, color=GRAY)
hgt = 389 * sc
box(s, 10.1, base - hgt, 0.7, hgt, WARN, "", radius=0.05)
text(s, 9.9, base + 0.02, 1.1, 0.25, "합산 389만", size=10, color=WARN, bold=True, align=PP_ALIGN.CENTER)
plain(s, 7.0, lim_y, 11.0, lim_y, color=NAVY, width=1.5, dash=True)
text(s, 11.05, lim_y - 0.15, 1.6, 0.3, "200만원", size=10, color=NAVY, bold=True)
text(s, 10.95, 5.2, 1.7, 0.6, ["넘으면", "영업임원 결재"], size=11, color=WARN, bold=True)
page_no(s, 5)
notes(s, "30초. 규칙이 먼저 판정: 대표자·주소·정산계좌 중 2개 이상 같으면 관련자, 관계는 이어서 연결(아래 왼쪽 그림). "
         "결재 권한은 대리점별이 아니라 그룹 월 합산으로 보고, 200만원을 넘으면 영업지원팀은 상신만 하고 영업임원이 결재(아래 오른쪽). "
         "AI는 영업·마스터·채권·회계 신호를 엮어 확인할 점과 추천을 내고, 사람은 AI가 짚은 건만 확인해 결정. "
         "조건부 승인이면 합본 소명으로 이어짐 — 영상에서 이 길을 그대로 봄.")

s = prs.slides.add_slide(BLANK)
title(s, "구조 ② 채권 검토 — 못 받은 돈을 지급 전에 정리한다", "채권관리팀 · 결재와 동시에 진행, 둘 다 끝나야 지급예정")
flow(s, [(CODE, "1. 대상 선정", "규칙 (코드)", ["· 기준일 90일 초과 건", "· AI 판정 채권 위험 건", "· 재무 데이터 계산", "  (연체율·연령 분석 등)"]),
         (AI, "2. AI 채권 브리핑", "AI 추천", ["· 상계 추천", "· 회수 계획 초안", "· 기록 불일치 원인"]),
         (HUMAN, "3. 채권관리팀 결정", "대리점별", ["· 전액 상계", "· 일부 상계", "· 그대로 지급", "· 회수 계획 확인 후 지급", "· 보류 (해제 조건)", "+ 회수 계획 확정"]),
         (OK, "4. 결과", "지급·기록", ["· 송금 = 장려금 − 상계", "· 안내 PDF", "· 증감표 반영"])], h=3.2, size=16)
page_no(s, 6)
notes(s, "30초. 90일 넘은 채권이 있으면 결재와 동시에 채권 검토가 열리고, 둘 다 끝나야 지급. "
         "AI가 상계와 회수 계획을 제안: 월 평균 회수액의 1/3을 회당 기준으로 회차 수를 정하고, AI가 사실을 근거로 ±1회차, "
         "코드가 첫 회수·빈 회차·6회차 상한을 검사. 3회차를 넘으면 장기라 채권관리팀이 사유를 적어 확정. 송금은 상계액을 빼고 나감.")

# ---------------------------------------------------------------- 6. 시연 영상
s = prs.slides.add_slide(BLANK)
dark_bg(s)
text(s, 0.9, 0.6, 11.5, 0.6, "시연 영상 (약 2분 55초)", size=28, color="FFFFFF", bold=True)
box(s, 0.9, 1.5, 7.6, 4.9, "2A3A5C", ["[영상 삽입]", "삽입 → 비디오 → 이 장치"], size=18, color="AFC3E0", name="영상 자리")
scenes = ["1 업무 요약", "2 정상 결재 → 결재 완료", "3 G-01 전결 한도 초과 상신",
          "4 영업임원 결재 (AI 브리핑)", "5 소명: 엉뚱한 증빙 → 추가 자료 → 인정", "6 채권 검토 → G-01 지급예정",
          "7 지급완료 · 증감표"]
text(s, 8.9, 1.55, 3.8, 4.8, scenes, size=14, color="DCE6F2")
page_no(s, 7)
notes(s, "영상 재생. 장면 순서는 오른쪽 목록. 영상 파일이 나오면 왼쪽 자리에 넣는다.")


# ---------------------------------------------------------------- 부록
def fig_slide(img, head, sub, n):
    s = prs.slides.add_slide(BLANK)
    title(s, head, sub)
    w, h = Image.open(img).size
    maxw, maxh = 12.1, 5.55
    sc = min(maxw / w, maxh / h)
    s.shapes.add_picture(str(img), Inches(0.6 + (maxw - w * sc) / 2), Inches(1.65), Inches(w * sc), Inches(h * sc))
    page_no(s, n)
    return s


fig_slide(FIG / "전체구조도.png", "부록 1. 전체 구조", "규칙 → AI → 사람 → 결과·기록 4층", 8)
im = Image.open(FIG / "경우별흐름도.png")
W, H = im.size
halves = [im.crop((0, 0, W, H // 2 + 20)), im.crop((0, H // 2 - 20, W, H))]
for k, part in enumerate(halves):
    p = TMP / f"경우별흐름도_{k + 1}.png"
    part.save(p)
    fig_slide(p, f"부록 {2 + k}. 경우별 흐름 ({k + 1}/2)", "장려금 한 건이 판정부터 지급(또는 중단)까지 가는 14가지 · 11/30 기준 그림", 9 + k)

prs.save(OUT)
print("saved", OUT)
