"""모든 화면을 한 번씩 그려 보고 오류가 없는지 확인한다 (Flask test_client, 12/06 Flask 전환).

실행 (앱 폴더에서):  python tools/check_pages.py
- 지금 시연 입력(data/session)을 그대로 다시 계산해서 그린다. 실제 AI 모드면 저장한 답을 쓰고, 없으면 AI를 부른다.
- 가짜 AI로 보려면:  W07_AI_MODE=가짜 python tools/check_pages.py
  (주의: 시연 입력이 실제 AI 추천 기준으로 쌓였으면 가짜 모드에서 다시 계산이 맞지 않을 수 있음)
- 줄마다 '주소 · 역할 · ok/ERR · 제목 있음' 을 찍는다. ERR이면 응답 코드나 첫 오류 300자를 함께 보인다.
- 끝에 조건 확인(CD) 화면의 경로에 위젯 글자(DeltaGenerator)가 찍히는지도 본다.
"""
import os
import sys
import traceback
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
os.chdir(APP)
sys.path.insert(0, str(APP))
from web.server import app  # noqa: E402

PAGES = ["/", "/intake", "/inquiries", "/inquiries/reply", "/inquiries/done", "/fix", "/pay",
         "/history", "/history/claims", "/history/rollforward", "/history/raw",
         "/t/결재", "/t/채권 검토", "/t/사후검토", "/policy", "/diag", "/rules"]
CASES = [(u, "영업지원팀") for u in PAGES] + [
    ("/work/PR-0001", "영업지원팀"), ("/work/CO-0001", "채권관리팀"), ("/work/AP-0001", "영업지원팀"),
    ("/work/AP-0003", "영업지원팀"), ("/work/CD-0001", "채권관리팀"), ("/work/AP-0001", "채권관리팀"),
    ("/policy", "경영진")]

app.config["PROPAGATE_EXCEPTIONS"] = True
bad = 0
for url, role in CASES:
    c = app.test_client()
    err, html = "", ""
    try:
        r = c.get(url, query_string={"role": role}, follow_redirects=True)
        html = r.get_data(as_text=True)
        if r.status_code == 404 and url.startswith("/work/"):
            print(url, role, "건너뜀 (아직 없는 업무 · 시연을 진행하면 생김)")
            continue
        if r.status_code != 200:
            err = f"응답 {r.status_code}"
    except Exception:  # noqa: BLE001 화면 오류를 모아 보인다
        err = traceback.format_exc()[-300:]
    bad += bool(err)
    print(url, role, "ERR" if err else "ok", err, "| 제목 있음" if "v-title" in html or "w-head" in html or "pv-h" in html else "| 제목 없음")
    if url == "/work/CD-0001":
        print("   경로 위젯 글자:", "찍힘(버그)" if "DeltaGenerator" in html else "없음")
sys.exit(1 if bad else 0)
