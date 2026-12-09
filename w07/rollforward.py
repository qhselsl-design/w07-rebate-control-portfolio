"""거래처별 월 장려금·채권 증감표 (기초 · 증가 · 감소 · 기말) — 11/29.

판단은 하지 않는다. 원본(장려금·매출채권·입금)을 월별로 더하고 빼서 보여 주고, 표 합계가 원장과 맞는지 대사한다.
- 거래처 단위: 관련자 그룹은 한 줄(현재 판정 기준 구성원), 나머지는 대리점 한 줄. 그룹은 구성원 줄을 함께 낸다.
- 장려금: 증가 = 그 달 귀속 장려금 / 감소 = 지급(지급일 기준) + 반려(원본 결재 회차 = 귀속 다음 달에 반영, [가정])
          기말 = 미지급.
- 11/30 7월 이후(시연 중 생긴 일): 6월 기말(채권은 원장 잔액)에서 이어서 — 장려금 감소 = 은행 회신 성공(송금) + 상계 + 반려,
  채권 감소 = 시연 입금(날짜 있음) + 상계. 회수 시점이 모두 알려져 있어 상한 = 하한. 업무일이 속한 달까지 보인다.
- 채권: 증가 = 그 달 청구 / 감소(날짜 있음) = 입금 기록이 연결된 회수(입금일 기준, 채권별 회수액을 넘는 입금은 뺌)
        회수(시점 미상) = 채권별 회수액(청구 − 잔액) 중 입금 기록이 없는 부분(X5)과, 입금일이 청구일보다 앞선 입금(X4)
        그래서 1~5월 기말은 범위로만 낸다: 상한 = 날짜 있는 회수만 뺀 값, 하한 = 그 달까지 청구분의 시점 미상 회수도 모두 뺀 값.
        6월(원본 잔액 기준일 7/1 직전)은 하한 = 원장 잔액으로 맞는다.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

MONTHS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
SHOW_FIRST = 10  # 거래처 증감표: 처음엔 정렬 순서대로 이만큼만 · 나머지는 '더보기' (12/09)
COLS = ["장려금 기초", "장려금 증가", "장려금 감소(지급)", "장려금 감소(상계)", "장려금 감소(반려)", "장려금 기말",
        "채권 기초(상한)", "채권 증가(청구)", "채권 감소(날짜 있음)", "채권 감소(상계)", "채권 기말(상한)", "회수(시점 미상) 누계",
        "채권 기말(하한)"]
_LIVE: dict = {}  # 11/30 시연 중 생긴 일 (app이 실행마다 set_live로 넣음). 비어 있으면 원본 1~6월만


def set_live(s) -> None:
    """저장소에서 7월 이후 일을 모은다: 지급(송금·상계), 반려, 시연 입금. 판단 없이 기록된 사실만."""
    from . import session
    ds = session.dataset()
    ar_agency = {a.ar_id: a.agency_id for a in ds.receivables}
    pays, rejects, deps = [], [], []
    for r in s.q("SELECT p.amount sent, p.biz_date, c.agency_id, c.amount FROM payment p JOIN claim c ON c.rebate_id=p.rebate_id "
                 "WHERE p.result='성공'"):
        # 12/07 B+: 장려금 − 송금 차이는 상계가 아니라 보류(미지급으로 남음)라 상계 칸은 0. 해제분은 송금에 들어 있음
        pays.append((r["agency_id"], r["biz_date"][:7], int(r["sent"]), 0))
    # 지금 상태가 반려인 장려금만, 반려로 바뀐 마지막 날짜로 (건별 결과 표시·뒤집힌 반려는 세지 않음)
    for r in s.q("SELECT c.rebate_id, MAX(a.biz_date) biz_date, c.agency_id, c.amount FROM claim c JOIN audit_log a "
                 "ON a.target_id=c.rebate_id AND a.target_type='장려금' AND a.action='상태 변경' AND a.after='반려' "
                 "WHERE c.status='반려' AND a.biz_date>=? GROUP BY c.rebate_id", (LIVE_FROM,)):
        rejects.append((r["agency_id"], r["biz_date"][:7], int(r["amount"])))
    for d in s.processor.deposits:
        if d.source != "원본":
            deps.append((ar_agency.get(d.matched_ar_id, d.agency_id), d.deposit_date.isoformat()[:7], int(d.amount)))
    _LIVE.clear()
    _LIVE.update(today=s.processor.today.isoformat(), pays=pays, rejects=rejects, deps=deps)


LIVE_FROM = "2026-07-01"


def months_all() -> list[str]:
    """원본 1~6월 + 업무일이 7월 이후면 그 달까지."""
    out = list(MONTHS)
    if _LIVE.get("today", "") >= LIVE_FROM:
        while out[-1] < _LIVE["today"][:7]:
            out.append(_next(out[-1]))
    return out


def _ym(d: date) -> str:
    return d.strftime("%Y-%m")


def _next(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:])
    return f"{y + (m == 12)}-{1 if m == 12 else m + 1:02d}"


def agency_rows(rebates, receivables, deposits, month: str) -> dict[str, dict]:
    """대리점별 한 달 증감. month는 'YYYY-MM'. 7월 이후는 6월 기말에서 시연 중 생긴 일로 이어서 계산."""
    if month > MONTHS[-1]:
        return _live_rows(rebates, receivables, deposits, month)
    return _orig_rows(rebates, receivables, deposits, month)


def _live_rows(rebates, receivables, deposits, month: str) -> dict[str, dict]:
    base = _orig_rows(rebates, receivables, deposits, MONTHS[-1])
    reb = {a: r["장려금 기말"] for a, r in base.items()}
    ar = {a: r["채권 기말(하한)"] for a, r in base.items()}  # 6월 하한 = 원장 잔액
    m, out = _next(MONTHS[-1]), {}
    while True:
        out = defaultdict(lambda: {c: 0 for c in COLS})
        for a in set(reb) | set(ar):
            out[a]["장려금 기초"], out[a]["채권 기초(상한)"] = reb.get(a, 0), ar.get(a, 0)
        for a, ym, sent, off in _LIVE.get("pays", []):
            if ym == m:
                out[a]["장려금 감소(지급)"] += sent
                out[a]["장려금 감소(상계)"] += off
                out[a]["채권 감소(상계)"] += off
        for a, ym, amt in _LIVE.get("rejects", []):
            if ym == m:
                out[a]["장려금 감소(반려)"] += amt
        for a, ym, amt in _LIVE.get("deps", []):
            if ym == m:
                out[a]["채권 감소(날짜 있음)"] += amt
        for row in out.values():
            row["장려금 기말"] = (row["장려금 기초"] - row["장려금 감소(지급)"] - row["장려금 감소(상계)"]
                              - row["장려금 감소(반려)"])
            row["채권 기말(상한)"] = row["채권 기초(상한)"] - row["채권 감소(날짜 있음)"] - row["채권 감소(상계)"]
            row["채권 기말(하한)"] = row["채권 기말(상한)"]  # 7월 이후 회수는 날짜가 모두 있음
        if m >= month:
            return dict(out)
        reb = {a: r["장려금 기말"] for a, r in out.items()}
        ar = {a: r["채권 기말(하한)"] for a, r in out.items()}
        m = _next(m)


def _orig_rows(rebates, receivables, deposits, month: str) -> dict[str, dict]:
    out: dict[str, dict] = defaultdict(lambda: {c: 0 for c in COLS})
    # ---- 장려금 (미지급 잔액의 증감)
    for r in rebates:
        acc = r.period_ym  # 발생 월
        if r.payment_date:
            dec, kind = _ym(r.payment_date), "장려금 감소(지급)"
        elif r.status == "반려":
            dec, kind = _next(r.period_ym), "장려금 감소(반려)"  # [가정] 결재 회차(귀속 다음 달)에 반영
        else:
            dec, kind = None, None  # 미지급
        row = out[r.agency_id]
        if acc < month and not (dec and dec < month):
            row["장려금 기초"] += r.amount
        if acc == month:
            row["장려금 증가"] += r.amount
        if dec == month:
            row[kind] += r.amount
    # ---- 채권 (날짜 있는 회수만으로 상한, 시점 미상 회수까지 빼면 하한)
    collected = {a.ar_id: a.amount - a.outstanding for a in receivables}
    inv_date = {a.ar_id: a.invoice_date for a in receivables}
    dated = defaultdict(list)  # 채권 → [(입금월, 금액)] (회수액을 넘는 입금은 뺌)
    for d in sorted(deposits, key=lambda d: (d.deposit_date, d.deposit_id)):
        if d.matched_ar_id not in collected:
            continue
        if d.deposit_date < inv_date[d.matched_ar_id]:  # X4 날짜 안 맞는 입금(청구 전 입금)은 날짜를 믿지 않고 시점 미상으로
            continue
        left = collected[d.matched_ar_id] - sum(x for _, x in dated[d.matched_ar_id])
        if left > 0:
            dated[d.matched_ar_id].append((_ym(d.deposit_date), min(d.amount, left)))
    end = month + "-31"
    for a in receivables:
        row = out[a.agency_id]
        inv = _ym(a.invoice_date)
        paid_before = sum(x for m, x in dated[a.ar_id] if m < month)
        paid_now = sum(x for m, x in dated[a.ar_id] if m == month)
        undated = collected[a.ar_id] - sum(x for _, x in dated[a.ar_id])
        if inv < month:
            row["채권 기초(상한)"] += a.amount - paid_before
        if inv == month:
            row["채권 증가(청구)"] += a.amount
        row["채권 감소(날짜 있음)"] += paid_now
        if a.invoice_date.isoformat() <= end:
            row["회수(시점 미상) 누계"] += undated
    for row in out.values():
        row["장려금 기말"] = (row["장려금 기초"] + row["장려금 증가"] - row["장려금 감소(지급)"] - row["장려금 감소(상계)"]
                          - row["장려금 감소(반려)"])
        row["채권 기말(상한)"] = row["채권 기초(상한)"] + row["채권 증가(청구)"] - row["채권 감소(날짜 있음)"] - row["채권 감소(상계)"]
        row["채권 기말(하한)"] = row["채권 기말(상한)"] - row["회수(시점 미상) 누계"]
    return dict(out)


def table(rebates, receivables, deposits, month: str, groups: dict[str, list[str]]) -> list[dict]:
    """거래처 줄 목록. groups: 그룹 ID → 구성원. 그룹은 합계 줄 + 구성원 줄(구성원=True)."""
    per = agency_rows(rebates, receivables, deposits, month)
    in_group = {a: g for g, ms in groups.items() for a in ms}
    rows = []
    for g, ms in sorted(groups.items()):
        tot = {c: sum(per.get(a, {}).get(c, 0) for a in ms) for c in COLS}
        rows.append({"단위": g, "구성원": False, "대리점": ms, **tot})
        rows += [{"단위": a, "구성원": True, "대리점": [a], **per.get(a, {c: 0 for c in COLS})} for a in sorted(ms)]
    for a in sorted(per):
        if a not in in_group:
            rows.append({"단위": a, "구성원": False, "대리점": [a], **per[a]})
    return rows


def tie_out(rows: list[dict], rebates, receivables, month: str) -> list[tuple[str, int, int, bool]]:
    """표 합계 ↔ 원장 대사 (구성원 줄은 빼고 더함). (항목, 표 합계, 원장, 일치)"""
    top = [r for r in rows if not r["구성원"]]
    unpaid = sum(r.amount for r in rebates if r.period_ym <= month and not (
        (r.payment_date and _ym(r.payment_date) <= month) or (r.status == "반려" and _next(r.period_ym) <= month)))
    if month > MONTHS[-1]:  # 11/30 시연 달: 원장은 6월 기준뿐 → 대사 대신 이어짐 확인 (6월 기말 = 이 달 기초 흐름)
        return []
    out = [("장려금 기말 = 미지급 장려금", sum(r["장려금 기말"] for r in top), unpaid)]
    if month == MONTHS[-1]:  # 원본 채권 잔액은 7/1 기준 한 번뿐
        out.append(("채권 기말(하한) = 6/30 채권 잔액 (원장)", sum(r["채권 기말(하한)"] for r in top),
                    sum(a.outstanding for a in receivables)))
    return [(k, a, b, a == b) for k, a, b in out]


# ------------------------------------------------------------------ 화면 (이력 › 거래처 증감표)
REB = [("기초", "장려금 기초"), ("증가", "장려금 증가"), ("감소 지급", "장려금 감소(지급)"), ("감소 상계", "장려금 감소(상계)"),
       ("감소 반려", "장려금 감소(반려)"), ("기말", "장려금 기말")]
AR = [("기초(상한)", "채권 기초(상한)"), ("증가 청구", "채권 증가(청구)"), ("감소 회수", "채권 감소(날짜 있음)"),
      ("감소 상계", "채권 감소(상계)"), ("기말(상한)", "채권 기말(상한)"), ("시점 미상 회수 누계", "회수(시점 미상) 누계"),
      ("기말(하한)", "채권 기말(하한)")]


def _html(rows: list[dict], cols: list[tuple[str, str]], label, title: str, note: str, total: dict, last: str) -> str:
    def num(v):  # 천원 단위 (회계 증감표 관행, 원 단위는 엑셀에)
        return f"{round(v / 1000):,}" if v else '<span style="color:#CBD5E1">-</span>'
    head = "".join(f'<th style="text-align:right">{c}</th>' for c, _ in cols)
    body = ""
    for r in rows:
        sub = r["구성원"]
        style = 'style="background:#F8FAFC"' if sub else ""
        name = (f'<span style="padding-left:14px" class="w-small">└ {label(r)}</span>' if sub else f"<b>{label(r)}</b>")
        body += (f'<tr {style}><td style="min-width:120px">{name}</td>'
                 + "".join(f'<td style="text-align:right;white-space:nowrap{";font-weight:700" if k == last else ""}">{num(r[k])}</td>'
                           for _, k in cols) + "</tr>")
    body += ('<tr style="border-top:2px solid #1E3A8A"><td><b>합계</b></td>'
             + "".join(f'<td style="text-align:right;font-weight:700">{round(total[k] / 1000):,}</td>' for _, k in cols) + "</tr>")
    return (f'<div class="w-card" style="padding:14px 16px"><div class="w-card-hd"><b>{title}</b><span class="w-small">단위: 천원 · {note}</span></div>'
            f'<div style="overflow-x:auto"><table class="v-tbl rf" style="font-size:0.8rem"><tr><th>거래처</th>{head}</tr>{body}</table></div></div>')


def render(st, s, ds, names: dict, glabel) -> None:
    """이력 › 거래처 증감표: 왼쪽 장려금(미지급) · 오른쪽 채권, 같은 거래처 순서로 나란히."""
    import io
    import pandas as pd
    from .ui import page_head, tiles, card
    groups = {}
    for r in s.q("SELECT DISTINCT e.group_id, e.group_members FROM claim c JOIN claim_eval e ON e.rebate_id=c.rebate_id "
                 "AND e.run_id=c.last_run_id WHERE c.period_ym=? AND e.group_id IS NOT NULL", (MONTHS[-1],)):
        groups[r["group_id"]] = [m.strip() for m in r["group_members"].split(",") if m.strip()]
    st.markdown('<style>[data-testid="stMainBlockContainer"]{max-width:1560px}.v-tbl.rf td,.v-tbl.rf th{padding:7px 8px;height:46px}</style>',
                unsafe_allow_html=True)  # 이 화면만 넓게 (두 표를 나란히)
    st.markdown(page_head("이력 › 거래처 증감표", "거래처별 장려금 · 채권 증감",
                          "원본 1~6월 + 7월부터 시연 중 생긴 일(지급·상계·입금) · 관련자 그룹은 한 줄 · 시스템 계산(AI 없음)"),
                unsafe_allow_html=True)
    c = st.columns([1.2, 1.4, 1.4, 2], vertical_alignment="bottom")
    _ms = months_all()
    month = c[0].selectbox("월", _ms, index=len(_ms) - 1, format_func=lambda m: f"{int(m[5:])}월" + (" (시연)" if m > MONTHS[-1] else ""),
                           key="rf-month")
    order = c[1].selectbox("정렬", ["채권 기말 큰 순", "장려금 대비 채권 큰 순", "거래처 순"], key="rf-order")
    members = c[2].toggle("그룹 구성원도 보기", value=False, key="rf-mem")
    nonzero = c[3].toggle("금액 있는 곳만", value=True, key="rf-nz")
    rows = table(ds.rebates, ds.receivables, ds.deposits, month, groups)
    tops = [r for r in rows if not r["구성원"]]
    if nonzero:
        tops = [r for r in tops if any(r[k] for k in COLS)]
    key = {"채권 기말 큰 순": lambda r: -r["채권 기말(하한)"],
           "장려금 대비 채권 큰 순": lambda r: -(r["채권 기말(하한)"] / r["장려금 증가"] if r["장려금 증가"] else 0),
           "거래처 순": lambda r: r["단위"]}[order]
    tops.sort(key=key)
    total = {k: sum(r[k] for r in rows if not r["구성원"]) for k in COLS}
    ties = tie_out(rows, ds.rebates, ds.receivables, month)

    def label(r):
        u = r["단위"]
        return (f'{glabel(u)} <span class="w-small">{u.replace("-", "‑")}</span>' if u in groups else f'{names.get(u, u)} <span class="w-small">{u.replace("-", "‑")}</span>')

    st.markdown(card("요약", f"{int(month[5:])}월 · 거래처 {len(tops)}곳",
                     tiles([("장려금 기말(미지급)", f'{total["장려금 기말"]:,}원', f'증가 {total["장려금 증가"]:,} · 지급 {total["장려금 감소(지급)"]:,}'),
                            (("채권 기말", f'{total["채권 기말(하한)"] / 1e8:.2f}억', "6월 원장 잔액에서 시연 입금·상계를 뺀 값 (한 칸)")
                             if month > MONTHS[-1] else
                             ("채권 기말(하한~상한)", f'{total["채권 기말(하한)"] / 1e8:.2f}~{total["채권 기말(상한)"] / 1e8:.2f}억',
                              "6월은 하한 = 원장 잔액" if month == MONTHS[-1] else "입금 날짜 없는 회수 때문에 범위")),
                            ("시점 미상 회수 누계", f'{total["회수(시점 미상) 누계"] / 1e8:.2f}억', "입금 기록 없음(X5)·청구 전 입금(X4)"),
                            ("원장 대사", ("일치" if all(t[3] for t in ties) else "차이 있음") if ties else "6월 기준",
                             " · ".join(t[0].split(" =")[0] for t in ties) if ties else "시연 달은 6월 원장에서 이어서 계산",
                             ("ok" if all(t[3] for t in ties) else "bad") if ties else "")])),
                unsafe_allow_html=True)
    ar_cols = ([(h_.replace("(하한)", "").replace("(상한)", ""), k_) for h_, k_ in AR if k_ != "채권 기말(상한)"]
               if month > MONTHS[-1] else AR)  # 12/01 7월부터는 상한 = 하한 → 기말 한 칸
    tbl_box = st.container()  # 표 자리 · '더보기'는 그 아래에 두고, 누른 값을 읽은 뒤 표를 채움
    more = len(tops) > SHOW_FIRST and st.toggle(f"더보기 — 나머지 {len(tops) - SHOW_FIRST}곳도 펼치기", value=False, key="rf-more")
    shown = []
    for r in (tops if more else tops[:SHOW_FIRST]):  # 12/09 정렬 순서대로 앞 몇 곳만 · 합계 줄은 전체 그대로
        shown.append(r)
        if members and r["단위"] in groups:
            shown += [x for x in rows if x["구성원"] and x["단위"] in groups[r["단위"]]]
    left, right = tbl_box.columns(2)
    left.markdown(_html(shown, REB, label, "장려금 (미지급 잔액)", "감소 반려는 결재 회차(귀속 다음 달)에 반영 [가정]",
                        total, "장려금 기말"), unsafe_allow_html=True)
    right.markdown(_html(shown, ar_cols, label, "채권 (매출채권 잔액)", "감소 회수 = 입금일 있는 회수만 · 나머지는 시점 미상",
                         total, "채권 기말(하한)"), unsafe_allow_html=True)
    st.markdown("".join(f'<div class="w-small">{"✓" if ok else "✗"} 대사 · {k}: 표 {a:,}원 / 원장 {b:,}원</div>'
                        for k, a, b, ok in ties), unsafe_allow_html=True)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for nm, cols in (("장려금", REB), ("채권", AR)):
            pd.DataFrame([{"거래처": r["단위"], "구분": "구성원" if r["구성원"] else "거래처",
                           **{h: r[k] for h, k in cols}} for r in rows]).to_excel(xw, sheet_name=nm, index=False)
        pd.DataFrame([{"대사": k, "표": a, "원장": b, "일치": ok} for k, a, b, ok in ties]).to_excel(xw, sheet_name="대사", index=False)
    st.download_button("엑셀로 내려받기 (장려금·채권·대사 3장)", buf.getvalue(), file_name=f"거래처증감표_{month}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key="rf-xlsx")


# ------------------------------------------------------------------ 작은 증감표 (결재·채권 검토·사후검토·지급 회차에 붙임)
def monthly(agencies, ds=None) -> list[dict]:
    """대리점(또는 그룹 구성원) 묶음의 1~6월 증감. agencies가 None이면 전체."""
    if ds is None:
        from . import session
        ds = session.dataset()
    want = set(agencies) if agencies is not None else None
    out = []
    for m in months_all():
        per = agency_rows(ds.rebates, ds.receivables, ds.deposits, m)
        rows = [v for a, v in per.items() if want is None or a in want]
        out.append({"월": m, **{c: sum(r[c] for r in rows) for c in COLS}})
    return out


def mini_html(agencies, which=("장려금", "채권"), title: str = "", ds=None, open_: bool = True) -> str:
    """월별(1~6월) 증감 작은 표. which의 순서대로 왼쪽·오른쪽에 나란히. HTML이라 접기 안에도 넣을 수 있다."""
    rows = monthly(agencies, ds)

    def k(v):
        return f"{round(v / 1000):,}" if v else '<span style="color:#CBD5E1">-</span>'

    def tbl(kind):
        if kind == "장려금":
            head = ["월", "기초", "증가(발생)", "감소(지급·상계·반려)", "기말(미지급)"]
            body = "".join(f'<tr><td>{int(r["월"][5:])}월</td><td>{k(r["장려금 기초"])}</td><td>{k(r["장려금 증가"])}</td>'
                           f'<td>{k(r["장려금 감소(지급)"] + r["장려금 감소(상계)"] + r["장려금 감소(반려)"])}</td><td><b>{k(r["장려금 기말"])}</b></td></tr>'
                           for r in rows)
            sub = (f'1~6월 발생 {k(sum(r["장려금 증가"] for r in rows))} · 지급 {k(sum(r["장려금 감소(지급)"] for r in rows))}'
                   f' · 반려 {k(sum(r["장려금 감소(반려)"] for r in rows))}')
        else:
            head = ["월", "기초(상한)", "증가(청구)", "감소(회수·상계)", "기말(상한)", "기말(하한)"]
            body = "".join(f'<tr><td>{int(r["월"][5:])}월</td><td>{k(r["채권 기초(상한)"])}</td><td>{k(r["채권 증가(청구)"])}</td>'
                           f'<td>{k(r["채권 감소(날짜 있음)"] + r["채권 감소(상계)"])}</td>'
                           + (f'<td colspan="2" style="text-align:center"><b>{k(r["채권 기말(하한)"])}</b></td></tr>' if r["월"] > MONTHS[-1]
                              else f'<td>{k(r["채권 기말(상한)"])}</td><td><b>{k(r["채권 기말(하한)"])}</b></td></tr>')
                           for r in rows)  # 12/01 7월부터는 원장에서 이어 계산해 상한 = 하한 → 기말 한 칸
            sub = (f'1~6월 청구 {k(sum(r["채권 증가(청구)"] for r in rows))} · 회수(날짜 있음) {k(sum(r["채권 감소(날짜 있음)"] for r in rows))}'
                   f' · 시점 미상 회수 {k(rows[-1]["회수(시점 미상) 누계"])} · 6월 하한 = 원장')
            if any(r["채권 기말(상한)"] != r["채권 기말(하한)"] for r in rows if r["월"] < MONTHS[-1]):
                body += ('<tr><td colspan="6" style="font-size:.7rem;color:#64748B;padding:3px 8px">1~5월 기말이 범위인 것은 '
                         '입금 날짜가 없는 회수(시점 미상) 때문 · 6월 하한 = 원장 · 7월부터 한 칸</td></tr>')
        th = "".join(f'<th style="text-align:{"left" if i == 0 else "right"}">{h}</th>' for i, h in enumerate(head))
        return (f'<div style="flex:1;min-width:300px"><div class="w-small"><b>{kind}</b> · {sub}</div>'
                f'<table class="v-tbl" style="font-size:0.78rem;margin-top:4px"><tr>{th}</tr>'
                + body.replace("<td>", '<td style="text-align:right;padding:5px 8px">').replace(
                    '<tr><td style="text-align:right;padding:5px 8px">', '<tr><td style="padding:5px 8px">') + '</table></div>')

    span = f"1~{int(rows[-1]['월'][5:])}월"  # 11/30 업무일이 7월 이후면 시연 달까지
    inner = '<div style="display:flex;gap:16px;flex-wrap:wrap;margin-top:6px">' + "".join(tbl(w) for w in which) + "</div>"
    label = (title or ("·".join(which) + " 증감 (1~6월, 천원)")).replace("1~6월", span)
    return (f'<details {"open" if open_ else ""} style="margin:8px 0"><summary><b>{label}</b> '
            f'<span class="w-small">원본 1~6월 + 7월부터 시연 중 생긴 일 · 시스템 계산 · 이력 › 거래처 증감표와 같은 숫자 ▸</span></summary>{inner}</details>')
