"""진단 판 → 화면 HTML (사용자 12/08: '예상 화면 이런 식으로' — diag_seven_panels_expected_screen.html 모양).

판마다: 제목 + 근거 등급 배지 → 작은 표 → 핵심 1~3줄 → 보조 표/막대 → 흐린 주의 한 줄.
숫자는 모두 diag_panels 결과 그대로 — 이 파일은 모양만 낸다. 금액은 '3.93억'처럼 한 단위로 줄여 쓴다.
"""
from __future__ import annotations

import html
import json
import re
from typing import Optional

CSS = """
.w{font-size:13px;color:var(--text-primary)}
.pn{background:var(--surface-2);border:0.5px solid var(--border);border-radius:12px;padding:12px 16px;margin-top:12px}
.pn.key{border:2px solid var(--border-danger)}
.hd{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.tt{font-size:15px;font-weight:500}
.q{font-size:12px;color:var(--text-secondary);margin-top:2px}
.pill{font-size:11px;padding:2px 7px;border-radius:var(--radius);white-space:nowrap;margin-left:4px}
.ok{background:var(--bg-success);color:var(--text-success)}
.hy{background:var(--bg-warning);color:var(--text-warning)}
.ho{background:var(--bg-neutral);color:var(--text-secondary)}
.tw{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
th,td{padding:4px 6px;border-bottom:0.5px solid var(--border);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left;white-space:normal}
th{color:var(--text-secondary);font-weight:400;white-space:normal;vertical-align:bottom}
table.wrap td{white-space:normal;vertical-align:top;text-align:left}
tr.g01 td{color:var(--text-danger)}
tr.sum td{font-weight:500}
.k{margin:8px 0 0;padding-left:16px;line-height:1.6}
.k.sm li{margin-bottom:8px}
.rs{color:var(--text-secondary)}
.ai{margin-top:2px;padding:4px 8px;border-left:3px solid var(--border-danger);background:var(--bg-neutral);border-radius:4px}
.sub{font-size:12px;color:var(--text-secondary);margin-top:10px}
.wn{font-size:11px;color:var(--text-muted);margin-top:6px;line-height:1.5}
.bars{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:2px 16px;margin-top:6px}
.br{display:grid;grid-template-columns:minmax(62px,auto) 1fr 52px;gap:6px;align-items:center;font-size:11px}
.bar{height:8px;border-radius:4px;background:var(--bg-neutral);position:relative}
.bar i{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:#888780}
.bar i.hot{background:#D85A30}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:10px}
@media (max-width:900px){.cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
.cd{border:0.5px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--surface-2);display:flex;flex-direction:column}
.cd.red{border-left:4px solid #DC2626}
.cd h4{margin:0 0 6px;font-size:13px;font-weight:600;color:var(--text-secondary);display:flex;justify-content:space-between;gap:6px;align-items:flex-start}
.big{font-size:15px;font-weight:700;line-height:1.4;color:var(--text-primary)}
.nt{font-size:12px;color:var(--text-secondary);margin-top:6px;line-height:1.55;flex:1}
.nt .ln{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.nt .ln+.ln{margin-top:4px}
.pd table:not(.wrap) th,.pd table:not(.wrap) td{white-space:nowrap}
.dt{margin-top:10px;align-self:flex-start;font-size:12px;padding:4px 12px;border-radius:6px;border:1px solid var(--border);background:var(--bg-neutral);color:var(--text-primary);cursor:pointer}
.dt[aria-expanded="true"]{background:#2563EB;color:#fff;border-color:#2563EB}
.sec{font-size:15px;font-weight:700;margin:18px 0 4px}
.cg{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:12px;margin-top:8px}
.cw{border:0.5px solid var(--border);border-radius:10px;padding:10px 12px;background:var(--surface-2)}
.cm{font-weight:700;font-size:13px;margin-bottom:2px}
.ct{font-size:11px;color:var(--text-secondary)}
.cv{position:relative;height:220px;margin-top:4px}
.pn .cg{margin-top:10px}
.pd .pn{border-top:3px solid #2563EB}
.gh{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0 2px}
.go{margin-left:auto;font-size:12px;padding:4px 12px;border-radius:6px;background:#2563EB;color:#fff;text-decoration:none}
.gs{font-size:13px;font-weight:700;margin:16px 0 4px;color:var(--text-secondary)}
.rw{border:0.5px solid var(--border);border-radius:10px;padding:9px 12px;margin-top:6px;background:var(--surface-2);display:grid;grid-template-columns:1fr auto;gap:2px 10px;align-items:start}
.rw.g-ok{border-left:4px solid #16A34A}.rw.g-hy{border-left:4px solid #D97706}.rw.g-ho{border-left:4px solid #94A3B8}
.rw .tt{font-size:12px;color:var(--text-secondary);font-weight:400}.rw .big{font-size:15px}.rw .dt{margin-top:0}
.rw .nt{grid-column:1/-1;margin-top:2px}
.rd{margin-top:8px;padding:6px 10px;border-left:3px solid #2563EB;background:var(--bg-neutral);border-radius:4px;font-size:12px;line-height:1.6}
details.fx{margin-top:8px}details.fx summary{cursor:pointer;color:#2563EB;font-size:12px}
.rg{position:relative;height:56px;margin:18px 8px 4px}.rg .ax{position:absolute;left:0;right:0;top:27px;height:2px;background:var(--border)}
.rg .nb{position:absolute;top:12px;height:32px;background:var(--bg-success);border-radius:4px}
.rg .z{position:absolute;top:8px;height:40px;width:1px;background:#64748B}
.rg .ci{position:absolute;top:24px;height:8px;border-radius:4px;background:#2563EB}
.rg .pt{position:absolute;top:20px;width:12px;height:12px;margin-left:-8px;border-radius:50%;background:#fff;border:3px solid #2563EB}
.rg .lb{position:absolute;top:-16px;transform:translateX(-50%);font-size:11px;font-weight:700;white-space:nowrap}
.rg .tk{position:absolute;top:48px;transform:translateX(-50%);font-size:10px;color:var(--text-muted)}
"""

# 단독 파일로 열 때 쓰는 색 (위젯 안에서는 바깥 변수가 이김)
ROOT = """
:root{--text-primary:#141413;--text-secondary:#3d3d3a;--text-muted:#73726c;--text-success:#265b19;--text-warning:#5a4815;
--text-danger:#7f2c28;--bg-success:#e9f1dc;--bg-warning:#f6eedf;--bg-neutral:#f1efe8;--border:rgba(31,30,29,.15);
--border-danger:#a73d39;--surface-1:#faf9f5;--surface-2:#fff;--radius:8px}
@media (prefers-color-scheme:dark){:root{--text-primary:#faf9f5;--text-secondary:#c2c0b6;--text-muted:#9c9a92;--text-success:#7ab948;
--text-warning:#d1a041;--text-danger:#ee8884;--bg-success:#1b4614;--bg-warning:#483a0f;--bg-neutral:#2c2c2a;--border:rgba(222,220,209,.15);
--border-danger:#cd5c58;--surface-1:#262624;--surface-2:#30302e}}
body{margin:0;padding:16px;background:var(--surface-1);font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI","Malgun Gothic",sans-serif}
.w{max-width:760px;margin:0 auto}
"""

GRADE_CLS = {"확정": "ok", "가설": "hy"}
KEY_PANELS = {3}                       # 장려금 기준을 바꿔야 하는 이유가 가장 직접 보이는 판 (블라인드 쓸모 5점)


def short(text) -> str:
    """금액을 한 단위로: '17억 995만 원' → '17.1억', '1358억 7,413만 원' → '1,359억', '2,281만 원' → '2,281만'. 음수 기호는 '−'."""
    s = str(text)

    def eok(m):
        v = int(m.group(1).replace(",", "")) + (int(m.group(2).replace(",", "")) / 1e4 if m.group(2) else 0)
        return f"{v:,.0f}억" if v >= 100 else (f"{v:.1f}억" if v >= 10 else f"{v:.2f}억")
    s = re.sub(r"(\d[\d,]*)억(?: ([\d,]+)만)? 원", eok, s)
    s = re.sub(r"(\d[\d,]*)만 원", r"\1만", s)
    return re.sub(r"(?<![\w.])-(?=\d)", "−", s)


def _e(x) -> str:
    return html.escape(short(x))


# 사용자 12/09: 세부 표 컬럼·줄 이름을 짧게, 한 줄로. 원래 이름은 마우스를 올리면 보임.
LABELS = {
    "장려율 중앙(2026H1)": "장려율 중앙", "30일 넘은 연체 있는 곳": "30일+ 연체 곳",
    "묶음 (취급 제품 주문, 2024H2 = 100)": "묶음 (24H2=100)", "주문 금액 2026H1": "주문액", "전년비 2026H1": "전년비",
    "시장 (외부 제품군 × 대리점 구성, 연)": "시장 (연)", "대리점 전체 (50곳)": "대리점 전체",
    "월 (2026)": "2026년", "장려금 기준 매출 실적 (대상 전체, G-01 포함 40곳 — 비대상은 실적 없음)": "실적 (대상 40곳)",
    "장려금 기준 매출 실적 2026H1": "실적", "매출총이익률 (직거래 단가 기준)": "매출총이익률", "단가 할인 (주문 비중 가중)": "단가 할인",
    "할인 반영 매출총이익률": "할인 후 이익률", "장려금 ÷ 매출": "장려금÷매출", "실질 공헌이익률 (판관비 전)": "공헌이익률",
    "실질 공헌이익 (판관비 전)": "공헌이익", "대상 전체(G-01 포함)": "대상 전체",
    "판관비 가정 (대리점에 드는 회사 비용)": "대리점 판관비", "A. 대리점 판관비 0.0% (판관비는 직거래에만)": "A. 0%",
    "B. 대리점 판관비 3.5% (직거래의 1/4)": "B. 3.5% (직거래 1/4)", "C. 대리점 판관비 7.0% (직거래의 절반)": "C. 7.0% (직거래 1/2)",
    "D. 대리점 판관비 14.0% (직거래와 같은 비율)": "D. 14.0% (직거래와 같음)", "손익이 0이 되는 대리점 판관비 (매출 대비)": "손익 0 판관비",
    "매출총이익률 (대리점 구성, 직거래 단가)": "매출총이익률",
    "주문 전년비 2026H1 (합계)": "주문 전년비 (합계)", "주문 단가 (직거래 대비, 월 중앙 — 채널 단위라 대상 칸은 G-01 포함 40곳)": "주문 단가 (직거래 대비)",
    "매출총이익률 (직거래 단가 기준, 추정)": "매출총이익률 (추정)", "30일 넘은 연체 ÷ 청구액 (금액)": "30일+ 연체율",
    "계절 (2~3월 저점)": "계절성", "곳 수 (주문 있는 곳)": "곳 수 (주문)", "장려율 (장려금 ÷ 실적)": "장려율",
    "실질 공헌이익률 (판관비 전, 판 3)": "공헌이익률", "30일 넘은 연체 ÷ 청구액 (곳별 중앙)": "30일+ 연체율 (중앙)",
    "장려율 구간": "구간", "실적 2026H1": "실적", "주문 전년비 중앙": "주문 전년비",
    "실적 2분기÷1분기 중앙": "2분기÷1분기", "장려금 ÷ 매출총이익": "장려금÷매출총이익",
    "시험": "검정", "장려율 높은 1/3 − 낮은 1/3 (주문 전년비 중앙 차; T4-6은 절반끼리 비교)": "장려율 상위⅓−하위⅓ 주문 전년비",
    "장려율(그달) ↔ 다음 달 실적 증감 상관": "장려율 ↔ 다음 달 실적 증감",
    "장려율 구간 2026H1 (0.5%p 폭)": "장려율 구간", "평균과 거리 (표준편차)": "평균과 거리(σ)",
    "장려금 ÷ 매출총이익 (묶음 합계)": "장려금÷매출총이익", "몰림 (T4-4, 장려금 많은 순)": "장려금 많은 순",
    "같은 곳들의 실적 몫": "실적 몫", "곳 수 비율": "곳 수 몫",
    "대리점 주문 비중": "주문 비중", "외부 시장 성장 (연)": "시장 성장(연)", "주원료 값": "원료 통화",
    "매출총이익률 2024H1 → 2026H1": "매출총이익률 24H1→26H1", "대리점 구성 전체": "전체", "달러 (환율 영향 받음)": "달러 (환율 영향)",
    "대리점 구성 매출총이익률": "매출총이익률", "장려금 ÷ 매출총이익 (G-01 포함)": "장려금÷매출총이익",
}
_LABEL_RE = ((re.compile(r"^(.+) 실질 공헌이익률$"), r"\1"),
             (re.compile(r"^장려금 ÷ 매출총이익 \(장려율 (.+) 고정 계산\)$"), r"장려금÷매출총이익 (장려율 \1 고정)"))


def _label(c) -> str:
    s = str(c)
    if s in LABELS:
        return LABELS[s]
    for rx, to in _LABEL_RE:
        if rx.match(s):
            return rx.sub(to, s)
    return s


def _cell(tag: str, c, style: str = "") -> str:
    lb = _label(c)
    tip = f' title="{_e(c)}"' if lb != str(c) else ""
    return f"<{tag}{style}{tip}>{_e(lb)}</{tag}>"


def _table(t: Optional[dict], first_w: str = "", mark_g01: bool = True) -> str:
    if not t:
        return ""
    head = "".join(_cell("th", c, f' style="width:{first_w}"' if i == 0 and first_w else "") for i, c in enumerate(t["열"]))
    rows = []
    for r in t["행"]:
        cls = "g01" if mark_g01 and any(str(c) == "G-01" for c in r[:3]) else ("sum" if "손익이 0" in str(r[0]) else "")
        rows.append(f'<tr class="{cls}">' + "".join(_cell("td", c) for c in r) + "</tr>")
    wrap = any(len(_label(c)) > 40 for r in t["행"] for c in r)      # 긴 문장 칸이 있으면 줄바꿈 (지급기준 판)
    return f'<div class="tw"><table{" class=" + chr(34) + "wrap" + chr(34) if wrap else ""}><tr>{head}</tr>{"".join(rows)}</table></div>'


def _pct(s: str) -> Optional[float]:
    m = re.search(r"([+\-−]?\d+(?:\.\d+)?)%", str(s))
    return float(m.group(1).replace("−", "-")) if m else None


def _bars(items: list[tuple[str, float, str, bool]], cols: int = 2) -> str:
    mx = max(v for _, v, _, _ in items) or 1
    rows = "".join(f'<div class="br"><span>{html.escape(l)}</span><div class="bar"><i class="{"hot" if hot else ""}" '
                   f'style="width:{v / mx * 100:.0f}%"></i></div><span>{html.escape(t)}</span></div>' for l, v, t, hot in items)
    return f'<div class="bars" style="grid-template-columns:repeat({cols},minmax(0,1fr))">{rows}</div>'


def panel_html(p: dict, charts: Optional[list] = None) -> str:
    seen, pl = set(), []
    for e in p["근거"][:3]:                              # 카드 코드(T4-2) 대신 등급만, 질문은 마우스를 올리면 (사용자 12/08)
        if e["등급"] not in seen:
            seen.add(e["등급"])
            pl.append(f'<span class="pill {GRADE_CLS.get(e["등급"], "ho")}" title="{html.escape(e.get("질문", ""))}">{html.escape(e["등급"])}</span>')
    pills = "".join(pl)
    diag = p.get("종류", "진단") == "진단"               # 판 3·7 특별 모양은 진단 판에만 (지급기준 판은 표만)
    key = p.get("강조", diag and p["번호"] in KEY_PANELS)
    num = f'{p["번호"]} ' if diag else ""                 # 지급 기준안 판은 번호 없이 (사용자 12/10)
    out = [f'<div class="pn{" key" if key else ""}"><div class="hd"><span class="tt">{num}{html.escape(p["제목"])}</span>'
           f"<span>{pills}</span></div>", f'<div class="q">{html.escape(p["답하는질문"])}</div>']
    if charts:                                           # 세부내역 그래프 (사용자 12/08) — 표 위에
        out.append(chart_grid(charts, f"dc-{p['번호']}"))
    if diag and p["번호"] == 7:                          # 장려율 구간별 곳 수 막대, G-01 구간 강조
        items = [(r[0], int(r[1]), f"{r[1]}곳", "G-01" in r[2]) for r in p["표"]["행"]]
        if not charts:
            out.append('<div class="sub">장려율 구간별 곳 수 (붉은 막대 = G-01)</div>' + _bars(items, 1))
        out.append(_table(p["표"], "22%"))
        out.append(_table(p["표2"], "44%", mark_g01=False))
        out.append(_table(p.get("표3"), "44%", mark_g01=False))
    else:
        out.append(_table(p["표"], "28%"))
    out.append('<ul class="k">' + "".join(f"<li>{_e(k)}</li>" for k in p["핵심"]) + "</ul>")
    if diag and p["번호"] == 3 and p.get("표3"):         # 반기 부담 추이 막대
        items = [(r[0], _pct(r[2]) or 0, r[2], i == len(p["표3"]["행"]) - 1) for i, r in enumerate(p["표3"]["행"])]
        out.append(f'<div class="sub">판관비 가정별 실적 공헌이익률 (어느 줄도 결론 아님)</div>' + _table(p["표2"], "40%"))
        if not charts:
            out.append(f'<div class="sub">{html.escape(p["표3"]["열"][2])}</div>' + _bars(items, 1))
        else:
            out.append(_table(p["표3"], "40%"))
    elif not (diag and p["번호"] == 7):
        for t in ("표2", "표3"):
            if p.get(t):
                out.append(_table(p[t], "40%"))
    out.append(f'<div class="wn">{" · ".join(_e(w) for w in p["주의"])}</div></div>')
    return "".join(out)


def memo_html(interp: dict) -> str:
    """AI 해석 메모(diag_interpret.write) → 맨 위 판. 검증(숫자·인용·금지어)을 통과 못 하면 규칙 문장으로 이미 바뀐 상태."""
    ck = interp["check"]
    pill = (f'<span class="pill ok">검증 통과 · 숫자 {ck["numbers"]["checked"]}개 대조</span>' if ck["ok"]
            else '<span class="pill hy">검증 문제 있음</span>')
    secs = "".join(f'<div class="sub">{html.escape(t)}</div><ul class="k">' + "".join(f"<li>{_e(x)}</li>" for x in xs) + "</ul>"
                   for t, xs in interp["sections"] if xs)
    return (f'<div class="pn"><div class="hd"><span class="tt">진단 요약 (AI 해석)</span><span>{pill}</span></div>'
            f'<div class="q">카드를 읽어 준 글 — 판정·등급은 바꾸지 않음. 결정은 권한 있는 사람(M1~M4)</div>{secs}'
            f'<div class="wn">작성: {html.escape(interp["source"])}{" · " + html.escape(interp["note"]) if interp.get("note") else ""} · '
            f'정황은 부정 판단 아님(M6)</div></div>')


def summary_html(ps: list[dict], reads: Optional[dict] = None) -> str:
    """진단 요약 (사용자 12/08): 판마다 '분석 결과' 한 줄 → 'AI 해석'(무슨 뜻인지 → 어떻게 고칠지). reads = diag_interpret.read_panels."""
    rd = (reads or {}).get("reads", {})
    items = []
    for p in ps:
        if not p.get("요약"):
            continue
        s = p["요약"]
        li = (f'<li><b>{html.escape(p["제목"])}</b> <span class="pill {GRADE_CLS.get(s["등급"], "ho")}">{html.escape(s["코드"])} {html.escape(s["등급"])}</span>'
              f'<div class="rs">분석 결과: {_e(s["글"])}</div>')
        if p["번호"] in rd:
            a, b = rd[p["번호"]]
            li += f'<div class="ai">⇒ AI 해석: {_e(a)} <b>대응:</b> {_e(b)}</div>'
        items.append(li + "</li>")
    src = f' · AI 해석 작성: {html.escape(reads["source"])}{" (" + html.escape(reads["note"]) + ")" if reads.get("note") else ""}' if reads else ""
    return (f'<div class="pn"><div class="hd"><span class="tt">진단 요약</span></div>'
            f'<div class="q">판마다 분석 결과와 AI 해석(무슨 뜻인지 → 지급 기준을 어떻게 고칠지). 확정은 근거가 확실한 것, 가설·판단 보류는 더 확인이 필요한 것</div>'
            f'<ul class="k sm">{"".join(items)}</ul><div class="wn">AI는 추천, 결정은 권한 있는 사람(M1~M4) · 정황은 부정 판단 아님(M6){src}</div></div>')


CHART_JS = "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"


def range_html(c: dict) -> str:
    """상관 하나 = 점 + 범위 막대, '거의 무관' 구간을 옅게 (12/10). 그리는 숫자는 판 표에 나온 값 그대로."""
    est, (lo, hi), band = c["값"], c["범위"], c["무관"]
    w = max(0.5, abs(lo) * 1.2, abs(hi) * 1.2, band * 1.5)
    X = lambda v: f"{(v + w) / (2 * w) * 100:.1f}%"        # noqa: E731
    return (f'<div class="cw"><div class="ct">{_e(c["제목"])}</div><div class="rg"><div class="ax"></div>'
            f'<div class="nb" style="left:{X(-band)};width:{band / w * 50:.1f}%"></div><div class="z" style="left:{X(0)}"></div>'
            f'<div class="ci" style="left:{X(lo)};width:{(hi - lo) / (2 * w) * 100:.1f}%"></div><div class="pt" style="left:{X(est)}"></div>'
            f'<div class="lb" style="left:{X(est)}">{est:+.2f} (범위 {lo:+.2f} ~ {hi:+.2f})</div>'
            + "".join(f'<div class="tk" style="left:{X(v)}">{v:+g}</div>' for v in (-band, 0, band))
            + f'</div><div class="wn">초록 = 거의 무관 구간 · {_e(c["주"])}</div></div>')


def chart_html(c: dict, cid: str) -> str:
    """그래프 한 칸: (메시지) · 제목 · 캔버스 · 주. 그리는 것은 아래 DRAW 스크립트 (정책 선택 그래프와 같은 Chart.js)."""
    if c.get("종류") == "범위":
        return range_html(c)
    spec = html.escape(json.dumps({k: c[k] for k in ("종류", "x", "계열", "단위", "강조")}, ensure_ascii=False), quote=True)
    msg = (f'<div class="cm">{html.escape(c["메시지"])} <span class="pill {GRADE_CLS.get(c.get("근거", ""), "ho")}">{html.escape(c.get("근거", ""))}</span></div>'
           if c.get("메시지") else "")
    return (f'<div class="cw">{msg}<div class="ct">{_e(c["제목"])}</div><div class="cv"><canvas id="{cid}" data-c="{spec}" role="img" '
            f'aria-label="{html.escape(c["제목"])}"></canvas></div>' + (f'<div class="wn">{_e(c["주"])}</div>' if c.get("주") else "") + "</div>")


def chart_grid(cs: list[dict], prefix: str) -> str:
    return '<div class="cg">' + "".join(chart_html(c, f"{prefix}-{i}") for i, c in enumerate(cs)) + "</div>"


DRAW = """<script>(function(){
var BLUE='#2563EB',RED='#DC2626',GRAY='#94A3B8',PAL=[BLUE,'#64748B',RED,'#D97706','#0D9488'];
function f(v,u){if(v==null)return '';if(u==='%')return (Math.round(v*10)/10)+'%';if(u==='만')return v>=1e4?(v/1e4).toFixed(2)+'억':Math.round(v).toLocaleString()+'만';if(u==='곳')return v+'곳';return ''+v;}
function col(l,hot){l=Array.isArray(l)?l.join(' '):''+l;if(hot.indexOf(l)>=0||l.indexOf('G-01')===0)return RED;if(l.indexOf('시장')===0||l.indexOf('직거래')===0)return GRAY;return BLUE;}
var labels={id:'vl',afterDatasetsDraw:function(ch){var c=ch.ctx,u=ch.options.plugins.vl.u,many=ch.data.datasets.length>1&&ch.config.type==='line';if(many)return;
 c.save();c.font='11px sans-serif';c.fillStyle='#334155';
 ch.data.datasets.forEach(function(ds,i){ch.getDatasetMeta(i).data.forEach(function(el,j){var v=ds.data[j];if(v==null)return;var t=f(v,u);
  if(ch.options.indexAxis==='y'){c.textBaseline='middle';c.textAlign=v<0?'right':'left';c.fillText(t,el.x+(v<0?-4:4),el.y);}
  else{c.textAlign='center';c.textBaseline=v<0?'top':'bottom';c.fillText(t,el.x,el.y+(v<0?4:-4));}});});c.restore();}};
function make(el){var s=JSON.parse(el.getAttribute('data-c')),ks=Object.keys(s['계열']),line=s['종류']==='line',one=ks.length===1;
 var ds=ks.map(function(k,i){var d=s['계열'][k];var cl=one?(line?BLUE:s.x.map(function(x){return col(x,s['강조']);})):(k.indexOf('G-01')===0?RED:(k.indexOf('직거래')===0?GRAY:PAL[i%PAL.length]));
  return {label:k,data:d,backgroundColor:cl,borderColor:line?cl:undefined,borderWidth:line?2:0,pointRadius:line?3:0,tension:0,maxBarThickness:40,spanGaps:true};});
 var vax={beginAtZero:!line,grace:'15%',ticks:{callback:function(v){return f(Math.round(v*100)/100,s['단위']);},maxTicksLimit:6},grid:{color:'#eef2f7'}};
 var cax={grid:{display:false},ticks:{font:{size:10},autoSkip:false,maxRotation:0}};
 var xl=s.x.map(function(x){x=''+x;var i=x.indexOf(' (');if(i>0)return [x.slice(0,i),x.slice(i+1)];i=x.indexOf(' ~ ');return i>0?[x.slice(0,i)+' ~',x.slice(i+3)]:x;});
 new Chart(el,{type:line?'line':'bar',data:{labels:xl,datasets:ds},options:{responsive:true,maintainAspectRatio:false,indexAxis:s['종류']==='hbar'?'y':'x',
  scales:s['종류']==='hbar'?{x:vax,y:cax}:{y:vax,x:cax},plugins:{legend:{display:!one,labels:{boxWidth:10,font:{size:11}}},vl:{u:s['단위']},
  tooltip:{callbacks:{label:function(c){return c.dataset.label+': '+f(c.raw,s['단위']);}}}}},plugins:[labels]});el._made=1;}
function draw(root){if(!window.Chart)return;root.querySelectorAll('canvas[data-c]').forEach(function(el){if(!el._made&&el.offsetParent)make(el);});}
var bs=document.querySelectorAll('.w .dt');
function shut(b){var d=document.getElementById(b.getAttribute('aria-controls'));d.hidden=true;b.setAttribute('aria-expanded','false');b.textContent='세부 확인 ▾';}
bs.forEach(function(b){b.addEventListener('click',function(){var d=document.getElementById(b.getAttribute('aria-controls'));
 var open=d.hidden;bs.forEach(function(o){if(o!==b&&o.getAttribute('aria-expanded')==='true')shut(o);});
 if(!open){shut(b);return;}d.hidden=false;b.setAttribute('aria-expanded','true');b.textContent='세부 닫기 ▴';
 draw(d);b.closest('.rw').scrollIntoView({behavior:'smooth',block:'nearest'});});});
function go(){draw(document);var h=location.hash.slice(1),b=h&&document.querySelector('.w .dt[aria-controls="'+h+'"]');if(b&&b.getAttribute('aria-expanded')!=='true')b.click();}if(window.Chart)go();else window.addEventListener('load',go);
})();</script>"""


def cards_html(ps: list[dict], reads: Optional[dict] = None) -> str:
    """진단 요약 = 판마다 카드 (사용자 12/08: 정책 선택 진단 카드처럼 제목 + 굵은 한 줄, '세부 확인'을 누르면 그 판이 열림)."""
    rd = (reads or {}).get("short") or (reads or {}).get("reads", {})   # 사용자 12/09: 카드에는 요약 (원문은 마우스를 올리면)
    full = (reads or {}).get("reads", {})
    cs = []
    for p in ps:
        s = p.get("요약")
        if not s:
            continue
        n = p["번호"]
        ai = (f'<div class="ln" title="{_e(full.get(n, rd[n])[0])}"><b>AI 해석</b> {_e(rd[n][0])}</div>'
              f'<div class="ln" title="{_e(full.get(n, rd[n])[1])}"><b>대응</b> {_e(rd[n][1])}</div>'
              if n in rd else f'<div class="ln" title="{_e(s["글"])}">분석 결과: {_e(s["글"])}</div>')   # 사용자 12/09: 해석·대응 줄 나눔, 각 최대 2줄
        cs.append(f'<div class="cd{" red" if n in KEY_PANELS or "G-01" in s.get("굵게", "") else ""}"><h4><span>{n} {html.escape(p["제목"])}</span>'
                  f'<span class="pill {GRADE_CLS.get(s["등급"], "ho")}">{html.escape(s["등급"])}</span></h4>'
                  f'<div class="big">{_e(s.get("굵게") or s["글"])}</div><div class="nt">{ai}</div>'
                  f'<button type="button" class="dt" aria-expanded="false" aria-controls="dp-{n}">세부 확인 ▾</button></div>')
    return (f'<div class="sec">진단 요약</div><div class="q">판마다 분석 결과(굵은 줄)와 AI 해석·대응. 확정은 근거가 확실한 것, 가설·판단 보류는 더 확인이 필요한 것 · '
            f'\'세부 확인\'을 누르면 그 판의 표·그래프가 열림</div><div class="cards">{"".join(cs)}</div>')   # 사용자 12/09: 원칙·작성 AI 줄 뺌


GROUPS = (("확정", "확정 — 지급 기준에 바로 쓰는 근거", "ok"), ("가설", "가설 — 정책에 반영하되 다시 확인", "hy"),
          ("판단 보류", "판단 보류 — 자료만으로는 결론 못 냄 · 세부를 보고 직접 판단", "ho"))


def _why(p: dict) -> str:
    """판단 보류 이유 = 요약 카드의 확실성 글 (우연 확률·범위 등, 진단 결과 그대로)."""
    code = p["요약"].get("코드")
    return next((e.get("확실성", "") for e in p["근거"] if e.get("코드") == code), "")


def detail_html(p: dict, charts: Optional[list], read: Optional[tuple]) -> str:
    """세부 확인 (사용자 12/10): 묻는 것 → 그래프 2개 → AI 해석·대응 → 핵심 → 표·근거는 접음. 결론 줄 바로 아래 펼침."""
    key = p.get("강조", p["번호"] in KEY_PANELS)
    out = [f'<div class="pn{" key" if key else ""}"><div class="q"><b>묻는 것</b> {html.escape(p["답하는질문"])}</div>']
    if charts:
        out.append(chart_grid(charts, f"dc-{p['번호']}"))
    if read:
        out.append(f'<div class="rd"><b>AI 해석</b> {_e(read[0])}<br><b>대응</b> {_e(read[1])}</div>')
    out.append('<ul class="k">' + "".join(f"<li>{_e(k)}</li>" for k in p["핵심"]) + "</ul>")
    ts = [t for t in ("표", "표2", "표3") if p.get(t)]
    if ts:
        out.append(f'<details class="fx"><summary>표 {len(ts)}개 보기 ▸</summary>'
                   + "".join(_table(p[t], "28%" if t == "표" else "40%", mark_g01=(t == "표")) for t in ts) + "</details>")
    pills = "".join(f'<li><span class="pill {GRADE_CLS.get(e["등급"], "ho")}">{html.escape(e["등급"])}</span> {html.escape(e.get("질문", ""))}'
                    f' <span class="rs">({_e(e.get("확실성", ""))})</span></li>' for e in p["근거"])
    out.append(f'<details class="fx"><summary>근거 {len(p["근거"])}개 · 주의 {len(p["주의"])}개 ▸</summary><ul class="k sm">{pills}</ul>'
               f'<div class="wn">{" · ".join(_e(w) for w in p["주의"])}</div></details></div>')
    return "".join(out)


def list_html(ps: list[dict], reads: Optional[dict] = None, link: str = "/policy/criteria") -> str:
    """채널 진단 목록 (사용자 12/10): 확정 → 가설 → 판단 보류 순, 판마다 결론 한 줄 + 세부 확인(바로 아래 펼침, 한 번에 하나).
    판단 보류도 접지 않음 — 사람이 세부를 보고 직접 판단할 수 있게."""
    from . import diag_charts
    det = diag_charts.by_panel(ps)
    rd = (reads or {}).get("short") or (reads or {}).get("reads", {})
    full = (reads or {}).get("reads", {})
    g_of = lambda p: p["요약"]["등급"] if p["요약"]["등급"] in ("확정", "가설") else "판단 보류"   # noqa: E731
    cnt = {g: sum(1 for p in ps if p.get("요약") and g_of(p) == g) for g, _, _ in GROUPS}
    head = ('<div class="sec">진단 요약</div><div class="gh">'
            + "".join(f'<span class="pill {c}">{g} {cnt[g]}</span>' for g, _, c in GROUPS)
            + (f'<a class="go" href="{link}">이 진단으로 지급 기준안 보기 →</a>' if link else "") + "</div>")
    secs = []
    for g, title, c in GROUPS:
        rows = [p for p in ps if p.get("요약") and g_of(p) == g]
        if not rows:
            continue
        secs.append(f'<div class="gs">{html.escape(title)} <span class="pill {c}">{len(rows)}</span></div>')
        for p in rows:
            n, s = p["번호"], p["요약"]
            r = rd.get(n)
            fr = full.get(n, r)
            if g == "확정":
                line = f'<b>→ 지급 기준</b> {_e(r[1])}' if r else _e(s["글"])
            elif g == "가설":
                line = (f'{_e(r[0])} <b>→</b> {_e(r[1])}' if r else _e(s["글"]))
            else:
                why = _why(p)
                line = " · ".join(([f'<b>왜 보류</b> {_e(why)}'] if why else []) + [_e(r[1]) if r else _e(s["글"])])
            tip = html.escape(" / ".join(fr)) if fr else _e(s["글"])
            secs.append(f'<div class="rw g-{c}"><div><span class="tt">{n} {html.escape(p["제목"])}</span><div class="big">{_e(s.get("굵게") or s["글"])}</div></div>'
                        f'<button type="button" class="dt" aria-expanded="false" aria-controls="dp-{n}">세부 확인 ▾</button>'
                        f'<div class="nt" title="{tip}">{line}</div></div>'
                        f'<div class="pd" id="dp-{n}" hidden>{detail_html(p, det.get(n), full.get(n))}</div>')
    return head + "".join(secs)


def body(ps: list[dict], interp: Optional[dict] = None, reads: Optional[dict] = None) -> str:
    if not interp and any(p.get("요약") for p in ps):      # 채널 진단 (12/10): 결론 목록 → (누르면 바로 아래) 세부
        return (f'<style>{CSS}</style><h2 class="sr-only" style="position:absolute;left:-9999px">대리점 채널 진단 화면: 결론 {len(ps)}개</h2>'
                f'<div class="w">{list_html(ps, reads)}</div><script src="{CHART_JS}"></script>{DRAW}')
    top = memo_html(interp) if interp else ""
    return (f'<style>{CSS}</style><h2 class="sr-only" style="position:absolute;left:-9999px">대리점 채널 진단 화면: 주제별 판 {len(ps)}개</h2>'
            f'<div class="w">{top}{"".join(panel_html(p) for p in ps)}</div>')


def embed(ps: list[dict], interp: Optional[dict] = None, reads: Optional[dict] = None) -> str:
    """앱 화면 안에 끼우는 조각: 색 변수를 .w 안에만 두어 앱 스타일과 안 섞임."""
    scoped = ROOT.replace(":root", ".w").replace("body{", ".w-unused{")
    return f"<style>{scoped}.w{{max-width:none;width:100%;margin:0}}</style>" + body(ps, interp, reads)   # 12/10: 앱 칸(flex) 안에서 가운데로 쪼그라들지 않게


def page(ps: list[dict], title: str = "대리점 채널 진단", interp: Optional[dict] = None, reads: Optional[dict] = None) -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{html.escape(title)}</title><style>{ROOT}</style></head><body>{body(ps, interp, reads)}</body></html>")


if __name__ == "__main__":  # pragma: no cover
    import sys
    from . import diag_panels
    path = sys.argv[1] if len(sys.argv) > 1 else "diag_screen.html"
    open(path, "w", encoding="utf-8").write(page(diag_panels.panels()))
    print("→", path)
