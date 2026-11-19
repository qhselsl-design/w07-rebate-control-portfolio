# 원본 데이터 사본 (W07이 쓰는 4개 파일)

- 출처: 주최 측 데이터룸 `04_원본데이터` (AX 과제, 가상 데이터). 파일 내용은 원본과 같다(복사일 2026-11-19, `cmp`로 일치 확인).
- 목적: 저장소만 받은 다른 컴퓨터에서도 프로그램이 실행되게 한다.
- 읽는 순서: 위쪽 폴더에 `04_원본데이터`가 있으면 그것을 먼저 쓰고, 없을 때만 이 사본을 쓴다(`w07/loader.py` `find_original_dir`).
- **고치지 않는다.** 원본은 읽기 전용이다. 원본이 바뀌면 다시 복사한다.

| 파일 | 내용 |
|---|---|
| `01_corevia/master/m_agency_cv.csv` | 대리점 마스터 50곳 (대표자·주소·정산계좌) |
| `01_corevia/sales/sales_rebate_payment_cv.csv` | 판매장려금 240건 |
| `01_corevia/financials/fin_collection_history_cv.csv` | 대리점 입금 32건 |
| `01_corevia/financials/fin_ar_aging_cv.csv` | 매출채권 (대리점 74행 + 고객사 72행, W07은 대리점만 사용) |

저장소는 **비공개**로 두고, 초대한 사람만 볼 수 있게 한다.
