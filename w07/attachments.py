"""소명 증빙 첨부 파일 보관 (11/21).

- 파일은 내용의 SHA-256 값을 이름으로 `data/attachments/`에 한 번만 쓴다. 같은 내용은 다시 쓰지 않고, 덮어쓰지 않는다.
  쓴 뒤에는 읽기 전용으로 바꾼다 (원본 보존).
- 사건(소명회신)에는 파일 자체가 아니라 참조 `<sha256>:<원래 이름>`만 남긴다(질문별 답의 files 목록에 이름 대신 들어감).
- 읽을 때마다 해시를 다시 계산해, 저장 뒤에 내용이 바뀐 파일은 '변조 의심'으로 표시하고 AI에 넘기지 않는다.
- 판정·상태는 파일 내용에 기대지 않는다. 파일이 없는 컴퓨터에서도 사건 목록으로 같은 상태를 다시 만들 수 있어야 하므로,
  파일 존재 검사는 입력할 때(session.submit)만 하고 다시 만들 때는 '파일 없음'으로 표시만 한다.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path

from . import config

ALLOWED = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
           ".txt": "text/plain"}
MAX_BYTES = 5 * 1024 * 1024  # 한 파일 5MB. Gemini에 한 번에 넘길 수 있는 크기 안에서 넉넉히
MAX_FILES = 5

OK, MISSING, TAMPERED = "보관됨", "파일 없음", "변조 의심"
_REF = re.compile(r"^([0-9a-f]{64}):(.+)$")


def _safe_name(name: str) -> str:
    name = Path(str(name)).name.strip()  # 경로 부분은 버린다
    return re.sub(r"[;|:\r\n]", "_", name) or "첨부"


def _path(sha: str, ext: str) -> Path:
    return config.ATTACH_DIR / f"{sha}{ext}"


def save(name: str, data: bytes) -> str:
    """파일을 보관하고 참조 문자열을 돌려준다. 형식·크기가 맞지 않으면 ValueError."""
    name = _safe_name(name)
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise ValueError(f"{name}: 올릴 수 있는 형식은 {', '.join(sorted(ALLOWED))}입니다")
    if not data:
        raise ValueError(f"{name}: 빈 파일입니다")
    if len(data) > MAX_BYTES:
        raise ValueError(f"{name}: 파일이 {MAX_BYTES // 1024 // 1024}MB보다 큽니다")
    sha = hashlib.sha256(data).hexdigest()
    path = _path(sha, ext)
    if not path.exists():
        config.ATTACH_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(ext + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    return f"{sha}:{name}"


def save_file(path: str | Path) -> str:
    p = Path(path)
    return save(p.name, p.read_bytes())


def parse(refs: str) -> list[dict]:
    """참조 문자열 → [{sha256, name, mime, path, status, size}]. 형식이 틀린 참조는 ValueError."""
    out = []
    for ref in (r.strip() for r in (refs or "").split(";")):
        if not ref:
            continue
        m = _REF.match(ref)
        if not m:
            raise ValueError(f"첨부 참조 형식이 틀렸습니다: {ref[:40]}")
        sha, name = m.groups()
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED:
            raise ValueError(f"{name}: 허용되지 않은 형식")
        path = _path(sha, ext)
        status, size = MISSING, 0
        if path.exists():
            data = path.read_bytes()
            size = len(data)
            status = OK if hashlib.sha256(data).hexdigest() == sha else TAMPERED
        out.append({"sha256": sha, "name": name, "mime": ALLOWED[ext], "path": str(path), "status": status, "size": size})
    if len(out) > MAX_FILES:
        raise ValueError(f"첨부 파일은 {MAX_FILES}개까지입니다")
    return out


def check(refs: str) -> list[dict]:
    """입력할 때 쓰는 검사: 모든 파일이 보관돼 있고 내용이 그대로여야 한다."""
    files = parse(refs)
    bad = [f"{f['name']}({f['status']})" for f in files if f["status"] != OK]
    if bad:
        raise ValueError("첨부 파일을 확인할 수 없습니다: " + ", ".join(bad))
    return files


def read(item: dict) -> bytes | None:
    """보관된 파일 내용. 없거나 해시가 다르면 None (AI에 넘기지 않는다)."""
    p = Path(item["path"])
    if not p.exists():
        return None
    data = p.read_bytes()
    return data if hashlib.sha256(data).hexdigest() == item["sha256"] else None

def is_ref(text: str) -> bool:
    """실제로 올린 파일의 참조인지(이름만 적은 증빙이 아닌지)."""
    return bool(_REF.match(str(text).strip()))


def display(text: str) -> str:
    """화면·문서에 보일 이름. 참조면 원래 파일 이름, 아니면 적은 이름 그대로."""
    m = _REF.match(str(text).strip())
    return m.group(2) if m else str(text)
