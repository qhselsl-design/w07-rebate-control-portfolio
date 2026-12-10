"""화면 개발 모드 (W07_DEV=1, 12/09). 시연(시연시작.bat)에서는 꺼져 있어 아무 일도 안 한다.

- 템플릿·CSS·화면 전용 파이썬(SCREEN)을 저장하면: 서버를 다시 켜지 않고 그 모듈만 다시 읽고, 열린 화면을 새로고침한다.
- 그 밖의 파이썬을 저장하면: 서버가 다시 켜진다 (web/server.py main). 이때도 진단처럼 오래 걸리는 계산은
  엔진 코드·원본 데이터가 그대로면 디스크(data/dev_cache)에 둔 결과를 그대로 읽는다 → 다시 계산 안 함.
"""
from __future__ import annotations

import hashlib
import importlib
import os
import pickle
import sys
import threading
import time
import uuid
from pathlib import Path

DEV = os.environ.get("W07_DEV") == "1"
ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
W07 = ROOT / "w07"
CACHE = ROOT / "data" / "dev_cache"
# 모양만 내는 모듈: 바꿔도 서버를 다시 켜지 않고 이 모듈만 다시 읽는다 (계산 결과에 영향 없음)
SCREEN = {"w07.diag_panels_html": W07 / "diag_panels_html.py", "w07.diag_charts": W07 / "diag_charts.py"}
DATA_DIRS = [ROOT / "rawdata", ROOT / "data" / "integrated", ROOT / "data" / "original", ROOT / "data" / "mock"]

token = uuid.uuid4().hex  # 바뀌면 열린 화면이 새로고침


def screen_files() -> list[Path]:
    out = [f for d in ("templates", "static") for f in (WEB / d).rglob("*") if f.is_file()]
    return out + [p for p in SCREEN.values() if p.exists()]


def restart_files() -> list[str]:
    """바뀌면 서버를 다시 켤 파일: web·w07의 파이썬 중 화면 전용이 아닌 것."""
    skip = set(SCREEN.values())
    return [str(f) for d in (WEB, W07) for f in d.glob("*.py") if f not in skip]


def _watch() -> None:
    global token
    seen = {f: f.stat().st_mtime for f in screen_files()}
    while True:
        time.sleep(0.5)
        now = {}
        for f in screen_files():
            try:
                now[f] = f.stat().st_mtime
            except OSError:
                pass
        changed = [f for f in now if seen.get(f) != now[f]]
        if not changed:
            continue
        seen = now
        for name, path in SCREEN.items():
            if path in changed and name in sys.modules:
                try:
                    importlib.reload(sys.modules[name])
                except Exception as e:  # 저장 도중 문법 오류 등 — 고쳐서 다시 저장하면 됨
                    print(f" * 화면 모듈 다시 읽기 실패 {name}: {e}", flush=True)
                    continue
        print(f" * 화면 파일 바뀜 → 새로고침 ({', '.join(f.name for f in changed)})", flush=True)
        token = uuid.uuid4().hex


def start_watch() -> None:
    threading.Thread(target=_watch, daemon=True, name="w07-dev-watch").start()


# ------------------------------------------------------------------ 오래 걸리는 계산 저장
def _key(name: str) -> str:
    h = hashlib.sha1(name.encode())
    skip = set(SCREEN.values())
    for f in sorted(W07.glob("*.py")):
        if f not in skip:
            h.update(f.name.encode() + f.read_bytes())
    for d in DATA_DIRS:
        if d.exists():
            for f in sorted(d.rglob("*")):
                if f.is_file():
                    st = f.stat()
                    h.update(f"{f}|{st.st_size}|{st.st_mtime_ns}".encode())
    return h.hexdigest()[:16]


def load(name: str):
    """개발 모드에서만: 엔진 코드·원본 데이터가 그대로면 저장해 둔 결과. 없으면 None."""
    if not DEV:
        return None
    p = CACHE / f"{name}_{_key(name)}.pkl"
    if p.exists():
        try:
            return pickle.loads(p.read_bytes())
        except Exception:
            return None
    return None


def save(name: str, value) -> None:
    if not DEV:
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob(f"{name}_*.pkl"):
        old.unlink(missing_ok=True)
    (CACHE / f"{name}_{_key(name)}.pkl").write_bytes(pickle.dumps(value))
