"""화면별 PPT를 만들고 PNG로 뽑아 확인한다.  python preview.py make_g01_exec.py:G01_영업임원결정 ..."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
names = []
for arg in sys.argv[1:]:
    script, name = arg.split(":")
    subprocess.run([sys.executable, str(HERE / script)], check=True, cwd=HERE, stdout=subprocess.DEVNULL)
    names.append(name)
items = "; ".join(f"$p = $app.Presentations.Open('{HERE / (n + '.pptx')}', $true, $false, $false); "
                  f"$p.Slides(1).Export('{HERE / (n + '.png')}', 'PNG', 1080, 1920); $p.Close()" for n in names)
r = subprocess.run(["powershell", "-NoProfile", "-Command", f"$app = New-Object -ComObject PowerPoint.Application; {items}; $app.Quit(); 'ok'"],
                   capture_output=True, text=True, encoding="cp949", errors="replace")
print(r.stdout.strip() or r.stderr.strip())
