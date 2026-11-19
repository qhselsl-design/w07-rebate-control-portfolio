"""W07 데이터 모델 엑셀 생성기.

원본 CSV(읽기 전용)를 읽어, 판정에 필요한 데이터를 시트별 표로 만든다.
- 원본 값은 파란 글씨, 같은 시트 수식은 검정, 다른 시트를 참조하는 수식은 초록
- 합계·판정은 모두 엑셀 수식이라 원본 값을 바꾸면 자동으로 다시 계산된다
- 아직 없는 데이터(사건, 승인요청, 소명작업, 이력)는 빈 입력 양식(노란 칸) + 예시 행(회색 기울임)

사용:
    python tools/build_data_workbook.py --out "../AuroraHoldings_W07데이터모델_20261116_v1.0.xlsx"
같은 이름의 파일이 이미 있으면 덮어쓰지 않고 멈춘다(파일 버전 규칙).
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openpyxl import Workbook  # noqa: E402
from openpyxl.comments import Comment  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from w07 import engine  # noqa: E402
from w07.loader import load_original  # noqa: E402

FONT = "Arial"
F_BLUE = Font(name=FONT, color="0000FF")
F_BLACK = Font(name=FONT, color="000000")
F_GREEN = Font(name=FONT, color="008000")
F_EXAMPLE = Font(name=FONT, italic=True, color="808080")
F_HEAD = Font(name=FONT, bold=True, color="FFFFFF")
F_TITLE = Font(name=FONT, bold=True, size=14)
F_BOLD = Font(name=FONT, bold=True)
F_TEXT = Font(name=FONT)
FILL_HEAD = PatternFill("solid", fgColor="1F3864")
FILL_INPUT = PatternFill("solid", fgColor="FFFF00")
FILL_TOTAL = PatternFill("solid", fgColor="D9E1F2")

KRW = "#,##0;(#,##0);-"
PCT = "0.0%"
DATE = "yyyy-mm-dd"
INT = "0"

# 출처 구분 (A05 표시 규칙)
ORIG, CALC, ASSUME, MOCK, INPUT = "원본", "계산", "가정", "모의", "입력"

DICTIONARY: list[tuple[str, str, str, str, str]] = []  # (시트, 열, 출처, 형식, 설명)


def font_for(value) -> Font:
    if isinstance(value, str) and value.startswith("="):
        return F_GREEN if "!" in value else F_BLACK
    return F_BLUE


def write_table(ws, columns, rows, *, example_rows=(), blank_input_rows=0):
    """columns: (헤더, 폭, 출처, 서식, 설명). 1행 헤더, 2행부터 데이터."""
    for j, (head, width, src, fmt, desc) in enumerate(columns, start=1):
        c = ws.cell(1, j, head)
        c.font, c.fill = F_HEAD, FILL_HEAD
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(j)].width = width
        DICTIONARY.append((ws.title, head, src, fmt or "텍스트", desc))
    ws.row_dimensions[1].height = 34

    r = 2
    for row in rows:
        for j, value in enumerate(row, start=1):
            c = ws.cell(r, j, value)
            c.font = font_for(value)
            if columns[j - 1][3]:
                c.number_format = columns[j - 1][3]
        r += 1
    for row in example_rows:
        for j, value in enumerate(row, start=1):
            c = ws.cell(r, j, value)
            c.font = F_EXAMPLE
            if columns[j - 1][3]:
                c.number_format = columns[j - 1][3]
        r += 1
    for _ in range(blank_input_rows):
        for j in range(1, len(columns) + 1):
            c = ws.cell(r, j)
            c.fill, c.font = FILL_INPUT, F_BLUE
            if columns[j - 1][3]:
                c.number_format = columns[j - 1][3]
        r += 1

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(r - 1, 2)}"
    return r  # 다음 빈 행


def lookup(sheet: str, col: str, key: str, last: int) -> str:
    return f"INDEX({sheet}!${col}$2:${col}${last},MATCH({key},{sheet}!$A$2:$A${last},0))"


def build(out: Path) -> None:
    ds = load_original()
    res = engine.evaluate(ds)
    groups = res.groups_by_period[max(res.groups_by_period)]
    group_of = {m: g.group_id for g in groups for m in g.members}
    master = engine.master_as_of(ds.agencies, engine.AS_OF)
    links, near = engine.build_links(master)

    agencies = sorted(master.values(), key=lambda a: a.agency_id)
    rebates = sorted(ds.rebates, key=lambda r: r.rebate_id)
    deposits = sorted(ds.deposits, key=lambda d: d.deposit_id)
    ars = sorted(ds.receivables, key=lambda a: a.ar_id)
    nA, nR, nD, nAR = len(agencies) + 1, len(rebates) + 1, len(deposits) + 1, len(ars) + 1  # 마지막 행 번호

    wb = Workbook()
    ws_guide = wb.active
    ws_guide.title = "안내"
    ws_dict = wb.create_sheet("데이터사전")

    # ---------------------------------------------------------------- 기준값
    ws = wb.create_sheet("기준값")
    ws["A1"], ws["A1"].font = "판정 기준값 (노란 칸을 바꾸면 모든 판정이 다시 계산됩니다)", F_TITLE
    params = [
        ("항목", "값", "근거"),
        ("장려금 전결 한도 (그룹 월 합산, 원)", 2_000_000, "approval_authority_policy: 거래처별 월 2백만원 이하 영업지원팀 전결, 동일 관련자 합산 [원본]"),
        ("채권 장기 연체 기준 (일)", 90, "R7 채권관리팀 협의 기준 [가정]"),
        ("기준일", engine.AS_OF, "가상기업 기준일 (A05 §2) [원본]"),
        ("하위 승인권자", engine.APPROVER_LOW, "approval_authority_policy [원본]"),
        ("상위 승인권자", engine.APPROVER_HIGH, "approval_authority_policy [원본]"),
    ]
    for i, row in enumerate(params, start=2):
        for j, v in enumerate(row, start=1):
            c = ws.cell(i, j, v)
            c.font = F_HEAD if i == 2 else (F_BLUE if j == 2 else F_TEXT)
            if i == 2:
                c.fill = FILL_HEAD
            elif j == 2:
                c.fill = FILL_INPUT
    ws["B3"].number_format, ws["B5"].number_format = KRW, DATE
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 36, 16, 80
    for head, src, desc in [("장려금 전결 한도", ORIG, "B3. 그룹 월 합산이 이 금액을 넘으면 상위 승인권자"),
                            ("채권 장기 연체 기준", ASSUME, "B4. 경과일수가 이 값을 넘는 미수채권을 장기 연체로 봄"),
                            ("기준일", ORIG, "B5. 2026-07-01"),
                            ("하위/상위 승인권자", ORIG, "B6/B7. 영업지원팀 / 영업임원")]:
        DICTIONARY.append(("기준값", head, src, "입력", desc))
    LIMIT, OVERDUE, LOW, HIGH = "기준값!$B$3", "기준값!$B$4", "기준값!$B$6", "기준값!$B$7"

    # ---------------------------------------------------------------- 대리점
    ws = wb.create_sheet("대리점")
    cols = [
        ("대리점코드", 11, ORIG, None, "agency_id (D-001~D-050)"),
        ("대리점명", 14, ORIG, None, "agency_name"),
        ("대표자", 9, ORIG, None, "representative_name. 관련자 판정 식별정보 ①"),
        ("사업자번호", 14, ORIG, None, "business_reg_no (50곳 모두 다름)"),
        ("주소", 20, ORIG, None, "address. 관련자 판정 식별정보 ②"),
        ("정산계좌", 20, ORIG, None, "bank_account_no. 관련자 판정 식별정보 ③"),
        ("장려금대상", 9, ORIG, None, "rebate_eligible (Y/N)"),
        ("등록일", 11, ORIG, DATE, "registered_date. 마스터 버전의 적용 시작일로 사용"),
        ("관련자그룹", 10, CALC, None, "규칙 엔진 판정(R1·R2): 식별정보 2개 이상 일치 + 전이 연결. 관련자연결 시트에서 수식으로 확인 가능"),
        ("판정그룹", 10, CALC, None, "관련자그룹이 있으면 그룹ID, 없으면 자기 대리점코드. 합산 단위"),
    ]
    rows = []
    for i, a in enumerate(agencies, start=2):
        rows.append([a.agency_id, a.name, a.representative, a.business_reg_no, a.address, a.bank_account,
                     "Y" if a.rebate_eligible else "N", a.valid_from, group_of.get(a.agency_id, ""),
                     f'=IF(I{i}="",A{i},I{i})'])
    write_table(ws, cols, rows)
    ws["I1"].comment = Comment("규칙 엔진(w07/engine.py) 결과를 값으로 넣음. 근거 수식은 '관련자연결' 시트", "W07팀")

    # ---------------------------------------------------------------- 장려금 (거래 내역)
    ws = wb.create_sheet("장려금")
    cols = [
        ("거래번호", 11, ORIG, None, "rebate_id"),
        ("대리점코드", 11, ORIG, None, "agency_id"),
        ("대리점명", 14, CALC, None, "대리점 시트에서 조회"),
        ("귀속월", 9, ORIG, None, "period_ym (합산 기준 월, B1 가정)"),
        ("판매실적(원)", 14, ORIG, KRW, "sales_performance_krw. 대리점 판매실적"),
        ("장려금액(원)", 13, ORIG, KRW, "rebate_amount_krw"),
        ("장려금률", 9, CALC, PCT, "장려금액 ÷ 판매실적"),
        ("상태", 8, ORIG, None, "approval_status: 승인 / 미지급 / 반려"),
        ("원본승인자", 11, ORIG, None, "approver (없으면 빈칸)"),
        ("지급일", 11, ORIG, DATE, "payment_date (없으면 빈칸)"),
        ("판정그룹", 10, CALC, None, "대리점 시트의 판정그룹 조회"),
        ("합산대상금액(원)", 14, CALC, KRW, "반려 건은 0 (B5 가정: 지급되지 않는 금액은 합산 제외)"),
        ("그룹월합산(원)", 14, CALC, KRW, "같은 판정그룹·같은 귀속월의 합산대상금액 합계 (R4)"),
        ("필요승인권자", 11, CALC, None, "그룹월합산 > 기준값 한도이면 상위 승인권자 (R4)"),
        ("권한미달", 9, CALC, None, "이미 승인됐는데 필요 승인권자가 상위인데 원본 승인자가 상위가 아니면 '예'"),
        ("관련자그룹여부", 11, CALC, None, "판정그룹이 대리점코드와 다르면 '예'"),
    ]
    rows = []
    for i, r in enumerate(rebates, start=2):
        rows.append([
            r.rebate_id, r.agency_id, "=" + lookup("대리점", "B", f"B{i}", nA), r.period_ym, r.sales, r.amount,
            f'=IF(E{i}=0,"",F{i}/E{i})', r.status, r.approver or "", r.payment_date,
            "=" + lookup("대리점", "J", f"B{i}", nA),
            f'=IF(H{i}="반려",0,F{i})',
            f"=SUMIFS($L$2:$L${nR},$K$2:$K${nR},K{i},$D$2:$D${nR},D{i})",
            f"=IF(M{i}>{LIMIT},{HIGH},{LOW})",
            f'=IF(AND(H{i}="승인",N{i}={HIGH},I{i}<>{HIGH}),"예","")',
            f'=IF(K{i}<>B{i},"예","")',
        ])
    write_table(ws, cols, rows)

    # ---------------------------------------------------------------- 입금
    ws = wb.create_sheet("입금")
    cols = [
        ("입금번호", 11, ORIG, None, "deposit_id"),
        ("대리점코드", 11, ORIG, None, "agency_id (입금한 대리점)"),
        ("대리점명", 14, CALC, None, "대리점 시트에서 조회"),
        ("입금일", 11, ORIG, DATE, "deposit_date"),
        ("입금액(원)", 13, ORIG, KRW, "amount_krw"),
        ("입금계좌", 20, ORIG, None, "bank_account_no: 실제로 돈이 들어온 계좌 (회수계좌, 지급계좌 아님)"),
        ("연결채권", 11, ORIG, None, "matched_ar_id"),
        ("마스터계좌", 20, CALC, None, "입금한 대리점의 마스터 정산계좌"),
        ("계좌일치", 9, CALC, None, "입금계좌 = 마스터계좌 이면 '일치'"),
        ("계좌소유대리점", 12, CALC, None, "입금계좌를 정산계좌로 등록한 대리점 (여럿이면 첫 번째)"),
        ("정황", 14, CALC, None, "불일치이고 다른 대리점 계좌이면 '다른 대리점 계좌' (R3 보조 정황, 소명 대상)"),
    ]
    rows = []
    for i, d in enumerate(deposits, start=2):
        rows.append([
            d.deposit_id, d.agency_id, "=" + lookup("대리점", "B", f"B{i}", nA), d.deposit_date, d.amount,
            d.bank_account, d.matched_ar_id, "=" + lookup("대리점", "F", f"B{i}", nA),
            f'=IF(F{i}=H{i},"일치","불일치")',
            f'=IFERROR(INDEX(대리점!$A$2:$A${nA},MATCH(F{i},대리점!$F$2:$F${nA},0)),"")',
            f'=IF(AND(I{i}="불일치",J{i}<>""),"다른 대리점 계좌","")',
        ])
    write_table(ws, cols, rows)

    # ---------------------------------------------------------------- 매출채권
    ws = wb.create_sheet("매출채권")
    cols = [
        ("채권번호", 11, ORIG, None, "ar_id (대리점 채권만, B2B 고객 채권 제외)"),
        ("대리점코드", 11, ORIG, None, "agency_id"),
        ("대리점명", 14, CALC, None, "대리점 시트에서 조회"),
        ("청구일", 11, ORIG, DATE, "invoice_date"),
        ("만기일", 11, ORIG, DATE, "due_date"),
        ("청구액(원)", 13, ORIG, KRW, "amount_krw: Corevia가 대리점에 청구한 매출"),
        ("미수잔액(원)", 13, ORIG, KRW, "outstanding_krw"),
        ("경과일수", 9, ORIG, INT, "aging_days (2026-07-01 기준 스냅샷)"),
        ("장기연체", 9, CALC, None, "경과일수 > 기준값 연체 기준이면 '예'"),
        ("장기연체잔액(원)", 14, CALC, KRW, "장기연체 건의 미수잔액"),
        ("판정그룹", 10, CALC, None, "대리점 시트의 판정그룹 조회"),
    ]
    rows = []
    for i, a in enumerate(ars, start=2):
        rows.append([
            a.ar_id, a.agency_id, "=" + lookup("대리점", "B", f"B{i}", nA), a.invoice_date, a.due_date,
            a.amount, a.outstanding, a.aging_days,
            f'=IF(H{i}>{OVERDUE},"예","")', f'=IF(I{i}="예",G{i},0)',
            "=" + lookup("대리점", "J", f"B{i}", nA),
        ])
    write_table(ws, cols, rows)

    # ---------------------------------------------------------------- 대리점별요약
    ws = wb.create_sheet("대리점별요약")
    R = lambda col: f"장려금!${col}$2:${col}${nR}"  # noqa: E731
    AR = lambda col: f"매출채권!${col}$2:${col}${nAR}"  # noqa: E731
    DP = lambda col: f"입금!${col}$2:${col}${nD}"  # noqa: E731
    cols = [
        ("대리점코드", 11, ORIG, None, "대리점 시트 기준"),
        ("대리점명", 14, CALC, None, "조회"),
        ("판정그룹", 10, CALC, None, "조회"),
        ("장려금대상", 9, CALC, None, "조회"),
        ("판매실적 합계(원)", 15, CALC, KRW, "1~6월 대리점 판매실적 합계"),
        ("장려금 합계(원)", 14, CALC, KRW, "1~6월 장려금 합계 (반려 포함)"),
        ("평균장려금률", 10, CALC, PCT, "장려금 합계 ÷ 판매실적 합계"),
        ("지급 장려금(원)", 14, CALC, KRW, "상태 '승인' 합계"),
        ("미지급 장려금(원)", 14, CALC, KRW, "상태 '미지급' 합계 (6월분)"),
        ("반려 장려금(원)", 13, CALC, KRW, "상태 '반려' 합계"),
        ("권한미달 건수", 10, CALC, INT, "장려금 시트 권한미달 '예' 건수"),
        ("청구액 합계(원)", 15, CALC, KRW, "Corevia→대리점 청구액. 미결 채권 기준이라 전체 매출이 아님"),
        ("미수잔액(원)", 14, CALC, KRW, "매출채권 미수잔액 합계"),
        ("장기연체잔액(원)", 14, CALC, KRW, "기준값 연체 기준 초과 미수잔액"),
        ("입금액 합계(원)", 14, CALC, KRW, "입금 시트 합계 (2026-01~06)"),
        ("계좌불일치 입금", 10, CALC, INT, "마스터계좌와 다른 계좌로 들어온 입금 건수"),
    ]
    rows = []
    for i, a in enumerate(agencies, start=2):
        rows.append([
            a.agency_id, "=" + lookup("대리점", "B", f"A{i}", nA), "=" + lookup("대리점", "J", f"A{i}", nA),
            "=" + lookup("대리점", "G", f"A{i}", nA),
            f"=SUMIFS({R('E')},{R('B')},A{i})", f"=SUMIFS({R('F')},{R('B')},A{i})",
            f'=IF(E{i}=0,"",F{i}/E{i})',
            f'=SUMIFS({R("F")},{R("B")},A{i},{R("H")},"승인")',
            f'=SUMIFS({R("F")},{R("B")},A{i},{R("H")},"미지급")',
            f'=SUMIFS({R("F")},{R("B")},A{i},{R("H")},"반려")',
            f'=COUNTIFS({R("B")},A{i},{R("O")},"예")',
            f"=SUMIFS({AR('F')},{AR('B')},A{i})", f"=SUMIFS({AR('G')},{AR('B')},A{i})",
            f"=SUMIFS({AR('J')},{AR('B')},A{i})", f"=SUMIFS({DP('E')},{DP('B')},A{i})",
            f'=COUNTIFS({DP("B")},A{i},{DP("I")},"불일치")',
        ])
    nxt = write_table(ws, cols, rows)
    ws.cell(nxt, 1, "합계").font = F_BOLD
    for j in list(range(5, 7)) + list(range(8, 17)):
        L = get_column_letter(j)
        c = ws.cell(nxt, j, f"=SUM({L}2:{L}{nxt - 1})")
        c.font, c.number_format = F_BOLD, cols[j - 1][3]
    ws.cell(nxt, 7, f'=IF(E{nxt}=0,"",F{nxt}/E{nxt})').number_format = PCT
    for j in range(1, 17):
        ws.cell(nxt, j).fill = FILL_TOTAL

    # ---------------------------------------------------------------- 그룹별월합산
    ws = wb.create_sheet("그룹별월합산")
    cols = [
        ("판정그룹", 10, CALC, None, "관련자 그룹"),
        ("귀속월", 9, ORIG, None, "period_ym"),
        ("구성원", 22, CALC, None, "그룹 구성 대리점"),
        ("그룹월합산(원)", 15, CALC, KRW, "반려 제외 장려금 합계 (R4)"),
        ("필요승인권자", 11, CALC, None, "합산 > 한도이면 상위 승인권자"),
        ("권한미달 건수", 10, CALC, INT, "이미 승인된 건 중 권한 미달"),
        ("권한미달 금액(원)", 15, CALC, KRW, "권한 미달 승인 건의 장려금 합계"),
        ("미지급 건수", 9, CALC, INT, "지급 전 통제 대상"),
        ("원본 처리", 22, ORIG, None, "원본의 상태(승인자)"),
    ]
    rows = []
    i = 2
    for g in groups:
        for p in sorted(res.groups_by_period):
            cs = [c for c in res.claims if c.period_ym == p and c.agency_id in g.members]
            status = ", ".join(sorted({f"{c.status}({c.original_approver or '-'})" for c in cs}))
            rows.append([
                g.group_id, p, ", ".join(g.members),
                f"=SUMIFS({R('L')},{R('K')},A{i},{R('D')},B{i})",
                f"=IF(D{i}>{LIMIT},{HIGH},{LOW})",
                f'=COUNTIFS({R("K")},A{i},{R("D")},B{i},{R("O")},"예")',
                f'=SUMIFS({R("F")},{R("K")},A{i},{R("D")},B{i},{R("O")},"예")',
                f'=COUNTIFS({R("K")},A{i},{R("D")},B{i},{R("H")},"미지급")',
                status,
            ])
            i += 1
    nxt = write_table(ws, cols, rows)
    ws.cell(nxt, 1, "합계").font = F_BOLD
    for j in (6, 7, 8):
        L = get_column_letter(j)
        c = ws.cell(nxt, j, f"=SUM({L}2:{L}{nxt - 1})")
        c.font, c.number_format = F_BOLD, cols[j - 1][3]
    for j in range(1, 10):
        ws.cell(nxt, j).fill = FILL_TOTAL

    # ---------------------------------------------------------------- 관련자연결
    ws = wb.create_sheet("관련자연결")
    cols = [
        ("대리점A", 10, CALC, None, "식별정보가 1개 이상 겹치는 쌍"),
        ("대리점B", 10, CALC, None, ""),
        ("대표자일치", 9, CALC, None, "대리점 시트의 대표자 비교 (O)"),
        ("주소일치", 9, CALC, None, "주소 비교 (O)"),
        ("계좌일치", 9, CALC, None, "정산계좌 비교 (O)"),
        ("일치개수", 8, CALC, INT, "O 개수"),
        ("판정", 18, CALC, None, "2개 이상이면 연결(관련자) — R1"),
        ("비고", 44, CALC, None, "전이 연결(R2)·동명이인 등 설명"),
    ]
    notes = {("D-011", "D-024"): "그룹 G-01", ("D-011", "D-037"): "그룹 G-01",
             ("D-024", "D-037"): "직접은 1개뿐이지만 D-011을 통해 전이 연결 → 같은 그룹 G-01 (R2)",
             ("D-034", "D-041"): "대표자(박준호)만 같은 동명이인 → 관련자 아님"}
    pairs = [(l.a, l.b) for l in links] + [(n.a, n.b) for n in near]
    rows = []
    for i, (a, b) in enumerate(sorted(pairs), start=2):
        def same(col):
            return (f'=IF({lookup("대리점", col, f"A{i}", nA)}={lookup("대리점", col, f"B{i}", nA)},"O","")')
        rows.append([a, b, same("C"), same("E"), same("F"), f'=COUNTIF(C{i}:E{i},"O")',
                     f'=IF(F{i}>=2,"연결(관련자)","연결 아님")', notes.get((a, b), "")])
    write_table(ws, cols, rows)

    # ---------------------------------------------------------------- 필요하지만 아직 없는 데이터 (양식)
    ws = wb.create_sheet("사건")
    cols = [
        ("사건ID", 16, INPUT, None, "EV-yyyymmdd-nnn"),
        ("사건유형", 11, INPUT, None, "장려금접수 / 마스터정정 / 입금 / 소명회신 / 승인결정 / 조건이행 / 은행회신 / 날짜진행"),
        ("발생일", 11, INPUT, DATE, "사실이 실제로 생긴 날 (감사 추적)"),
        ("접수일", 11, INPUT, DATE, "회사가 알게 된 날 (처리 순서·기한 계산)"),
        ("적용일", 11, INPUT, DATE, "판정에 반영하기 시작하는 날 (R8)"),
        ("출처", 7, INPUT, None, "원본 / 모의"),
        ("원본연결", 24, INPUT, None, "연결된 원본 파일#행 (예: m_agency_cv.csv#D-037)"),
        ("대상", 18, INPUT, None, "영향받는 대리점·거래번호"),
        ("내용", 36, INPUT, None, "사건 내용"),
        ("생성이유", 40, INPUT, None, "왜 만들었나 (시나리오·검증 목적)"),
    ]
    ex = [
        ["EV-20260701-001", "장려금접수", date(2026, 6, 30), date(2026, 7, 1), date(2026, 7, 1), "원본",
         "sales_rebate_payment_cv.csv#2026-06", "6월분 40건", "6월 장려금 40건 접수", "S1 정상 사례 입력"],
        ["EV-20260620-001", "마스터정정", date(2026, 6, 15), date(2026, 6, 20), date(2026, 6, 20), "모의",
         "m_agency_cv.csv#D-037", "D-037", "정산계좌 → 국민 555-00-000037 (합성값)", "S2 변경 사례: 계좌 변경 우회와 R9 보류 검증"],
        ["EV-20260702-001", "승인결정", date(2026, 7, 2), date(2026, 7, 2), date(2026, 7, 2), "모의",
         "", "APR-0001", "영업임원 조건부 승인: 채권관리팀 협의 후 지급", "S1: 조건부 승인과 채권 연계 확장"],
        ["EV-20260706-001", "소명회신", date(2026, 7, 6), date(2026, 7, 6), date(2026, 7, 6), "모의",
         "", "INQ-0002 (D-024)", "동일 대표 별도 법인, 주소는 공동 창고. 증빙 미첨부", "S3: 정보 부족 사례"],
    ]
    write_table(ws, cols, [], example_rows=ex, blank_input_rows=10)

    ws = wb.create_sheet("승인요청")
    cols = [
        ("요청ID", 10, INPUT, None, "APR-nnnn"),
        ("대상거래번호", 26, INPUT, None, "묶어서 상신하는 장려금 거래번호"),
        ("판정그룹", 10, INPUT, None, ""),
        ("그룹월합산(원)", 14, INPUT, KRW, "승인 요청서 필수 필드 (D3 보완)"),
        ("필요승인권자", 11, INPUT, None, "영업지원팀 / 영업임원"),
        ("AI브리핑요약", 40, INPUT, None, "AI가 작성한 근거 요약 (사람이 검토)"),
        ("결정유형", 11, INPUT, None, "승인 / 조건부 승인 / 조건부 반려 / 반려"),
        ("조건", 32, INPUT, None, "조건부 결정일 때 조건 내용"),
        ("이행기한", 11, INPUT, DATE, "조건 이행 기한 (R10)"),
        ("결정자", 9, INPUT, None, ""),
        ("결정일", 11, INPUT, DATE, ""),
        ("사유", 28, INPUT, None, "반려·조건부일 때 필수"),
        ("상태", 12, INPUT, None, "승인대기 / 조건이행대기 / 지급예정 / 반려 / 재상신"),
    ]
    ex = [["APR-0001", "RB-00054, RB-00120, RB-00180", "G-01", 3_888_097, "영업임원",
           "D-011·D-024·D-037 관련자 그룹, 6월 합산 388.8만원(한도 초과), 1~5월 권한 미달 15건, 90일 초과 채권 2,920만원",
           "조건부 승인", "채권관리팀 협의 완료 후 지급", date(2026, 7, 9), "영업임원", date(2026, 7, 2),
           "장기 연체 채권 보유", "조건이행대기"]]
    write_table(ws, cols, [], example_rows=ex, blank_input_rows=10)

    ws = wb.create_sheet("소명작업")
    cols = [
        ("작업ID", 10, INPUT, None, "INQ-nnnn"),
        ("대상대리점", 10, INPUT, None, ""),
        ("소명사유", 14, INPUT, None, "정보변경(R9) / 입금계좌(R3) / 관련자 공유"),
        ("질문", 36, INPUT, None, "대리점에 보낸 질문 (AI 초안 → 담당자 확정)"),
        ("요청일", 11, INPUT, DATE, ""),
        ("기한", 11, INPUT, DATE, "기한 경과 시 에스컬레이션 (P4)"),
        ("회신일", 11, INPUT, DATE, ""),
        ("회신내용", 36, INPUT, None, ""),
        ("AI분류제안", 14, INPUT, None, "정당 사유 / 불충분 / 추가자료 필요"),
        ("담당자확정", 14, INPUT, None, "사람이 최종 확정"),
        ("상태", 10, INPUT, None, "회신대기 / 검토중 / 종결 / 에스컬레이션"),
    ]
    ex = [
        ["INQ-0001", "D-037", "정보변경", "정산계좌를 변경한 사유와, 기존 계좌(국민 412-27-556310)를 D-011과 함께 쓴 이유를 증빙과 함께 알려 주세요",
         date(2026, 6, 22), date(2026, 6, 29), None, "", "", "", "회신대기"],
        ["INQ-0002", "D-024", "입금계좌", "3월·4월 대금을 D-011 명의 계좌에서 입금한 이유를 알려 주세요",
         date(2026, 7, 2), date(2026, 7, 9), date(2026, 7, 6), "동일 대표 별도 법인, 주소는 공동 창고. 증빙 미첨부",
         "추가자료 필요", "추가자료 필요", "검토중"],
    ]
    write_table(ws, cols, [], example_rows=ex, blank_input_rows=10)

    ws = wb.create_sheet("이력")
    cols = [
        ("이력ID", 10, INPUT, None, "LOG-nnnnnn"),
        ("일시", 17, INPUT, "yyyy-mm-dd hh:mm", ""),
        ("사건ID", 16, INPUT, None, "원인이 된 사건"),
        ("대상", 14, INPUT, None, "거래번호·요청ID·작업ID"),
        ("이전상태", 12, INPUT, None, ""),
        ("이후상태", 12, INPUT, None, ""),
        ("행위자", 14, INPUT, None, "시스템 / AI / 사람(역할)"),
        ("근거", 40, INPUT, None, "적용 규칙·판단 근거"),
    ]
    ex = [
        ["LOG-000001", "2026-07-01 09:00", "EV-20260701-001", "RB-00054", "접수", "승인대기(영업임원)", "시스템", "R4: G-01 6월 합산 3,888,097원 > 한도"],
        ["LOG-000002", "2026-07-01 09:01", "EV-20260701-001", "APR-0001", "", "초안", "AI", "승인 브리핑 작성"],
        ["LOG-000003", "2026-07-02 14:30", "EV-20260702-001", "APR-0001", "승인대기", "조건이행대기", "사람(영업임원)", "조건부 승인: 채권관리팀 협의 후 지급"],
    ]
    write_table(ws, cols, [], example_rows=ex, blank_input_rows=10)

    # ---------------------------------------------------------------- 안내
    ws = ws_guide
    lines = [
        ("W07 판매장려금 지급통제 — 데이터 모델", F_TITLE),
        (f"생성: tools/build_data_workbook.py · 기준일 {engine.AS_OF} · 원본 장려금 {len(rebates)}건, 대리점 {len(agencies)}곳, 입금 {len(deposits)}건, 대리점 채권 {len(ars)}건", F_TEXT),
        ("", F_TEXT),
        ("색 표시", F_BOLD),
        ("파란 글씨: 원본 데이터 값 또는 직접 입력한 값", F_BLUE),
        ("검정 글씨: 같은 시트 안의 계산 수식", F_BLACK),
        ("초록 글씨: 다른 시트를 참조하는 수식", F_GREEN),
        ("노란 칸: 입력하는 칸 (기준값, 아직 없는 데이터 양식)", F_TEXT),
        ("회색 기울임: 예시 행 [모의] — 실제 기록이 아님", F_EXAMPLE),
        ("", F_TEXT),
        ("시트 구성", F_BOLD),
        ("데이터사전: 모든 시트·열의 뜻과 출처(원본/계산/가정/모의/입력)", F_TEXT),
        ("기준값: 전결 한도, 연체 기준, 기준일, 승인권자. 바꾸면 모든 판정이 다시 계산됨", F_TEXT),
        ("대리점: 대리점 마스터 50곳 + 관련자그룹·판정그룹", F_TEXT),
        ("장려금: 거래 내역 240건 + 장려금률·그룹월합산·필요승인권자·권한미달", F_TEXT),
        ("입금: 실제 입금 32건 + 마스터계좌 대조·다른 대리점 계좌 정황", F_TEXT),
        ("매출채권: 대리점 채권 74건 + 장기연체", F_TEXT),
        ("대리점별요약: 대리점별 판매실적·장려금·채권·입금 합계", F_TEXT),
        ("그룹별월합산: 관련자 그룹의 월별 합산과 승인권자 판정 (권한 미달 15건, 22,238,349원)", F_TEXT),
        ("관련자연결: 식별정보가 겹치는 쌍과 일치 개수 (수식으로 R1 검증)", F_TEXT),
        ("사건 / 승인요청 / 소명작업 / 이력: 원본에 없어서 앞으로 기록해야 할 데이터의 양식과 예시", F_TEXT),
        ("", F_TEXT),
        ("한계", F_BOLD),
        ("· 엑셀 판정은 원본 기준(관련자그룹 고정)이다. 마스터 정정, 판정 기준 시점(R8), 정보 변경 보류(R9)는 프로그램(run_report.py)에서 처리한다.", F_TEXT),
        ("· 관련자그룹 열은 규칙 엔진 결과를 값으로 넣었다. 전이 연결은 엑셀 수식으로 계산하기 어려워서다. 근거는 관련자연결 시트에서 확인한다.", F_TEXT),
        ("· 청구액 합계는 미결 채권 기준이라 Corevia의 대리점 전체 매출이 아니다.", F_TEXT),
        ("· 계산 값은 엑셀에서 열 때 자동으로 계산된다. 미리보기 도구에서는 수식 칸이 비어 보일 수 있다.", F_TEXT),
    ]
    for i, (text, f) in enumerate(lines, start=1):
        c = ws.cell(i, 1, text)
        c.font = f
    ws["A8"].fill = FILL_INPUT
    ws.column_dimensions["A"].width = 120

    # ---------------------------------------------------------------- 데이터사전
    ws = ws_dict
    cols = [("시트", 12, "", None, ""), ("열", 18, "", None, ""), ("출처구분", 9, "", None, ""),
            ("형식", 16, "", None, ""), ("설명", 90, "", None, "")]
    entries = list(DICTIONARY)
    DICTIONARY.clear()
    write_table(ws, cols, [list(e) for e in entries])
    for r in range(2, len(entries) + 2):
        for j in range(1, 6):
            ws.cell(r, j).font = F_TEXT
    DICTIONARY.clear()

    wb.calculation.fullCalcOnLoad = True
    wb.save(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="W07 데이터 모델 엑셀 생성")
    ap.add_argument("--out", type=Path, required=True, help="저장할 .xlsx 경로")
    args = ap.parse_args(argv)
    if args.out.exists():
        print(f"중단: {args.out} 이(가) 이미 있습니다. 새 버전 파일명으로 지정하세요.")
        return 1
    build(args.out)
    print(f"저장: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
