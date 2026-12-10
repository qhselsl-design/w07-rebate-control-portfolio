"""장려금 적재 · 판정 화면 (11/25, 시연 영상 1번 화면을 실제 화면으로).

판단은 하지 않는다. 이미 돌아간 규칙 판정(claim_eval)과 AI 확인할 점(ai_finding)을 모아 한 화면에 보여 줄 뿐이다.
"""
from __future__ import annotations

import json
from html import escape

from .ui import risk_chip

PERIOD = "2026-06"
SRC_FILES = ["sales_rebate_payment_cv.csv", "m_agency_cv.csv", "fin_ar_aging_cv.csv"]
LVL = {1: ("확인 표시", "#C2700A"), 2: ("건별 조건", "#C2410C"), 3: ("건별 보류", "#B91C1C")}

CSS = """<style>
.ik-step{display:flex;gap:14px;align-items:center;justify-content:flex-end;color:#2563EB;font-size:15px}
.ik-step b{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;background:#2563EB;color:#fff;font-size:13px;margin-right:6px}
.ik-step i{display:inline-block;width:22px;height:2px;background:#D1D5DB}
.ik-crumb{color:#6B7280;font-size:14px}.ik-title{font-size:30px;font-weight:800;margin:0 0 6px}
.ik-files{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.ik-file{background:#F3F6FA;border:1px solid #E3E7EE;border-radius:8px;padding:6px 12px;font-size:14px}
.ik-file::before{content:"✓ ";color:#16A34A;font-weight:700}
.ik-tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.ik-tile{border:1px solid #E3E7EE;border-top:6px solid var(--c);border-radius:10px;padding:14px 18px;background:#FBFCFE}
.ik-tile .l{color:#6B7280;font-size:14px}.ik-tile .n{font-size:34px;font-weight:800;color:var(--c);line-height:1.3}
.ik-tile .a{font-size:15px}.ik-tile .s{color:#6B7280;font-size:13px;margin-top:4px}
.ik-tbl{width:100%;border-collapse:collapse;font-size:15px}
.ik-tbl th{background:#EEF1F6;text-align:left;padding:10px 12px;font-size:14px}
.ik-tbl td{padding:10px 12px;border-bottom:1px solid #E3E7EE;vertical-align:middle}
.ik-tbl td.amt{text-align:right;font-variant-numeric:tabular-nums}
.ik-tbl tr.rel td:first-child{border-left:4px solid #9D174D}
.ik-tag{display:inline-block;border-radius:6px;padding:1px 8px;font-size:12px;font-weight:700;margin-right:6px;border:1px solid}
.ik-sub{color:#6B7280;font-size:14px}.ik-code{color:#9CA3AF;font-size:12px;margin-left:6px}
.ik-dot{color:#2563EB;margin-right:4px}
.ik-legend{color:#6B7280;font-size:13px;margin-top:8px}
</style>"""


def _won(n: int) -> str:
    return f"{n:,}원"


def heat(v: int) -> str:
    """금액 칸 색: 130만 이상 빨강 · 95~130만 노랑 · 95만 미만 초록, 같은 색 안에서는 클수록 진하게."""
    if v >= 1_300_000:
        a, rgb = min(0.75, 0.3 + (v - 1_300_000) / 4_000_000), "220,38,38"
    elif v >= 950_000:
        a, rgb = 0.18 + (v - 950_000) / 350_000 * 0.3, "245,180,40"
    else:
        a, rgb = 0.12 + max(0, v - 550_000) / 400_000 * 0.35, "34,160,90"
    return f"background:rgba({rgb},{a:.2f})"


def load(s, names: dict) -> dict:
    """화면에 필요한 값을 모은다 (판정·AI는 이미 저장된 결과를 읽기만)."""
    claims = s.q("SELECT * FROM claim WHERE period_ym=? ORDER BY rebate_id", (PERIOD,))
    # 12/10 홈·건별 화면과 같은 기준: 작업마다 마지막 AI 기록, 정산 지표·부정 진단 신호와 겹치는 점은 뺌 (item_view.brief_points)
    from . import item_view
    findings = {}
    for r in s.q("SELECT f.findings_json FROM ai_finding f JOIN work_item w ON w.work_id=f.work_id "
                 "WHERE w.title LIKE ? AND f.findings_json IS NOT NULL AND f.status IN ('AI', '저장한 답') AND f.finding_id = "
                 "(SELECT MAX(g.finding_id) FROM ai_finding g WHERE g.work_id=f.work_id) ORDER BY f.finding_id", (f"%{PERIOD}%",)):
        for f in item_view.brief_points(json.loads(r["findings_json"] or "[]")):
            findings.setdefault(f.get("agency"), f)
    rows = []
    for c in claims:
        e = s.claim_eval(c["rebate_id"])
        flags = {x.strip() for x in (e["flags"] or "").split(",") if x.strip()}
        rel = "관련자그룹" in flags
        ovd = "채권협의필요" in flags
        rows.append(dict(rid=c["rebate_id"], ag=c["agency_id"], name=names.get(c["agency_id"], c["agency_id"]),
                         amt=c["amount"], gsum=e["group_sum"], rel=rel, ovd=ovd, overdue=e["overdue_ar"], other=bool(flags - {"채권협의필요"}),
                         deposit="입금계좌공유정황" in flags, ai=findings.get(c["agency_id"])))
    normal = [r for r in rows if not r["other"]]  # 12/07 B+: 장기 연체 신호만 있으면 정상 묶음 (workflow와 같게)
    run = s.one("SELECT * FROM eval_run ORDER BY run_id LIMIT 1")
    from . import home_view
    works = sum(1 for w in s.q("SELECT kind FROM work_item") if w["kind"] in home_view.ROUTE_KINDS)  # 12/10 홈 '결재·작업 N건'과 같은 기준
    return dict(rows=rows, normal=normal, run=run, works=works)


def order(rows):
    """이야기 순서: 관련자 → 장기 연체 90일 초과(AI 있음 먼저) → 정상 중 AI → 나머지, 같은 묶음 안에서는 금액 큰 순."""
    def key(r):
        grp = 0 if r["rel"] else 1 if r["ovd"] else 2 if r["ai"] else 3
        return (grp, 0 if r["ai"] else 1, -r["amt"])
    return sorted(rows, key=key)


def tiles_html(d) -> str:
    rows, normal = d["rows"], d["normal"]
    exc = [r for r in rows if r not in normal]
    rel, ovd = sum(r["rel"] for r in rows), sum(r["ovd"] and not r["rel"] for r in rows)
    ai_n = sum(1 for r in normal if r["ai"])
    t = [("#4B5563", "6월 장려금", f"{len(rows)}건", _won(sum(r['amt'] for r in rows)), "원본 적재 완료"),
         ("#16A34A", "정상 → 묶음 승인", f"{len(normal)}건", _won(sum(r['amt'] for r in normal)),
          "결재자 영업지원팀" + (f"<br>장기 연체 {ovd}건 포함 · 30일 초과분은 이체 때 보류" if ovd else "")),
         ("#DC2626", "예외 → 건별 처리", f"{len(exc)}건", _won(sum(r['amt'] for r in exc)),
          f"관련자 {rel}건 → 영업임원"),
         ("#EA8A0C", "AI 확인할 점", f"{ai_n}건", f"정상 {len(normal)}건 중", "규칙이 못 잡은 위험")]
    return '<div class="ik-tiles">' + "".join(
        f'<div class="ik-tile" style="--c:{c}"><div class="l">{l}</div><div class="n">{n}</div>'
        f'<div class="a">{a}</div><div class="s">{s_}</div></div>' for c, l, n, a, s_ in t) + "</div>"


def table_html(rows) -> str:
    out = ['<table class="ik-tbl"><tr><th>대리점</th><th style="text-align:right">금액</th><th>규칙 판정</th><th>AI 확인할 점</th></tr>']
    for r in rows:
        if r["rel"]:
            rule = '<span class="ik-tag" style="color:#9D174D;border-color:#F4C2DC;background:#FDF2F8">관련자</span>' \
                   f'<span class="ik-sub">합산 {r["gsum"]:,}원</span>'
        elif r["ovd"]:
            rule = '<span class="ik-tag" style="color:#1D4ED8;border-color:#BFD3FB;background:#EEF4FF">장기 연체 90일+</span>' \
                   f'<span class="ik-sub">{r["overdue"]:,}원</span>'
        else:
            rule = '<span class="ik-tag" style="color:#4B5563;border-color:#E3E7EE;background:#F3F5F9">표시 없음</span>'
        if r["deposit"]:
            rule += '<span class="ik-tag" style="color:#0F7C80;border-color:#9ED9CB;background:#ECFDF8">입금 계좌</span>'
        ai = '<span class="ik-sub">—</span>'
        dot = ""
        if r["ai"]:
            _lv, col = LVL.get(r["ai"].get("limit") or 1, LVL[1])
            ai = risk_chip(r["ai"].get("kind"), detail=False) + f' <span style="color:{col}">{escape(r["ai"].get("point", ""))}</span>'
            dot = '<span class="ik-dot">●</span>' if r["ai"].get("kind") == "관계 위험" else ""
        color_amt = r["gsum"] if r["rel"] else r["amt"]
        out.append(f'<tr class="{"rel" if r["rel"] else ""}"><td>{dot}{escape(r["name"])}<span class="ik-code">{r["ag"].replace("-", "‑")}</span></td>'
                   f'<td class="amt" style="{heat(color_amt)}">{r["amt"]:,}</td><td>{rule}</td><td>{ai}</td></tr>')
    out.append("</table>")
    out.append('<div class="ik-legend">금액 색: 130만↑ 빨강 · 95~130만 노랑 · 95만↓ 초록 (관련자는 합산 기준) · '
               'AI 글자색: <span style="color:#C2700A">확인 표시</span> · <span style="color:#C2410C">건별 조건</span> · '
               '<span style="color:#B91C1C">건별 보류</span> · ● 관계 위험 · 분류 ' + risk_chip("시점 위험", False) + ' 돈을 받을 수 있나 ' + risk_chip("관계 위험", False) + ' 지급해도 되는 상대·금액인가</div>')
    return "".join(out)


def render(st, s, names: dict, on_next) -> None:
    d = load(s, names)
    st.markdown(CSS, unsafe_allow_html=True)
    c1, c2 = st.columns([3, 2])
    c1.markdown(f'<div class="ik-crumb">장려금 적재 › 2026년 6월분</div><div class="ik-title">6월 장려금 적재 · 판정</div>',
                unsafe_allow_html=True)
    c2.markdown('<div class="ik-step"><span><b>✓</b>파일 적재</span><i></i><span><b>✓</b>규칙 판정</span><i></i>'
                '<span><b>✓</b>결재 생성</span></div>', unsafe_allow_html=True)

    with st.container(border=True):
        a, b = st.columns([4, 1])
        a.markdown("**파일 적재** <span class='ik-sub'>· 원본 Corevia 영업 데이터 (읽기만)</span>", unsafe_allow_html=True)
        a.markdown('<div class="ik-files">' + "".join(f'<span class="ik-file">{f}</span>' for f in SRC_FILES) + "</div>",
                   unsafe_allow_html=True)
        run = d["run"]
        b.markdown(f"<div class='ik-sub' style='text-align:right'>{len(d['rows'])}건 적재<br>"
                   f"규칙 판정 {run['biz_date'][5:]} · {run['run_id']}</div>", unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("**판정 요약** <span class='ik-sub'>· 귀속월 2026-06</span>", unsafe_allow_html=True)
        st.markdown(tiles_html(d), unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("**판정 결과**", unsafe_allow_html=True)
        rows = order(d["rows"])
        normal = d["normal"]
        opts = {f"전체 {len(rows)}": rows,
                f"예외 {len(rows) - len(normal)}": [r for r in rows if r not in normal],
                f"정상 {len(normal)}": [r for r in rows if r in normal],
                f"AI 확인 {sum(1 for r in rows if r['ai'])}": [r for r in rows if r["ai"]]}
        f1, f2 = st.columns([3, 1])
        pick = f1.segmented_control("보기", list(opts), default=list(opts)[0], key="ik-filter", label_visibility="collapsed")
        q = f2.text_input("대리점 검색", key="ik-q", placeholder="대리점 검색", label_visibility="collapsed")
        shown = [r for r in opts.get(pick or list(opts)[0]) if not q or q in r["name"] or q in r["ag"]]
        st.markdown(table_html(shown), unsafe_allow_html=True)

    with st.container(border=True):
        a, b = st.columns([3, 1])
        ai_n = sum(1 for r in d["normal"] if r["ai"])
        a.markdown(f"<div class='ik-sub' style='padding-top:8px'><b style='color:#1E3A8A'>시스템</b> {d['run']['biz_date'][5:]} "
                   f"규칙 판정 {len(d['rows'])}건 · <b style='color:#0F7C80'>AI</b> 확인할 점 {ai_n}건 · "
                   f"결재·작업 {d['works']}건 생성됨</div>", unsafe_allow_html=True)
        if b.button("결재 생성 결과 보기 →", type="primary", width="stretch", key="ik-next"):
            on_next()
