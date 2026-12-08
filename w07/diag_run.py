"""진단 에이전트 한 번에 실행 — 질문 카드 → 주제별 판 → AI 해석 → 화면·문서 (사용자 12/08: 명령 하나로).

    python -m w07.diag_run [출력 폴더]      (기본: docs)

만드는 파일 (날짜는 실행일):
  진단화면_YYYYMMDD.html      주제별 판 8개 + 맨 위 AI 해석 요약 (사용자가 고른 예상 화면 모양)
  진단에이전트_결과_YYYYMMDD.md  카드 전체·등급·현업 질문 (감사 증적)
  진단판_YYYYMMDD.json        판 숫자 그대로 (기준 설계 에이전트가 읽는 입력)
카드는 한 번만 계산해 세 파일이 같은 숫자를 쓴다.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Optional

from . import diag_agent as da, diag_interpret, diag_panels, diag_panels_html


def compute() -> dict:
    """파일 없이 계산만 (앱 화면용). 카드 한 번 → 판·해석."""
    out = da.run(discover=True)
    cards = {c["코드"]: c for c in out["카드"]}
    ps = diag_panels.panels(cards)
    return dict(panels=ps, interp=diag_interpret.write(out), reads=diag_interpret.read_panels(ps), out=out)


def run(out_dir: Optional[Path] = None, day: Optional[str] = None) -> dict:
    out_dir = Path(out_dir or Path(__file__).resolve().parents[1] / "docs")
    day = day or dt.date.today().strftime("%Y%m%d")
    out = da.run(discover=True)
    cards = {c["코드"]: c for c in out["카드"]}
    ps = diag_panels.panels(cards)
    interp = diag_interpret.write(out)
    reads = diag_interpret.read_panels(ps)          # 화면 맨 위 진단 요약: 판별 결과 → AI 해석·대응 (사용자 12/08)
    files = {
        "화면": out_dir / f"진단화면_{day}.html",
        "문서": out_dir / f"진단에이전트_결과_{day}.md",
        "판": out_dir / f"진단판_{day}.json",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    files["화면"].write_text(diag_panels_html.page(ps, "대리점 채널 진단", reads=reads), encoding="utf-8")
    files["문서"].write_text(da.report_md(out, interp), encoding="utf-8")
    files["판"].write_text(json.dumps(dict(판=ps, 해석=interp["memo"], 해석검증=interp["check"]["ok"],
                                          판해석={str(k): v for k, v in reads["reads"].items()}, 판해석검증=reads["check"]["ok"], 등급수=out["등급수"]),
                                     ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return dict(files=files, panels=ps, interp=interp, reads=reads, out=out)


if __name__ == "__main__":  # pragma: no cover
    import sys
    r = run(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    for k, p in r["files"].items():
        print(f"{k} → {p}")
    print("AI 해석:", r["interp"]["source"], "· 검증", "통과" if r["interp"]["check"]["ok"] else "문제 있음")
