"""시연 화면 전체를 영상 순서대로 한 PPT(시연화면_모음.pptx)에 모으고, 장마다 PNG(01.png~)를 뽑는다.

ORDER 한 줄 = (만드는 스크립트, 파일 이름) 또는 ("그림", 받은화면 PNG 경로). 그림은 팀이 만든 화면을 한 장 가득 넣는다.
python build_all.py
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORDER = [
    ("그림", "받은화면/적재판정.png"),            # S1 사건 입력 → 규칙 판정
    ("그림", "받은화면/업무요약.png"),            # 결재 4건 생성
    ("make_branch2.py", "분기2_AI확인"),          # 정상 19건 AI 확인
    ("make_decision.py", "결재_정상19건"),        # AI 추천 미리 채움 → 결정
    ("make_submitted.py", "결재_제출완료"),       # 상태 · 새 업무
    ("그림", "받은화면/G01_상신.png"),            # 관련자 그룹 → 영업임원 상신
    ("make_g01_exec.py", "G01_영업임원결정"),     # 조건부 승인 + 성일상사24 건별 보류
    ("make_g01_done.py", "G01_결정완료"),         # 합본 소명 요청
    ("make_s2_master.py", "S2_계좌정정"),         # S2 마스터 정정
    ("make_s2_rejudge.py", "S2_재판정"),          # R9 그룹 유지 + AI 부서 신호 종합
    ("make_s3_reply.py", "S3_소명회신"),          # S3 증빙 불일치 → 추가자료 요청
    ("make_s3_escalate.py", "S3_기한경과"),       # 기한 경과 → 상위자
    ("make_payrun.py", "지급회차_0804"),          # 이체 완료 · G-01 회차 제외
]
OUT = HERE / "시연화면_모음.pptx"

for a, _ in ORDER:
    if a != "그림":
        subprocess.run([sys.executable, str(HERE / a)], check=True, cwd=HERE, stdout=subprocess.DEVNULL)

first = next(i for i, (a, _) in enumerate(ORDER) if a != "그림")
steps = []
for i, (a, b) in enumerate(ORDER):
    if a == "그림":
        steps.append(f"$s = $p.Slides.Add({i + 1}, 12); [void]$s.Shapes.AddPicture('{HERE / b}', 0, -1, 0, 0, $w, $h)")
    elif i != first:
        steps.append(f"[void]$p.Slides.InsertFromFile('{HERE / (b + '.pptx')}', {i})")
ps = f"""
$app = New-Object -ComObject PowerPoint.Application
$p = $app.Presentations.Open('{HERE / (ORDER[first][1] + '.pptx')}', $true, $true, $false)
$w = $p.PageSetup.SlideWidth; $h = $p.PageSetup.SlideHeight
{chr(10).join(steps)}
$p.SaveAs('{OUT}')
$i = 1
foreach ($s in $p.Slides) {{ $s.Export('{HERE}\\' + $i.ToString('00') + '.png', 'PNG', 1080, 1920); $i++ }}
$p.Close(); $app.Quit()
"slides: $($i - 1)"
"""
r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="cp949", errors="replace")
print(r.stdout.strip() or r.stderr.strip())
