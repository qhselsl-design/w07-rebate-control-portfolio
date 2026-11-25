"""시연 화면을 영상 순서대로 한 PPT(시연화면_모음.pptx)에 모은다. 새 화면은 ORDER 끝에 (만드는 스크립트, 파일 이름)을 더한다.

1) 화면별 스크립트를 돌려 각 PPT를 만들고  2) PowerPoint로 순서대로 붙인 뒤 저장하고  3) 장마다 PNG도 뽑는다.
python build_all.py
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORDER = [
    ("make_branch2.py", "분기2_AI확인"),
    ("make_decision.py", "결재_정상19건"),
    ("make_submitted.py", "결재_제출완료"),
]
OUT = HERE / "시연화면_모음.pptx"

for script, _ in ORDER:
    subprocess.run([sys.executable, str(HERE / script)], check=True, cwd=HERE, stdout=subprocess.DEVNULL)

files = [str(HERE / f"{name}.pptx") for _, name in ORDER]
ps = f"""
$app = New-Object -ComObject PowerPoint.Application
$p = $app.Presentations.Open('{files[0]}', $true, $true, $false)
foreach ($f in @({", ".join(f"'{x}'" for x in files[1:])})) {{ [void]$p.Slides.InsertFromFile($f, $p.Slides.Count) }}
$p.SaveAs('{OUT}')
$i = 1
foreach ($s in $p.Slides) {{ $s.Export('{HERE}\\' + $i.ToString('00') + '.png', 'PNG', 1080, 1920); $i++ }}
$p.Close(); $app.Quit()
"slides: $($i - 1)"
"""
r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="cp949", errors="replace")
print(r.stdout.strip() or r.stderr.strip())
