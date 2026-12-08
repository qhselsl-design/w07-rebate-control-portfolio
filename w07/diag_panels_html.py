"""진단 판 → 화면 HTML (사용자 12/08: '예상 화면 이런 식으로' — diag_seven_panels_expected_screen.html 모양).

판마다: 제목 + 근거 등급 배지 → 작은 표 → 핵심 1~3줄 → 보조 표/막대 → 흐린 주의 한 줄.
숫자는 모두 diag_panels 결과 그대로 — 이 파일은 모양만 낸다. 금액은 '3.93억'처럼 한 단위로 줄여 쓴다.
"""
from __future__ import annotations

import html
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


def _table(t: Optional[dict], first_w: str = "", mark_g01: bool = True) -> str:
    if not t:
        return ""
    head = "".join(f'<th{f" style={chr(34)}width:{first_w}{chr(34)}" if i == 0 and first_w else ""}>{_e(c)}</th>' for i, c in enumerate(t["열"]))
    rows = []
    for r in t["행"]:
        cls = "g01" if mark_g01 and any(str(c) == "G-01" for c in r[:3]) else ("sum" if "손익이 0" in str(r[0]) else "")
        rows.append(f'<tr class="{cls}">' + "".join(f"<td>{_e(c)}</td>" for c in r) + "</tr>")
    wrap = any(len(str(c)) > 40 for r in t["행"] for c in r)      # 긴 문장 칸이 있으면 줄바꿈 (지급기준 판)
    return f'<div class="tw"><table{" class=" + chr(34) + "wrap" + chr(34) if wrap else ""}><tr>{head}</tr>{"".join(rows)}</table></div>'


def _pct(s: str) -> Optional[float]:
    m = re.search(r"([+\-−]?\d+(?:\.\d+)?)%", str(s))
    return float(m.group(1).replace("−", "-")) if m else None


def _bars(items: list[tuple[str, float, str, bool]], cols: int = 2) -> str:
    mx = max(v for _, v, _, _ in items) or 1
    rows = "".join(f'<div class="br"><span>{html.escape(l)}</span><div class="bar"><i class="{"hot" if hot else ""}" '
                   f'style="width:{v / mx * 100:.0f}%"></i></div><span>{html.escape(t)}</span></div>' for l, v, t, hot in items)
    return f'<div class="bars" style="grid-template-columns:repeat({cols},minmax(0,1fr))">{rows}</div>'


def panel_html(p: dict) -> str:
    pills = "".join(f'<span class="pill {GRADE_CLS.get(e["등급"], "ho")}">{html.escape(e["코드"])} {html.escape(e["등급"])}</span>' for e in p["근거"][:3])
    diag = p.get("종류", "진단") == "진단"               # 판 3·7 특별 모양은 진단 판에만 (지급기준 판은 표만)
    key = p.get("강조", diag and p["번호"] in KEY_PANELS)
    out = [f'<div class="pn{" key" if key else ""}"><div class="hd"><span class="tt">{p["번호"]} {html.escape(p["제목"])}</span>'
           f"<span>{pills}</span></div>", f'<div class="q">{html.escape(p["답하는질문"])}</div>']
    if diag and p["번호"] == 7:                          # 장려율 구간별 곳 수 막대, G-01 구간 강조
        items = [(r[0], int(r[1]), f"{r[1]}곳", "G-01" in r[2]) for r in p["표"]["행"]]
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
        out.append(f'<div class="sub">{html.escape(p["표3"]["열"][2])}</div>' + _bars(items, 1))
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


def body(ps: list[dict], interp: Optional[dict] = None, reads: Optional[dict] = None) -> str:
    top = memo_html(interp) if interp else (summary_html(ps, reads) if any(p.get("요약") for p in ps) else "")
    return (f'<style>{CSS}</style><h2 class="sr-only" style="position:absolute;left:-9999px">대리점 채널 진단 화면: 주제별 판 {len(ps)}개</h2>'
            f'<div class="w">{top}{"".join(panel_html(p) for p in ps)}</div>')


def embed(ps: list[dict], interp: Optional[dict] = None, reads: Optional[dict] = None) -> str:
    """앱 화면 안에 끼우는 조각: 색 변수를 .w 안에만 두어 앱 스타일과 안 섞임."""
    scoped = ROOT.replace(":root", ".w").replace("body{", ".w-unused{")
    return f"<style>{scoped}.w{{max-width:none}}</style>" + body(ps, interp, reads)


def page(ps: list[dict], title: str = "대리점 채널 진단", interp: Optional[dict] = None, reads: Optional[dict] = None) -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{html.escape(title)}</title><style>{ROOT}</style></head><body>{body(ps, interp, reads)}</body></html>")


if __name__ == "__main__":  # pragma: no cover
    import sys
    from . import diag_panels
    path = sys.argv[1] if len(sys.argv) > 1 else "diag_screen.html"
    open(path, "w", encoding="utf-8").write(page(diag_panels.panels()))
    print("→", path)
