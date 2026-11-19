"""C2 확인용 자료: 6월 정상 19건을 원본 행 그대로 모은다 (결정목록 §4).

- 우리 엔진·로더(w07/)를 쓰지 않는다. 원본 CSV를 글자 그대로 읽어 행 번호와 함께 옮긴다(독립 확인용).
- 판정하지 않는다. "같은 값이 있는 다른 대리점"은 값이 글자로 같은 행을 찾아 보여 줄 뿐이고,
  관련자인지(2개 이상 일치)는 사람이 본다.
- 실행: python tools/build_check_c2.py  →  docs/확인자료_C2_정상19건.md
"""
from __future__ import annotations

import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
# 데이터룸 04_원본데이터, 없으면 저장소 사본 data/original
ROOT = next((p / "04_원본데이터" for p in [APP, *APP.parents] if (p / "04_원본데이터").is_dir()), APP / "data" / "original")
C = ROOT / "01_corevia"
FILES = {
    "rebate": C / "sales/sales_rebate_payment_cv.csv",
    "agency": C / "master/m_agency_cv.csv",
    "ar": C / "financials/fin_ar_aging_cv.csv",
    "deposit": C / "financials/fin_collection_history_cv.csv",
}
# 결정목록 §4의 19건 (엔진 출력, 사람 대조 대기)
NORMAL_19 = ["RB-00018", "RB-00042", "RB-00066", "RB-00072", "RB-00078", "RB-00084", "RB-00096", "RB-00102",
             "RB-00108", "RB-00114", "RB-00132", "RB-00144", "RB-00150", "RB-00162", "RB-00192", "RB-00198",
             "RB-00210", "RB-00234", "RB-00240"]


def read(path: Path):
    lines = path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split("|")
    rows = [(i, line, dict(zip(header, line.split("|")))) for i, line in enumerate(lines[1:], start=2)]
    return lines[0], rows


def code(s: str) -> str:
    return "`" + s.replace("`", "'") + "`"


def main() -> int:
    data = {k: read(v) for k, v in FILES.items()}
    rel = {k: v.relative_to(ROOT.parent).as_posix() for k, v in FILES.items()}
    reb = {r["rebate_id"]: (n, line, r) for n, line, r in data["rebate"][1]}
    ag = {r["agency_id"]: (n, line, r) for n, line, r in data["agency"][1]}
    out = []
    w = out.append
    w("# C2 확인용 자료: 6월 정상 19건 (원본 행 그대로)")
    w("")
    w("> 생성: `tools/build_check_c2.py` (우리 엔진을 쓰지 않고 원본 CSV를 글자 그대로 읽음). 판정은 하지 않았다.")
    w("> 각 행 앞의 `줄 n`은 원본 파일의 줄 번호(1줄 = 머리글)다. 원본 파일을 열어 같은 줄인지 대조한다.")
    w("> 이 자료는 원본이 아니라 원본을 옮겨 적은 사본이다. 의심되면 원본을 기준으로 한다.")
    w("")
    w("## 확인 방법")
    w("")
    w("각 건마다 아래 네 가지를 보고, 맞으면 ☐를 ☑로 바꾼다. 하나라도 아니면 그 건 아래에 메모를 남긴다.")
    w("")
    w("1. **① 장려금 행:** ID·대리점·귀속월 2026-06·금액이 결정목록 §4와 같고, 상태가 `미지급`이다")
    w("2. **② 관련자 없음:** \"값이 같은 다른 대리점\"에 대표자·주소·정산계좌 중 **2개 이상**이 같은 대리점이 없다 "
      "(1개만 같은 동명이인 등은 관련자가 아님, data_dictionary §4). 그리고 마스터 행의 `rebate_eligible`이 True다")
    w("3. **③ 90일 초과 연체 없음:** 채권 행의 `aging_days`가 모두 90 이하이거나 채권 행이 없다 "
      "(90일은 우리 가정 [G5], 원본 기준 아님 — C3 자료 참고)")
    w("4. **④ 입금계좌 정황 없음:** 입금 행의 계좌가 모두 마스터의 `bank_account_no`와 같거나 입금 행이 없다")
    w("")
    w("파일 위치 (작업 폴더 `00_삼일PwC_AX_Node` 기준):")
    for k, name in (("rebate", "장려금"), ("agency", "대리점 마스터"), ("ar", "채권"), ("deposit", "입금")):
        w(f"- {name}: `{rel[k]}` — 머리글 {code(data[k][0])}")
    w("")
    pending = [r for _, _, r in data["rebate"][1] if r["period_ym"] == "2026-06" and r["approval_status"] == "미지급"]
    w(f"참고(전체 대사): 원본의 2026-06 `미지급` 행은 {len(pending)}건이다. 정상 19건 + 나머지 21건(채권협의필요)이어야 한다.")
    w("")
    w("---")
    total = 0
    for i, rid in enumerate(NORMAL_19, start=1):
        n, line, r = reb[rid]
        aid = r["agency_id"]
        total += int(r["rebate_amount_krw"])
        an, aline, a = ag[aid]
        w("")
        w(f"## {i}. {rid} · {aid} · {int(r['rebate_amount_krw']):,}원")
        w("")
        w("확인: ☐ ① 장려금 행 · ☐ ② 관련자 없음·대상 True · ☐ ③ 90일 초과 없음 · ☐ ④ 입금계좌 정황 없음")
        w("")
        w(f"- 장려금 (`{FILES['rebate'].name}` 줄 {n}): {code(line)}")
        w(f"- 마스터 (`{FILES['agency'].name}` 줄 {an}): {code(aline)}")
        same = []
        for on, oline, o in data["agency"][1]:
            if o["agency_id"] == aid:
                continue
            fields = [label for col, label in (("representative_name", "대표자"), ("address", "주소"),
                                                ("bank_account_no", "정산계좌")) if o[col] == a[col]]
            if fields:
                same.append((on, oline, fields))
        if same:
            w("- 값이 같은 다른 대리점 (대표자·주소·정산계좌 중 글자가 같은 항목이 있는 행):")
            for on, oline, fields in same:
                w(f"  - 같은 항목 {'·'.join(fields)} — 줄 {on}: {code(oline)}")
        else:
            w(f"- 값이 같은 다른 대리점: 없음 (대표자 {code(a['representative_name'])}, 주소 {code(a['address'])}, "
              f"계좌 {code(a['bank_account_no'])}로 원본에서 검색해 확인)")
        ars = [(m, l) for m, l, x in data["ar"][1] if x["agency_id"] == aid]
        if ars:
            w(f"- 채권 (`{FILES['ar'].name}`, 마지막 칸 aging_days):")
            for m, l in ars:
                w(f"  - 줄 {m}: {code(l)}")
        else:
            w(f"- 채권: 없음 (`{aid}`로 검색해 확인)")
        dps = [(m, l) for m, l, x in data["deposit"][1] if x["agency_id"] == aid]
        if dps:
            w(f"- 입금 (`{FILES['deposit'].name}`, 다섯째 칸이 입금 계좌):")
            for m, l in dps:
                w(f"  - 줄 {m}: {code(l)}")
        else:
            w(f"- 입금: 없음 (`{aid}`로 검색해 확인)")
    w("")
    w("---")
    w("")
    w(f"합계 확인: 19건 금액 합 {total:,}원 (결정목록 §4 합계 16,353,042원과 같은지) ☐")
    w("")
    w("확인자: ________  확인일: ________  결과: ☐ 19건 모두 맞음  ☐ 다른 점 있음(위 메모)")
    dst = APP / "docs" / "확인자료_C2_정상19건.md"
    dst.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"저장: {dst.relative_to(APP)} ({len(NORMAL_19)}건, 합계 {total:,}원)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
