"""모든 화면을 한 번씩 그려 보고 오류가 없는지 확인한다 (Streamlit AppTest, 11/29~12/01 점검용).

실행 (앱 폴더에서):  python tools/check_pages.py
- 지금 시연 입력(data/session)을 그대로 다시 계산해서 그린다. 실제 AI 모드면 저장한 답을 쓰고, 없으면 AI를 부른다.
- 가짜 AI로 보려면:  W07_AI_MODE=가짜 python tools/check_pages.py
  (주의: 시연 입력이 실제 AI 추천 기준으로 쌓였으면 가짜 모드에서 다시 계산이 맞지 않을 수 있음)
- 줄마다 '화면 번호 · 작업 · ok/ERR · 제목 있음' 을 찍는다. ERR이면 첫 오류 300자를 함께 보인다.
- 끝에 조건 확인(CD) 화면의 경로에 위젯 글자(DeltaGenerator)가 찍히는지도 본다.
"""
import os
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app.py")
os.chdir(Path(APP).parent)
PAGES = ["① 대기 업무", "② 결재·작업", "③ 사건 입력", "④ 장려금 조회", "이력 (누가·언제·무엇을)", "원천 데이터",
         "⑤ 은행 이체 결과", "⓪ 장려금 적재·판정", "거래처 증감표", "대리점 정보변경", "소명 완료"]
TOPS = {0: "업무 요약", 2: "소명", 3: "이력", 4: "이력", 5: "이력", 6: "지급", 7: "업무 요약", 8: "이력", 9: "정보변경", 10: "소명"}
WORK_TOP = {"PR": "사후검토", "CO": "채권 검토", "CD": "채권 검토"}
CASES = [(i, None, "영업지원팀") for i in TOPS] + [
    (1, "PR-0001", "영업지원팀"), (1, "CO-0001", "채권관리팀"), (1, "AP-0001", "영업지원팀"), (1, "AP-0003", "영업지원팀"),
    (1, "CD-0001", "채권관리팀"), (1, "AP-0001", "채권관리팀")]

bad = 0
for i, work, role in CASES:
    at = AppTest.from_file(APP, default_timeout=180)
    at.session_state["_qp_done"] = True
    at.session_state["page"] = PAGES[i]
    at.session_state["role"] = role
    if work:
        at.session_state["work"] = work
        at.session_state["top"] = WORK_TOP.get(work[:2], "결재")
    else:
        at.session_state["top"] = TOPS[i]
    at.run()
    errs = [e.value for e in at.exception]
    md = " ".join(m.value for m in at.markdown)
    bad += bool(errs)
    print(i, work, "ERR" if errs else "ok", (errs[0][:300] if errs else ""),
          "| 제목 있음" if "v-title" in md or "w-head" in md else "| 제목 없음")
    if work == "CD-0001":
        print("   경로 위젯 글자:", "찍힘(버그)" if "DeltaGenerator" in md else "없음")
sys.exit(1 if bad else 0)
