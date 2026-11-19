"""docs/그림/*.mmd(Mermaid 원본)를 PNG 그림으로 그린다.

그림을 고칠 때는 .mmd 파일을 고치고 다시 실행한다.
실행: python tools/render_mermaid.py [파일이름.mmd ...]
필요: playwright(설치된 Edge 사용), 인터넷(mermaid 라이브러리를 CDN에서 불러옴, 문서 내용은 보내지 않음)
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1]
DIR = APP / "docs" / "그림"
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<style>body{margin:0;padding:24px;background:#FFFFFF;font-family:'Malgun Gothic',sans-serif}</style>
<script src="%s"></script></head><body><pre class="mermaid" id="g"></pre></body></html>""" % MERMAID


def render(page, src: Path) -> Path:
    page.set_content(PAGE)
    page.wait_for_function("() => window.mermaid")
    page.evaluate("""async (code) => {
        mermaid.initialize({startOnLoad:false, theme:'base', securityLevel:'strict',
          themeVariables:{fontFamily:"'Malgun Gothic',sans-serif", fontSize:'15px', lineColor:'#6B7280'},
          flowchart:{curve:'basis', nodeSpacing:28, rankSpacing:44, htmlLabels:true}});
        const {svg} = await mermaid.render('d', code);
        document.getElementById('g').innerHTML = svg;
    }""", src.read_text(encoding="utf-8"))
    out = src.with_suffix(".png")
    page.locator("#g svg").screenshot(path=str(out))
    return out


def main() -> int:
    names = sys.argv[1:] or [p.name for p in sorted(DIR.glob("*.mmd"))]
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge", headless=True)
        page = b.new_page(device_scale_factor=2, viewport={"width": 1600, "height": 1200})
        for n in names:
            print("그림:", render(page, DIR / n))
        b.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
