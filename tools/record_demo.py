"""시연 화면 녹화 (11/19 초안 영상).

켜져 있는 Flask 화면(http://127.0.0.1:8507, 12/06 전환)을 실제로 클릭·입력하며 녹화하고 mp4로 저장한다.
- 브라우저: 이미 설치된 Microsoft Edge (Playwright channel="msedge"), 1440×900
- 자막: 참고 영상처럼 화면 아래에 한 줄 자막을 띄운다 (화면 위 장면 표시와 함께)
- 시작 전·끝난 뒤 세션을 초기화한다 (세션 기록은 지우지 않고 data/session/_archive로 옮김)

준비: python -m pip install playwright imageio-ffmpeg / 화면 실행: python -X utf8 -m web.server
12/07: S1을 상계 폐지·30일 보류(B+)에 맞춤(S1-5 = CO-0001 연체 보류 확인, AP-0002는 빈 번호). 녹화 전 한 번 돌려 자막 숫자를 확인할 것.
주의: 아래 장면 순서는 11/19 초안 그대로라 지금 장면 이름(①-1 …)·화면과 다를 수 있다. 녹화 전에 장면을 맞출 것.
실행: python tools/record_demo.py <출력.mp4>
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import imageio_ffmpeg  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from w07 import session  # noqa: E402
from web.shell import PAGE_URL  # noqa: E402

BASE = os.environ.get("W07_URL", "http://127.0.0.1:8507")
W, H = 1440, 900
CAPTION_JS = """(text) => {
  let d = document.getElementById('demo-caption');
  if (!d) {
    d = document.createElement('div'); d.id = 'demo-caption';
    Object.assign(d.style, {position:'fixed', left:'50%', bottom:'28px', transform:'translateX(-50%)', zIndex:99999,
      background:'rgba(20,24,33,0.88)', color:'#fff', padding:'12px 22px', borderRadius:'10px',
      font:'500 20px/1.45 "Malgun Gothic", sans-serif', maxWidth:'1100px', textAlign:'center',
      boxShadow:'0 4px 16px rgba(0,0,0,.25)', whiteSpace:'pre-line'});
    document.body.appendChild(d);
  }
  d.textContent = text; d.style.display = text ? 'block' : 'none';
}"""


class Demo:
    def __init__(self, page):
        self.p = page

    def go(self, page: int, scene: str, role: str = "영업지원팀", work: str | None = None, wait: float = 2.5):
        path = f"/work/{work}" if work else PAGE_URL.get(page, "/")  # app.py ?page=…&work=… → Flask 주소
        self.p.goto(BASE + path + "?" + urlencode({"role": role, "scene": scene}))
        self.idle()
        self.p.wait_for_timeout(int(wait * 1000))

    def idle(self):
        """화면이 다 뜰 때까지 기다린다 (Flask는 서버가 다 그려서 보내므로 페이지 로드만 기다리면 됨)."""
        self.p.wait_for_load_state("load", timeout=30000)
        self.p.wait_for_timeout(500)

    def cap(self, text: str, hold: float = 3.0):
        self.p.evaluate(CAPTION_JS, text)
        self.p.wait_for_timeout(int(hold * 1000))

    def scroll(self, y: int, hold: float = 1.2):
        self.p.mouse.move(W // 2 + 120, H // 2)
        self.p.mouse.wheel(0, y)
        self.p.wait_for_timeout(int(hold * 1000))

    def top(self):
        self.scroll(-6000, 0.8)

    def form_pick(self, label: str):
        self.p.locator("label.st-ropt").get_by_text(label, exact=True).first.click()
        self.idle()  # 고르면 화면이 다시 그려짐
        self.p.wait_for_timeout(400)

    def fill(self, label: str, text: str):
        box = (self.p.locator("form").filter(has=self.p.locator("label.st-label", has_text=label))
               .locator("input[type=text], textarea").first)  # Flask 위젯: 이름표와 칸이 한 폼 안에
        box.click()
        box.fill(text)
        self.p.wait_for_timeout(300)

    def submit(self, button: str, expect: str):
        self.p.get_by_role("button", name=button).first.click()
        self.p.get_by_text(expect).first.wait_for(timeout=30000)
        self.idle()
        self.p.wait_for_timeout(800)

    def tab(self, name: str):
        self.p.get_by_role("tab", name=name).click()
        self.p.wait_for_timeout(1000)


def scenario(d: Demo) -> None:
    # 표지
    d.go(1, "표지")
    d.cap("W07 관련 거래처·판매장려금 지급통제 — 초안 시연\n기준일 2026-07-01 · 원본 데이터(Corevia 대리점 50곳, 장려금 240건)", 5)

    # S1-1 접수와 자동 분류
    d.go(1, "S1-1 접수")
    d.cap("7/1, 6월 장려금 40건이 접수되면 규칙 엔진이 관련자·합산·연체를 판정합니다", 4)
    d.cap("40건이 정상 묶음 37건 · G-01 영업임원 결재 3건 · 연체 보류 확인 · 사후검토로 자동 분류됐습니다", 3.5)
    d.scroll(520)
    d.cap("업무 목록: 정상 일괄 37건, G-01 영업임원 3건, 채권관리팀 연체 보류 확인 27단위, 1~5월 사후검토 15건 (기한·D-day 표시)", 5)

    # S1-2 정상 일괄 승인
    d.go(2, "S1-2 정상 일괄", work="AP-0001")
    d.cap("정상 37건: 관련자·정보 변경·입금 정황이 없는 건 (장기 연체 신호만 있는 18건 포함) — AI도 '승인'을 추천합니다", 4)
    d.scroll(1400)
    d.cap("영업지원팀이 한 번에 승인합니다", 2)
    d.submit("결정 제출", "처리됨")
    d.top()
    d.cap("결정 1번으로 19건은 지급예정, 장기 연체 18건은 채권 검토 뒤 지급으로 넘어갔습니다", 5)

    # S1-3 예외 결재 근거
    d.go(2, "S1-3 예외 결재", work="AP-0003")
    d.cap("G-01: D-011·D-024·D-037은 대표자·주소·정산계좌를 공유하는 관련자 그룹입니다", 4)
    d.scroll(420)
    d.cap("개별로는 200만원 이하지만 합산 3,888,097원 → 영업임원 결재 대상\n1~5월에는 이런 건 15건(22,238,349원)이 영업지원팀 전결로 지급됐습니다", 6)

    # S1-3 영업지원팀 검토·상신 (C12: 원본 "영업지원팀 승인 프로세스 경유" + "초과 시 영업임원 승인")
    d.scroll(1400)
    d.cap("영업지원팀은 한도 초과 건을 승인할 수 없고, 검토 후 '상신'만 할 수 있습니다", 3.5)
    d.form_pick("상신")
    d.fill("사유 (상신이면 검토 의견)", "G-01 합산 3,888,097원, 영업임원 결재 필요")
    d.submit("결정 제출", "처리됨")
    d.top()
    d.cap("같은 결재(AP-0003)가 영업임원에게 넘어갔습니다 — 결재 이력은 한 작업에 이어집니다", 4.5)

    # S1-4 권한 분리
    d.scroll(1400)
    d.cap("상신한 뒤 영업지원팀이 직접 승인하려고 하면?", 2.5)
    d.submit("결정 제출", "거부됨")
    d.top()
    d.cap("권한 검사로 거부됩니다. 세션에 기록되지 않고 상태도 바뀌지 않습니다", 5)

    # S1-3 영업임원 조건부 승인
    d.go(2, "S1-3 예외 결재", role="영업임원", work="AP-0003")
    d.cap("영업임원으로 접속해 상신 의견과 근거를 보고 결정합니다", 3)
    d.scroll(1400)
    d.form_pick("조건부 승인")
    d.fill("조건 (조건부 승인일 때)", "대표자 동일인 여부 소명 확인 후 지급")
    d.fill("사유", "G-01 합산 3,888,097원, 1~5월 권한 미달 이력 확인")
    d.cap("조건부 승인: 관계 소명이 확인돼야 지급", 2.5)
    d.submit("결정 제출", "처리됨")
    d.top()
    d.cap("조건 이행 확인 작업(CD-0001)이 자동으로 생겼습니다", 4.5)

    # S1-5 다른 부서: 채권관리팀 (12/07 B+: 상계 대신 30일 초과 연체 자동 보류, 채권관리팀은 확인만)
    d.go(2, "S1-5 다른 부서", role="채권관리팀", work="CO-0001")
    d.cap("채권관리팀: 약정일 지나 30일 넘게 연체한 27단위(29곳)는 이체 때 장려금을 연체액 한도로 자동 보류합니다", 4)
    d.scroll(900)
    d.cap("보류액 27,923,031원 — 완납되면 다음 정산에 지급합니다. 상계는 하지 않습니다", 5)
    d.scroll(1400)
    d.cap("채권관리팀은 결정하지 않고 확인만 합니다 (기록이 틀리면 '기록 정정 요청')", 3)
    d.submit("보류 확인", "처리됨")
    d.top()
    d.cap("보류 확인 완료 — 보류액은 이체 때 자동으로 빠지고, G-01 3건은 조건 이행 확인을 기다립니다", 5)

    # S1-6 조건 이행과 지급
    d.go(2, "S1-6 지급", work="CD-0001")
    d.scroll(1400)
    d.form_pick("이행")
    d.fill("사유", "대표자 동일인 여부 소명 확인")
    d.cap("조건 이행을 확인합니다", 2)
    d.submit("결정 제출", "처리됨")
    d.go(1, "S1-6 지급")
    d.cap("6월 40건 처리 완료 — 30일 초과 연체 보류액은 이체 때 빠지고 완납 시 다음 정산에 지급됩니다", 5.5)
    d.go(3, "S1-6 지급", role="회계팀")
    d.tab("은행 회신")
    box = d.p.get_by_label("지급예정 건")
    for rid in ("RB-00018", "RB-00054"):
        box.click()
        d.p.keyboard.type(rid)
        d.p.keyboard.press("Enter")
        d.p.wait_for_timeout(500)
    d.p.keyboard.press("Escape")
    d.cap("회계팀이 송금 후 은행 회신을 입력합니다", 2.5)
    d.submit("회신 입력 (회계팀)", "처리됨")
    d.cap("지급예정 → 지급완료 (지급 직전에 승인이 아직 유효한지 다시 검사)", 5)

    # S2 변경 사례
    session.reset()
    d.go(3, "S2-1 정정")
    d.cap("S2: 처음 상태로 돌아가, G-01 구성원 D-037이 정산계좌를 바꾼 경우", 4)
    d.cap("발생 6/15 · 적용 6/20 · 접수 7/1 — 세 날짜를 따로 기록합니다", 3.5)
    d.submit("정정 접수", "처리됨")
    d.cap("계좌를 바꿔 일치 항목이 줄어도, R9가 변경 전 그룹을 유지하고 보류 + 소명 요청을 만듭니다", 5.5)
    d.go(4, "S2-1 정정")
    d.cap("RB-00180: 소명대기. 그룹·합산·영업임원 결재는 그대로입니다", 3.5)
    d.scroll(420)
    d.cap("판정 실행별 변화: RUN-002에서 '정보변경소명필요'가 붙었습니다", 5)

    d.go(3, "S2-2 소명")
    d.tab("소명 회신 접수")
    d.cap("대리점 회신: '거래 은행 변경. 동일 대표가 운영하는 별도 법인' (증빙 없음)", 3)
    d.submit("회신 접수", "처리됨")
    d.go(2, "S2-2 소명", work="IQ-0001")
    d.scroll(350)
    d.cap("AI 1차 검토는 증빙이 없어 '추가자료 요청'을 추천합니다 (추천일 뿐, 결정은 사람)", 5)
    d.scroll(1400)
    d.form_pick("인정")
    d.fill("사유", "거래 은행 변경 확인서 대면 확인 (모의)")
    d.cap("담당자는 '변경 사유 확인'으로 인정 — 보류만 풀고 합산은 유지합니다", 3)
    d.submit("결정 제출", "처리됨")
    d.top()
    d.cap("AI와 사람의 판단이 달라도 둘 다 이력에 남습니다", 4)

    d.go(2, "S2-3 재판정", role="영업임원", work="AP-0003")
    d.cap("RB-00180은 새 결재 없이 원래 G-01 결재(3건, 영업임원)로 돌아왔습니다", 5)
    d.go(5, "S2-3 재판정")
    d.cap("모든 상태 변화가 이력에 한 줄씩 — 시스템·AI·사람을 구분하고, 수정·삭제는 DB가 막습니다", 5.5)

    # S3 아무도 처리하지 않으면
    d.go(1, "S3 기한")
    d.cap("아무도 처리하지 않으면? 업무일을 7/9로 넘겨 봅니다", 3)
    d.p.get_by_text("날짜 지정해 진행").click()
    d.p.wait_for_timeout(800)
    d.p.get_by_role("button", name="이 날짜로 진행").click()
    d.p.get_by_text("처리됨").first.wait_for(timeout=30000)
    d.idle()
    d.cap("기한이 지난 작업은 '기한경과' + 상위자 에스컬레이션 — 끝난 것으로 치지 않아 지급은 계속 막힙니다", 6)
    d.go(1, "S3 기한")
    d.cap("업무일 7/9: 기한 지난 작업이 생기고 6월 건은 여전히 지급예정이 아닙니다", 4)
    d.scroll(520)
    d.cap("예외 큐에 에스컬레이션 작업(상위 담당)이 기한순으로 올라옵니다", 4.5)

    d.go(1, "마무리")
    d.cap("규칙은 시스템이, 1차 판단은 AI가, 최종 결정은 권한 있는 사람이 — 모든 과정은 이력으로\n정상은 빠르게, 예외는 정확하게", 6)


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else APP / "output" / "demo.mp4"
    tmp = Path(tempfile.mkdtemp())
    session.reset()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(viewport={"width": W, "height": H}, record_video_dir=str(tmp),
                                  record_video_size={"width": W, "height": H}, locale="ko-KR")
        page = ctx.new_page()
        try:
            scenario(Demo(page))
        finally:
            video = page.video.path() if page.video else None
            ctx.close()
            browser.close()
            session.reset()
    webm = Path(video)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(webm),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "22", "-movflags", "+faststart", str(out)], check=True)
    print(f"저장: {out} ({out.stat().st_size / 1e6:.1f}MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
