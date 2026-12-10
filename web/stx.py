"""Streamlit 모양 HTML 조립기 (12/06 Flask 전환).

결재 화면처럼 조건이 많은 화면은 app.py 순서를 그대로 따라 쓰는 편이 같은 결과를 내기 쉽다.
그래서 st.markdown · st.columns · st.container(border) · st.expander · 위젯을 흉내 낸 작은 조립기를 둔다.
만드는 HTML은 templates/_st.html 매크로와 같은 모양(같은 이름표)이라 st.css · ui.CSS가 그대로 칠한다.

위젯 값은 서버 쪽 상태(S["w"])에 두고, 바꾸면 폼을 보내 화면을 다시 그린다 (Streamlit의 다시 실행과 같다).
Streamlit처럼 이번에 그리지 않은 위젯의 값은 버린다 (finish()).
"""
from __future__ import annotations

import re
import sys
from html import escape as _e

from . import shell

_BLOCK = re.compile(r"^\s*<(div|table|ul|ol|details|h[1-6]|section|hr|style)\b", re.I)
CHEVRON = '<span class="ar"><svg viewBox="0 0 24 24"><path d="M7.41 8.59 12 13.17l4.59-4.58L18 10l-6 6-6-6z"/></svg></span>'


def _md(text: str) -> str:
    """st.markdown(unsafe_allow_html=True)과 같은 겉모양: HTML 덩어리로 시작하면 그대로, 아니면 문단(p)."""
    t = shell.nm(text)
    return t if _BLOCK.match(t) else str(shell.md(text))


class Rerun(Exception):
    """st.rerun(): 지금 주소를 다시 연다."""


class Go(Exception):
    """화면 이동 (app.py go): 다른 주소로."""

    def __init__(self, url: str):
        super().__init__(url)
        self.url = url


class Page:
    """한 번 그리기 동안의 공통 상태: 위젯 값(S), 테두리 상자 번호, 폼 보낼 곳, 누른 단추.
    click: 이번 요청에서 누른 단추 key (그 단추의 button()만 True — Streamlit과 같다)."""

    def __init__(self, S: dict, action: str, click: str = ""):
        self.S = S
        self.click = click
        self.stack: list = []
        self.w = S.setdefault("w", {})
        self.seen: set[str] = set()
        self.n_box = 0
        self.action = action  # 위젯·단추가 보내는 주소

    def finish(self) -> None:
        for k in [k for k in self.w if k not in self.seen]:
            del self.w[k]


class Block:
    def __init__(self, page: Page, cls: str = "", style: str = "", tag: str = "div", attrs: str = "", elide: bool = False):
        self.p = page
        self.elide = elide  # 비어 있으면 그리지 않음 (Streamlit은 빈 칸에 간격을 두지 않는다)
        self.parts: list = []
        self.cls, self.style, self.tag, self.attrs = cls, style, tag, attrs

    # ---------------- 담기
    def __enter__(self):
        self.p.stack.append(self)
        return self

    def __exit__(self, *a):
        self.p.stack.pop()

    def html(self, h: str) -> "Block":
        self.parts.append(h)
        return self

    def child(self, b: "Block") -> "Block":
        self.parts.append(b)
        return b

    def clear(self) -> None:
        self.parts = []

    def render(self) -> str:
        inner = "".join(x.render() if isinstance(x, Block) else x for x in self.parts)
        if self.elide and not inner:
            return ""
        if not self.tag:
            return inner
        return (f'<{self.tag}' + (f' class="{self.cls}"' if self.cls else "") + (f' style="{self.style}"' if self.style else "")
                + (f" {self.attrs}" if self.attrs else "") + f">{inner}</{self.tag}>")

    # ---------------- 글
    def markdown(self, text: str, **_) -> None:
        self.html(f'<div class="st-md">{_md(text)}</div>')

    def caption(self, text: str, **_) -> None:
        self.html(f'<div data-testid="stCaptionContainer">{shell.md(text)}</div>')

    def alert(self, text: str, kind: str = "info") -> None:
        self.html(f'<div class="st-alert {kind}">{shell.md(text)}</div>')

    info = lambda self, t: self.alert(t, "info")  # noqa: E731
    warning = lambda self, t: self.alert(t, "warn")  # noqa: E731
    success = lambda self, t: self.alert(t, "ok")  # noqa: E731

    # ---------------- 칸
    def container(self, border: bool = False, key: str = "", card: bool = False) -> "Block":
        """card: app.py가 st.container(border=True)에만 'wcard-N' key를 붙여 흰 카드로 그린다.
        칸.container(border=True)(칸의 메서드)에는 붙지 않아 Streamlit 기본 테두리 상자다."""
        if border:
            if not key and card:
                self.p.n_box += 1
                key = f"wcard-{self.p.n_box}"
            return self.child(Block(self.p, "st-box" + (f" st-key-{key}" if key else "")))
        return self.child(Block(self.p, "st-vb" + (f" st-key-{key}" if key else ""), "display:flex;flex-direction:column;gap:16px",
                                elide=True))

    def empty(self) -> "Block":
        return self.child(Block(self.p, tag="", elide=True))

    def columns(self, weights, vc: bool = False, gap: int = 16, vertical_alignment: str = "") -> list["Block"]:
        vc = vc or vertical_alignment == "center"
        if isinstance(weights, int):
            weights = [1] * weights
        row = self.child(Block(self.p, "st-row" + (" vc" if vc else ""), f"gap:{gap}px" if gap != 16 else ""))
        return [row.child(Block(self.p, "", st, attrs='data-testid="stColumn"')) for st in shell.colw(*weights, gap=gap)]

    def expander(self, label: str, expanded: bool = False, **_) -> "Block":
        wrap = self.child(Block(self.p, "", attrs='data-testid="stExpander"'))
        wrap.html(f'<details{" open" if expanded else ""}><summary>{CHEVRON}<span>{shell.mdi(label)}</span></summary>')
        body = wrap.child(Block(self.p, "", attrs='data-testid="stExpanderDetails"'))
        wrap.html("</details>")
        return body

    def tabs(self, labels: list[str], key: str) -> list["Block"]:
        wrap = self.child(Block(self.p, "st-tabs", attrs=f'data-key="{_e(key)}"'))
        wrap.html('<div class="st-tablist" role="tablist">' + "".join(
            f'<button type="button" role="tab" data-i="{i}" aria-selected="{"true" if i == 0 else "false"}"><p>{_e(x)}</p></button>'
            for i, x in enumerate(labels)) + "</div>")
        return [wrap.child(Block(self.p, "st-tab", attrs=f'data-testid="stTab" data-i="{i}"' + ("" if i == 0 else " hidden")))
                for i in range(len(labels))]

    # ---------------- 단추 (POST act=…)
    def button(self, label: str, key: str = "", url: str = "", pri: bool = False, wide: bool = False, disabled: bool = False,
               ter: bool = False, busy: bool = False) -> bool:
        """누르면 같은 화면으로 act=key를 보내고, 다시 그릴 때 이 단추만 True (st.button과 같다)."""
        cls = "st-btn" + (" pri" if pri else "") + (" wide" if wide else "") + (" ter" if ter else "")
        if disabled:
            if key and not url:  # 12/10 글 칸에 쓰는 중이면 Enter 없이도 눌리게(base.html이 풀어 줌) — 값은 서버가 다시 검사
                self.html(f'<form class="st-inline" method="post" action="{self.p.action}"{" data-busy=1" if busy else ""}>'
                          f'<input type="hidden" name="act" value="{_e(key)}"><button class="{cls}" disabled data-unlock>{_e(label)}</button></form>')
            else:
                self.html(f'<button class="{cls}" disabled>{_e(label)}</button>')
            return False
        if url:
            self.html(f'<a class="{cls}" href="{_e(url)}">{_e(label)}</a>')
            return False
        self.html(f'<form class="st-inline" method="post" action="{self.p.action}"{" data-busy=1" if busy else ""}>'
                  f'<input type="hidden" name="act" value="{_e(key)}"><button class="{cls}">{_e(label)}</button></form>')
        if self.p.click == key:
            self.p.click = ""  # 한 번만
            return True
        return False

    def download(self, label: str, url: str, wide: bool = False) -> None:
        self.html(f'<a class="st-btn{" wide" if wide else ""}" href="{_e(url)}">{_e(label)}</a>')

    # ---------------- 위젯 (값은 S["w"][key])
    def _val(self, key: str, default, kind: str = ""):
        """kind: 위젯 종류. 같은 key라도 종류가 바뀌면 Streamlit은 새 위젯으로 보고 기본값부터 (예: 의견 글 칸 → 사유 칸)."""
        kind = kind or sys._getframe(1).f_code.co_name
        tk = f"_type:{key}"
        self.p.seen.update((key, tk))
        if key not in self.p.w or self.p.w.get(tk) != kind:
            self.p.w[key] = default
            self.p.w[tk] = kind
        return self.p.w[key]

    def _form(self, key: str, inner: str, cls: str = "") -> None:
        self.html(f'<form class="st-w {cls}" method="post" action="{self.p.action}" data-auto="1" novalidate>'
                  f'<input type="hidden" name="act" value="set"><input type="hidden" name="k" value="{_e(key)}">{inner}</form>')

    @staticmethod
    def _label(label: str, hidden: bool = False) -> str:
        return "" if hidden else f'<label class="st-label">{shell.mdi(label)}</label>'

    def selectbox(self, label: str, opts: list, index: int | None = 0, key: str = "", fmt=str, hide_label: bool = False,
                  format_func=None, placeholder: str = "Choose an option", **_):
        fmt = format_func or fmt
        cur = self._choice(key, opts, index)
        o = ("" if cur is not None else f'<option value="" selected>{_e(placeholder)}</option>') + "".join(f'<option value="{i}"{" selected" if x == cur else ""}>{_e(fmt(x))}</option>' for i, x in enumerate(opts))
        self._form(key, self._label(label, hide_label) + f'<select class="st-select" name="i">{o}</select>')
        self.p.w[f"_opts:{key}"] = list(opts)
        self.p.seen.add(f"_opts:{key}")
        return cur

    def _choice(self, key: str, opts: list, index: int | None):
        """보기 목록이 바뀌면 Streamlit은 새 위젯으로 보고 기본값부터 (예: 부서가 바뀌어 결정 보기가 달라짐)."""
        dflt = opts[index] if index is not None and opts else None
        cur = self._val(key, dflt, sys._getframe(1).f_code.co_name)
        if cur not in opts or self.p.w.get(f"_opts:{key}", list(opts)) != list(opts):
            cur = self.p.w[key] = dflt
        return cur

    def radio(self, label: str, opts: list, index: int | None = 0, key: str = "", horizontal: bool = True):
        cur = self._choice(key, opts, index)
        o = "".join(f'<label class="st-ropt"><input type="radio" name="i" value="{i}"{" checked" if x == cur else ""}>'
                    f'<span class="dot"></span><span>{_e(str(x))}</span></label>' for i, x in enumerate(opts))
        self._form(key, self._label(label) + f'<div class="st-radio{" h" if horizontal else ""}">{o}</div>')
        self.p.w[f"_opts:{key}"] = list(opts)
        self.p.seen.add(f"_opts:{key}")
        return cur

    def checkbox(self, label: str, key: str = "", value: bool = False) -> bool:
        cur = bool(self._val(key, value))
        self._form(key, f'<input type="hidden" name="v" value="0"><label class="st-check"><input type="checkbox" name="v" value="1"'
                        f'{" checked" if cur else ""}><span>{shell.mdi(label)}</span></label>')
        return cur

    def toggle(self, label: str, key: str = "", value: bool = False) -> bool:
        cur = bool(self._val(key, value))
        self._form(key, f'<input type="hidden" name="v" value="0"><label class="st-toggle"><input type="checkbox" name="v" value="1"'
                        f'{" checked" if cur else ""}><span class="sw"></span><span>{shell.mdi(label)}</span></label>')
        return cur

    def text_input(self, label: str, key: str = "", value: str = "", placeholder: str = "") -> str:
        cur = self._val(key, value) or ""
        self._form(key, self._label(label) + f'<input class="st-input" name="v" value="{_e(cur)}" placeholder="{_e(placeholder)}">')
        return cur

    def text_area(self, label: str, key: str = "", value: str = "", placeholder: str = "", height: int = 70) -> str:
        cur = self._val(key, value) or ""
        self._form(key, self._label(label) + f'<textarea class="st-input st-ta" name="v" style="height:{max(67, height - 23)}px" '
                        f'placeholder="{_e(placeholder)}">{_e(cur)}</textarea>')
        return cur

    def multiselect(self, label: str, opts: list, default: list | None = None, key: str = "", format_func=str, **_) -> list:
        cur = [x for x in (self._val(key, list(default or [])) or []) if x in opts]
        self.p.w[f"_opts:{key}"] = list(opts)
        self.p.seen.add(f"_opts:{key}")
        chips = "".join(f'<span class="st-tag">{_e(format_func(x))}<button name="rm" value="{opts.index(x)}" title="빼기">×</button></span>'
                        for x in cur)
        left = [x for x in opts if x not in cur]
        add = (f'<select name="add" class="st-mpick"><option value="">{"선택" if cur else "Choose options"}</option>'
               + "".join(f'<option value="{opts.index(x)}">{_e(format_func(x))}</option>' for x in left) + "</select>") if left else ""
        self._form(key, self._label(label) + f'<div class="st-multi">{chips}{add}</div>', "ms")
        return cur

    def date_input(self, label: str, key: str = "", value: str = "", min_value: str = "") -> str:
        cur = self._val(key, value) or ""
        if min_value and cur and cur < min_value:
            cur = self.p.w[key] = min_value
        self._form(key, self._label(label) + f'<input class="st-input" type="date" name="v" value="{_e(cur)}"'
                        + (f' min="{_e(min_value)}"' if min_value else "") + ">")
        return cur

    def number_input(self, label: str, key: str = "", value: int = 0, min_value: int | None = None,
                     max_value: int | None = None, step: int = 1) -> int:
        """st.number_input: 칸 + 오른쪽 −/+ 단추 (step만큼)."""
        raw = self._val(key, value)
        try:
            cur = int(float(raw))
        except (TypeError, ValueError):
            cur = value
        if min_value is not None:
            cur = max(min_value, cur)
        if max_value is not None:
            cur = min(max_value, cur)
        self.p.w[key] = cur
        self.p.w[f"_num:{key}"] = (min_value, max_value, step)
        self.p.seen.add(f"_num:{key}")
        self._form(key, self._label(label) + f'<div class="st-num"><input class="st-input" type="number" name="v" value="{cur}"'
                        + (f' min="{min_value}"' if min_value is not None else "") + (f' max="{max_value}"' if max_value is not None else "")
                        + f' step="{step}"><button name="step" value="-1" title="빼기">−</button>'
                          f'<button name="step" value="1" title="더하기">+</button></div>')
        return cur

    def data_editor(self, rows: list[dict], key: str = "", cols: dict | None = None) -> list[dict]:
        """st.data_editor(num_rows="dynamic"): 행 고치기·더하기·빼기. cols: {열 이름: (머리글, 'date'|'int')}."""
        cur = self._val(key, [dict(r) for r in rows])
        cols = cols or {k: (k, "text") for k in (rows[0] if rows else {})}
        self.p.w[f"_ed:{key}"] = {k: t for k, (_, t) in cols.items()}
        self.p.seen.add(f"_ed:{key}")
        head = '<tr><th class="rn"></th>' + "".join(f"<th>{_e(h)}</th>" for h, _ in cols.values()) + "<th></th></tr>"
        body = "".join(
            f'<tr><td class="rn">{i}</td>' + "".join(
                f'<td><input name="c{i}:{_e(k)}" type="{"date" if t == "date" else "number" if t == "int" else "text"}" '
                f'value="{_e(str(r.get(k) if r.get(k) is not None else ""))}"></td>' for k, (_, t) in cols.items())
            + f'<td class="rm"><button name="delrow" value="{i}" title="행 빼기">×</button></td></tr>'
            for i, r in enumerate(cur))
        self._form(key, f'<input type="hidden" name="ed" value="{len(cur)}"><div class="st-ed"><table>{head}{body}</table>'
                        f'<button name="addrow" value="1" class="add">+ 행 더하기</button></div>')
        return cur

    def file_uploader(self, label: str, types: list[str], key: str = "", help: str = "", limit_mb: int = 5) -> list:
        """st.file_uploader(accept_multiple_files=True): 끌어 놓기 칸 + 올린 파일 목록(× 빼기).
        돌려줌: [UploadedFile 비슷한 것(name · getvalue())]."""
        cur = self._val(key, [])
        files = "".join(
            f'<div class="st-upfile"><span class="ic">📄</span><span class="nm">{_e(f.name)}</span>'
            f'<span class="sz">{f.size_txt}</span><button name="uprm" value="{i}" title="빼기">×</button></div>' for i, f in enumerate(cur))
        tip = f' <span class="st-help" title="{_e(help)}">?</span>' if help else ""
        self.html(f'<form class="st-w" method="post" action="{self.p.action}" data-auto="1" novalidate enctype="multipart/form-data">'
                  f'<input type="hidden" name="act" value="set"><input type="hidden" name="k" value="{_e(key)}"><input type="hidden" name="up" value="1">'
                  f'<label class="st-label{" hlp" if help else ""}">{shell.mdi(label)}{tip}</label>'
                  f'<label class="st-drop"><span class="st-btn up"><svg viewBox="0 0 24 24"><path d="M11 16V7.85l-2.6 2.6L7 9l5-5 5 5-1.4 1.45-2.6-2.6V16zm-5 4q-.82 0-1.41-.59Q4 18.83 4 18v-3h2v3h12v-3h2v3q0 .82-.59 1.41Q18.83 20 18 20z"/></svg>Upload</span>'
                  f'<span class="tx">{limit_mb}MB per file • {_e(", ".join(sorted({x.upper().replace("JPEG", "JPG") for x in types})))}</span>'
                  f'<input type="file" name="files" multiple accept="{_e(",".join("." + t for t in types))}" hidden></label>{files}</form>')
        return cur

    def image(self, data: bytes, **_) -> None:
        import base64
        self.html(f'<img class="st-img" src="data:image/png;base64,{base64.b64encode(data).decode()}" style="width:100%">')

    def download_button(self, label: str, data: bytes, file_name: str = "", mime: str = "", key: str = "", wide: bool = False, **_) -> None:
        """st.download_button: 파일은 세션 상태에 두고 /dl/<key>로 내려준다."""
        self.p.S.setdefault("_files", {})[key] = (data, file_name, mime)
        self.download(label, f"/dl/{key}", wide=wide)


class Proxy:
    """st 대신 넘기는 것: 'with 칸:' 안에서는 그 칸에 그린다 (w07 모듈의 st.expander 등을 그대로 쓰게)."""

    def __init__(self, root: Block):
        self._root = root

    def _top(self) -> Block:
        p = self._root.p
        return p.stack[-1] if p.stack else self._root

    def __getattr__(self, name):
        return getattr(self._top(), name)

    def container(self, border: bool = False, key: str = "") -> Block:
        return self._top().container(border=border, key=key, card=True)


class Upload:
    """st.file_uploader가 돌려주는 파일 (name · getvalue())."""

    def __init__(self, name: str, data: bytes):
        self.name, self._data = name, data
        n = len(data)
        self.size_txt = f"{n / 1024 / 1024:.1f}MB" if n >= 1024 * 1024 else f"{n / 1024:.1f}KB" if n >= 1024 else f"{n}B"

    def getvalue(self) -> bytes:
        return self._data


def set_widget(S: dict, form, files=None) -> None:
    """위젯 폼(act=set) 값을 상태에 넣는다."""
    w = S.setdefault("w", {})
    k = form.get("k", "")
    if not k:
        return
    if form.get("up"):  # file_uploader
        cur = list(w.get(k) or [])
        if form.get("uprm", "") != "":
            del cur[int(form["uprm"])]
        for f in (files.getlist("files") if files else []):
            if f and f.filename:
                cur = [x for x in cur if x.name != f.filename] + [Upload(f.filename, f.read())]
        w[k] = cur
        return
    opts = w.get(f"_opts:{k}")
    if "ed" in form:  # data_editor
        types = w.get(f"_ed:{k}") or {}
        rows = []
        for i in range(int(form["ed"])):
            r = {}
            for c, t in types.items():
                v = form.get(f"c{i}:{c}", "").strip()
                r[c] = (int(float(v)) if v else None) if t == "int" else (v or None)
            rows.append(r)
        if form.get("delrow", "") != "":
            del rows[int(form["delrow"])]
        if form.get("addrow"):
            rows.append({c: None for c in types})
        w[k] = rows
        return
    if form.get("step"):  # number_input −/+
        lo, hi, st_ = w.get(f"_num:{k}") or (None, None, 1)
        try:
            cur = int(float(form.get("v") or w.get(k) or 0))
        except ValueError:
            cur = int(w.get(k) or 0)
        cur += int(form["step"]) * int(st_)
        w[k] = max(lo, cur) if lo is not None else cur
        if hi is not None:
            w[k] = min(hi, w[k])
        return
    if "rm" in form or "add" in form:  # multiselect
        cur = list(w.get(k) or [])
        if form.get("rm", "") != "" and opts:
            x = opts[int(form["rm"])]
            cur = [c for c in cur if c != x]
        elif form.get("add", "") != "" and opts:
            x = opts[int(form["add"])]
            if x not in cur:
                cur.append(x)
        w[k] = cur
    elif "i" in form and opts is not None:
        w[k] = opts[int(form["i"])] if form["i"] != "" else None
    elif "v" in form:
        vals = form.getlist("v")
        w[k] = (vals[-1] == "1") if vals and vals[0] == "0" else vals[-1]
