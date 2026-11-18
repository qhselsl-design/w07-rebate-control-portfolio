# W07 관련 거래처·판매장려금 지급통제 운영 시스템

- 버전: 앱 1세대 — **3단계: 상태 저장·사건 처리기·터미널 시연 명령** / 2026-11-18
- 구조: A안(규칙 엔진 + AI 보조 워크플로). 판정은 코드, AI는 브리핑·회신 해석, 최종 승인은 사람.
- 관리: 이 폴더는 코드 프로젝트라 파일을 직접 수정합니다(파일 보호 규칙 예외). 코드와 설계 초안(`docs/설계초안.md`)의 변경 이력은 git으로 관리합니다. 참고 문서(과제 정리)는 상위 폴더에서 파일명 버전 규칙을 따릅니다.

## 구현 상태

| 구분 | 내용 | 상태 |
|---|---|---|
| 데이터 불러오기 | 원본 CSV 4개(대리점·장려금·입금·대리점 채권) 읽기 전용 적재 | 실제 작동 |
| 규칙 엔진 | R1 2개 이상 일치 연결, R2 전이 그룹, R3 입금계좌 정황(보조), R4 그룹 월 합산 200만원 초과 → 영업임원, R7 미지급 건의 90일 초과 채권 협의, R8 적용일 기준 판정, R9 정보 변경 우회 방지 | 실제 작동 |
| 고정 그룹 ID | 구성원이 일부 바뀌어도 같은 그룹은 같은 ID (G-01) 유지 | 실제 작동 |
| 장려금 대상 확인 | 대상이 아닌 대리점의 청구에 표시 | 실제 작동 |
| 마스터 버전 | 정정을 덮어쓰지 않고 적용일이 있는 새 버전으로 추가 | 실제 작동 |
| 변경 전후 비교 | 재판정 차이 + 후속 작업(재승인 / 사후검토 / 소명 요청 / 채권 협의 요청 / 지급 불가 검토) | 실제 작동 |
| 모의 입력 형식 | 사건 ID, 발생일·접수일·적용일, 출처, 원본 연결, 생성 이유 (형식이 안 맞으면 오류) | 실제 작동 |
| S2 모의 입력 | D-037 정산계좌 정정 (`data/mock/s2_master_change.csv`) | 모의 처리 |
| 상태 저장 (SQLite) | 테이블 10개, 이력·사건 수정/삭제를 DB 트리거로 차단, 원본 + 사건 목록에서 언제든 다시 만들기 | 실제 작동 |
| 사건 처리기 | 원본적재·마스터정정·입금·소명회신·작업결정·은행회신·날짜진행. 상태는 열린 작업에서 계산, 승인·지급 직전 재검사 | 실제 작동 |
| 작업 | 승인(AP)·소명요청(IQ)·채권협의(CO)·조건이행(CD)·사후검토(PR)·에스컬레이션(ES), 건별 통과/보류/반려 | 실제 작동 |
| 터미널 시연 명령 | `w07cli.py` (예외 큐, 상세, 결정, 정정, 회신, 은행회신, 날짜진행, 이력) | 실제 작동 |
| AI 1차 검토 | 규칙 결과를 문장으로 정리하는 **가짜 AI** (형식은 실제 API와 같은 JSON) | 모의 처리 (실제 API는 12/1~12/3) |
| 은행 회신·대리점 회신 | 사건으로 입력 | 모의 처리 |
| 상계 결과의 지급액 반영, 1~5월 권한 밖 15건 사후 승인, 화면 | 다음 단계 (결정목록 C4·C7, 11/24) | 설계 단계 |

## 터미널 시연 (11/19 초안 영상)

필요한 것: Python 3.10 이상 (외부 패키지 없음). 이 폴더에서 실행하고, 한글 출력을 위해 `PYTHONUTF8=1`을 켭니다.

```powershell
$env:PYTHONUTF8='1'
```

| 명령 | 하는 일 |
|---|---|
| `python w07cli.py reset` | 시연 입력(세션 사건)을 `data/session/_archive/`로 옮기고 처음 상태로 (지우지 않음) |
| `python w07cli.py status` | 업무일, 6월 장려금 상태별 건수·금액, 열린 작업, 이력의 행위자별 줄 수, 사람 결정 횟수 |
| `python w07cli.py queue` | 예외 큐: 열린 작업을 기한순 → 금액순으로 (`--all`은 닫힌 작업까지) |
| `python w07cli.py show AP-0003` | 작업 상세: 연결 건, 그룹 연결 근거, 상계 계산, AI 1차 검토 |
| `python w07cli.py decide AP-0003` | 결정 입력. 빠진 값은 물어봄. 옵션: `--decision --by --items "RB-00120=보류;*=통과" --condition --note --yes` |
| `python w07cli.py correct D-037 --account "국민 555-00-000037" --occurred 2026-06-15 --effective 2026-06-20` | 마스터 정정 (`--rep --address --name --eligible` 가능) |
| `python w07cli.py reply IQ-0001 --text "…" --attach "증빙1;증빙2"` | 대리점 소명 회신 접수 |
| `python w07cli.py bank RB-00018 --result 성공` | 은행 회신 (지급예정 → 지급완료 / 지급실패) |
| `python w07cli.py advance 2026-07-09` | 업무일 진행 → 기한 경과 점검·에스컬레이션 |
| `python w07cli.py claim RB-00180` | 장려금 한 건: 상태, 판정 실행별 변화, 연결 작업, 이력 |
| `python w07cli.py history -n 30` | 이력 (`--actor 사람`, `--event EV-…`, `--target RB-…`) |
| `python w07cli.py rebuild` | `data/w07.db` 파일로 저장 (DB 도구로 열어 보기용) |

입력 명령은 새 사건을 붙여 먼저 다시 만들어 보고, **통과할 때만** `data/session/session_events.csv`에 한 줄 추가합니다. 거부되면 이유를 보여 주고 아무것도 기록하지 않습니다(권한 없는 결정자, 사유·조건 누락, 소명 중인 건 통과, 이른 접수일 등).

**S1 정상 사례 (결정 5번으로 6월 40건 지급예정)**

```powershell
python w07cli.py reset
python w07cli.py queue
python w07cli.py decide AP-0001 --decision 승인 --by 영업지원팀 --yes
python w07cli.py decide AP-0002 --decision 승인 --by 영업지원팀 --yes
python w07cli.py show AP-0003
python w07cli.py decide AP-0003 --decision "조건부 승인" --by 영업임원 --condition "채권관리팀 협의 완료 후 지급" --note "G-01 합산 확인" --yes
python w07cli.py decide CO-0001 --decision "상계 후 지급" --by 채권관리팀 --note "대리점별 상계" --yes
python w07cli.py decide CD-0001 --decision 이행 --by 영업지원팀 --note "CO-0001 완료 확인" --yes
python w07cli.py status
```

**S2 변경 사례 (G-01 승인 전 D-037 계좌 정정 → R9 보류·소명 → 인정 → 재승인)**

```powershell
python w07cli.py reset
python w07cli.py correct D-037 --account "국민 555-00-000037" --occurred 2026-06-15 --effective 2026-06-20 --reason "S2 변경 사례"
python w07cli.py queue
python w07cli.py claim RB-00180
python w07cli.py reply IQ-0001 --text "거래 은행 변경. 동일 대표가 운영하는 별도 법인"
python w07cli.py decide IQ-0001 --decision 인정 --by 영업지원팀 --note "은행 변경 확인서 확인(모의)" --yes
python w07cli.py queue
```

## 판정 리포트 (규칙 엔진만)

```bash
python run_report.py
```

```bash
python run_report.py --scenario s2
```

```bash
python run_report.py --scenario s2 --cleared D-037
```

```bash
python run_report.py --scenario s2 --basis current --cleared D-037
```

```bash
python run_report.py --sum-by payment
```

```bash
python -m unittest discover -s tests -t . -v
```

| 옵션 | 의미 |
|---|---|
| `--scenario s2` | S2 변경 사례(D-037 계좌 정정) 반영 전후 비교 |
| `--cleared D-037` | 정보 변경 사유 소명이 확인된 대리점. R9 보류가 풀려 그룹에서 빠짐 |
| `--basis period_end` (기본) / `current` | 판정 기준 시점: 귀속월 말일 마스터 / 기준일(2026-07-01) 현재 마스터 |
| `--sum-by period` (기본) / `payment` | 합산 월: 귀속월 / 지급월 (미지급 건은 귀속월 다음 달 지급으로 가정) |
| `--out 경로` | 결과를 UTF-8 마크다운 파일로 저장 |
| `--data 경로` | 원본 데이터 폴더 지정 (생략 시 상위 폴더에서 `04_원본데이터` 자동 탐색) |

## 폴더 구조

```
docs/설계초안.md   설계 초안 (빈칸 목록, 업무모델, 규칙, 시나리오, 구현 범위). git으로 이력 관리
w07/models.py     데이터 모델 (대리점 버전, 사건, 판정 결과 등. 원본/모의 구분 포함)
w07/loader.py     원본 CSV·모의 입력 읽기 (모의 입력 표준 형식 검사)
w07/engine.py     규칙 엔진 (연결, 그룹, 고정 ID, R9, 판정, 변경 비교·후속 작업)
w07/config.py     설정 값 (기한, 담당, 기준 금액, AI 모드)
w07/enums.py      상태·작업·사건·결정 값 (한국어 + Enum), 허용 상태 변화표
w07/store.py      SQLite 저장 (상태 변경 함수, 작업 저장 함수 + 종류별 필수 칸, 이력 추가만)
w07/workflow.py   사건 처리기 (판정 → 작업 → 상태 계산 → 이력), 다시 만들기
w07/ai.py         AI 1차 검토 자리 (11/19는 가짜 AI)
w07cli.py         터미널 시연 명령
run_report.py     판정 리포트 출력
tools/            독립 재계산(independent_check), 확인 자료 생성(build_check_c2), 데이터 모델 엑셀
data/scenario/    준비한 시나리오 사건 (00_원본적재.csv). 프로그램은 읽기만
data/session/     시연 중 입력 사건 (git 제외, 초기화 시 _archive로 보관)
data/mock/        우리 팀이 만든 모의 입력 (원본 아님)
tests/            테스트 62개 (엔진 30 + 사건 처리기 30 + 독립 검사 2)
output/           리포트 결과 파일 (base, s2, s2_cleared)
```

## 판정 규칙의 해석 (설계 v2.0 §9.1 제안, 팀 확정 필요)

| 항목 | 현재 구현 | 근거 |
|---|---|---|
| 판정 기준 시점 (R8) | 귀속월 말일 기준 마스터 | 나중의 정정으로 과거 판정이 사라지지 않게. 테스트: 소명 후 current 기준이면 권한 미달 15건 → 10건 |
| 입금 계좌 일치 (R3) | 그룹 형성에 쓰지 않고 보조 정황 표시 | data_dictionary는 "함께 대조"만 규정 |
| 정보 변경 우회 (R9) | 그룹 구성원이 정보를 바꿔 그룹에서 빠지게 되면 소명 전까지 그룹 유지 + 보류 표시 | S2에서 계좌 변경만으로 승인권자가 낮아지는 허점 확인 |
| 반려 건 | 그룹 합산에서 제외 | 지급되지 않는 금액 |
| 채권 연체 (R7) | 원본 aging_days(2026-06-30 기준 값, 가정목록 X3) 90일 초과, **미지급 건에만** 적용 | 과거 지급 당시에는 그 연체가 없었을 수 있음 |
| 합산 월 | 귀속월 (지급월 옵션 제공) | 매월 일괄 지급이라 두 기준의 결과가 같음 (테스트로 확인) |

## 주요 결과 (원본 기준)

- 관련자 그룹 G-01 = D-011, D-024, D-037. D-034·D-041은 대표자만 같은 동명이인이라 제외
- 그룹 월 합산 388만~487만원으로 6개월 모두 200만원 초과
- 1~5월 권한 미달 승인 15건, 22,238,349원 (사후검토 대상)
- 6월 미지급 40건 중 3건(3,888,097원) 영업임원 승인 필요, 37건 영업지원팀 전결
- G-01 90일 초과 미수채권 29,202,840원 → 6월 미지급 건에 채권관리팀 협의 필요
- S2(계좌 정정, 소명 전): R9로 D-037을 그룹에 유지, D-037 건 보류 + 소명 요청. 판정·승인권자는 그대로
- S2(소명 확인 후): D-037이 그룹에서 빠지고 6월 3건 재승인 필요. 그룹 ID G-01 유지, 1~5월 판정은 그대로
