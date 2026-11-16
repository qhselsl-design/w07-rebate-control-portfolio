"""W07 판정 리포트 (11/19 리뷰용).

사용 예:
    python run_report.py                       # 원본 기준 판정 결과
    python run_report.py --scenario s2         # S2 변경 사례(D-037 계좌 정정) 전후 비교 — R9로 D-037 보류
    python run_report.py --scenario s2 --cleared D-037   # 소명 확인 후: D-037이 그룹에서 빠짐
    python run_report.py --basis current       # 판정 기준 시점을 '현재 마스터'로 바꿔 비교
    python run_report.py --out output/report.md
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

from w07 import engine
from w07.loader import load_mock_agency_versions, load_mock_events, load_original

APP_DIR = Path(__file__).resolve().parent
MOCK_S2 = APP_DIR / "data" / "mock" / "s2_master_change.csv"


def won(n: int) -> str:
    return f"{n:,}원"


def section_groups(res, out):
    last = max(res.groups_by_period)
    out.append(f"## 1. 관련자 그룹 (판정 기준: {res.basis}, 표시 기간: {last})\n")
    groups = res.groups_by_period[last]
    if not groups:
        out.append("- 관련자 그룹 없음\n")
    for g in groups:
        out.append(f"- **{g.group_id}** = {', '.join(g.members)}")
        for l in g.links:
            if l.matched == (engine.R9_LINK_LABEL,):
                out.append(f"  - {l.a} ↔ {l.b}: 식별정보 변경으로 일치는 줄었지만 소명 전까지 연결 유지 (R9)")
            else:
                out.append(f"  - {l.a} ↔ {l.b}: {' + '.join(l.matched)} 일치 → 연결")
    near = res.near_misses_by_period[last]
    if near:
        out.append("\n식별정보 1개만 일치해 연결하지 않은 쌍:")
        for n in near:
            out.append(f"  - {n.a} ↔ {n.b}: {' + '.join(n.matched)}만 일치")
    out.append("")


def section_evidence(res, out):
    last = max(res.evidence_by_period)
    ev = res.evidence_by_period[last]
    out.append("## 2. 입금 계좌 공유 정황 (보조 근거, 소명 대상)\n")
    if not ev:
        out.append("- 없음\n")
    for e in ev:
        out.append(f"- {e.deposit_id} {e.deposit_date} {e.payer_agency} 입금 {won(e.amount)}: "
                   f"계좌 {e.account} = {', '.join(e.account_owners)}의 정산계좌")
    out.append("")


def section_group_sums(res, out):
    out.append("## 3. 그룹 월별 합산과 승인권한\n")
    rows = defaultdict(list)
    for c in res.claims:
        if c.group_id:
            rows[(c.period_ym, c.group_id)].append(c)
    out.append("| 월 | 그룹 | 구성원별 금액 | 합계 | 필요 승인권자 | 원본 처리 |")
    out.append("|---|---|---|---:|---|---|")
    for (p, gid), cs in sorted(rows.items()):
        detail = ", ".join(f"{c.agency_id} {c.amount:,}" for c in cs)
        status = ", ".join(sorted({f"{c.status}({c.original_approver or '-'})" for c in cs}))
        out.append(f"| {p} | {gid} | {detail} | {cs[0].group_sum:,} | {cs[0].required_approver} | {status} |")
    out.append("")


def section_gaps(res, out):
    gaps = [c for c in res.claims if c.authority_gap]
    out.append("## 4. 권한 미달 승인 (이미 승인·지급, 사후검토 대상)\n")
    out.append(f"- {len(gaps)}건, 합계 {won(sum(c.amount for c in gaps))}")
    for p in sorted({c.period_ym for c in gaps}):
        ps = [c for c in gaps if c.period_ym == p]
        out.append(f"  - {p}: {', '.join(c.rebate_id + '(' + c.agency_id + ')' for c in ps)}")
    out.append("")


def section_pending(res, out):
    pending = [c for c in res.claims if c.status == "미지급"]
    out.append("## 5. 미지급 건 승인권자 판정 (지급 전 통제 대상)\n")
    by = defaultdict(list)
    for c in pending:
        by[c.required_approver].append(c)
    for who in (engine.APPROVER_LOW, engine.APPROVER_HIGH):
        cs = by.get(who, [])
        out.append(f"- {who}: {len(cs)}건, {won(sum(c.amount for c in cs))}")
        if who == engine.APPROVER_HIGH:
            for c in cs:
                out.append(f"  - {c.rebate_id} {c.agency_id} {won(c.amount)} (그룹 {c.group_id} 합산 {won(c.group_sum)}) "
                           f"[{', '.join(c.flags)}]")
    out.append("")


def section_ar(res, ds, out):
    last = max(res.groups_by_period)
    out.append(f"## 6. 그룹 채권 현황 (R7 확장, 원본 aging 기준일 {engine.AS_OF})\n")
    for g in res.groups_by_period[last]:
        ars = [a for a in ds.receivables if a.agency_id in g.members]
        over = [a for a in ars if a.aging_days > engine.OVERDUE_DAYS]
        out.append(f"- {g.group_id}: 미수 {len(ars)}건 {won(sum(a.outstanding for a in ars))}, "
                   f"90일 초과 {len(over)}건 {won(sum(a.outstanding for a in over))}")
    out.append("")


def section_diff(before, after, out, title):
    changes = engine.diff(before, after)
    out.append(f"## {title}\n")
    if not changes:
        out.append("- 판정 변화 없음 (기존 결론 유지)\n")
        return
    out.append("| 건 | 대리점 | 월 | 상태 | 바뀐 항목 | 후속 조치 |")
    out.append("|---|---|---|---|---|---|")
    for ch in changes:
        parts = []
        for f, (b, a) in ch["changes"].items():
            fmt = (lambda v: ", ".join(v)) if isinstance(b, tuple) else (lambda v: f"{v:,}" if isinstance(v, int) else str(v))
            parts.append(f"{f}: {fmt(b)} → {fmt(a)}")
        out.append(f"| {ch['rebate_id']} | {ch['agency_id']} | {ch['period_ym']} | {ch['status']} | "
                   f"{'<br>'.join(parts)} | {', '.join(ch['actions'])} |")
    out.append("")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="W07 관련자·장려금 판정 리포트")
    ap.add_argument("--data", type=Path, help="04_원본데이터 폴더 경로 (생략 시 자동 탐색)")
    ap.add_argument("--basis", choices=[engine.BASIS_PERIOD_END, engine.BASIS_CURRENT], default=engine.BASIS_PERIOD_END)
    ap.add_argument("--scenario", choices=["s2"], help="s2: D-037 정산계좌 정정(모의) 반영 전후 비교")
    ap.add_argument("--cleared", default="", help="정보 변경 소명이 확인된 대리점 ID (쉼표 구분, 예: D-037) → R9 보류 해제")
    ap.add_argument("--sum-by", choices=[engine.SUM_BY_PERIOD, engine.SUM_BY_PAYMENT], default=engine.SUM_BY_PERIOD,
                    help="합산 월 기준: period(귀속월, 기본) / payment(지급월)")
    ap.add_argument("--out", type=Path, help="결과를 UTF-8 마크다운 파일로 저장")
    args = ap.parse_args(argv)
    cleared = [c.strip() for c in args.cleared.split(",") if c.strip()]

    ds = load_original(args.data)
    res = engine.evaluate(ds, basis=args.basis, sum_by=args.sum_by)

    out = ["# W07 관련자·판매장려금 판정 리포트", "",
           f"- 데이터: 원본 장려금 {len(ds.rebates)}건, 대리점 {len({a.agency_id for a in ds.agencies})}곳, "
           f"입금 {len(ds.deposits)}건, 대리점 채권 {len(ds.receivables)}건",
           f"- 규칙: 식별정보 2개 이상 일치·전이 연결, 그룹 월 합산 {won(engine.THRESHOLD_KRW)} 초과 시 {engine.APPROVER_HIGH}",
           ""]
    section_groups(res, out)
    section_evidence(res, out)
    section_group_sums(res, out)
    section_gaps(res, out)
    section_pending(res, out)
    section_ar(res, ds, out)

    if args.scenario == "s2":
        mock = load_mock_agency_versions(MOCK_S2)
        ev = load_mock_events(MOCK_S2)[0]
        after = engine.evaluate(ds, basis=args.basis, extra_agency_versions=mock, cleared=cleared, sum_by=args.sum_by)
        out.append("---\n")
        out.append(f"# S2 변경 사례: {mock[0].agency_id} 정산계좌 정정 [{ev.source}]\n")
        out.append(f"- 사건 {ev.event_id} ({ev.event_type}): 발생일 {ev.occurred_at} / 접수일 {ev.received_at} / "
                   f"적용일 {ev.effective_from}")
        out.append(f"- 원본 연결: {ev.original_ref}")
        out.append(f"- 생성 이유: {ev.reason}")
        out.append(f"- 소명 확인(R9 해제): {', '.join(cleared) if cleared else '없음 → 정보 변경 건은 보류'}\n")
        section_groups(after, out)
        section_evidence(after, out)
        section_diff(res, after, out, "7. 변경 전후 판정 차이")

    text = "\n".join(out)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"저장: {args.out}")
    else:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
