# 원본 데이터 사본 (W07이 쓰는 7개 파일)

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
| `01_corevia/financials/fin_income_statement_cv.csv` | 손익계산서 (제품별 월 매출·원가) — 정책 계산(`w07/policy.py`)용, 12/07 복사 (13,244바이트) |
| `01_corevia/sales/sales_orders_cv.csv` | 주문 (대리점 제품 구성비) — 정책 계산용, 12/07 복사 (1,180,869바이트) |
| `01_corevia/master/m_product_cv.csv` | 제품 마스터 (시장 성장률) — 정책 계산용, 12/07 복사 (379바이트) |

12/07 추가 3개 파일도 원본과 같은지 해시(SHA-256)로 확인했다. 경영진 화면 `/policy`가 다른 컴퓨터에서 '원본 없음'이 되지 않게 하려는 것이다.

저장소는 **비공개**로 두고, 초대한 사람만 볼 수 있게 한다.
