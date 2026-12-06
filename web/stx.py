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
        self.html(f'<form class="st-w {cls}" method="post" action="{self.p.action}" data-auto="1">'
                  f'<input type="hidden" name="act" value="set"><input type="hidden" name="k" value="{_e(key)}">{inner}</form>')

    @staticmethod
    def _label(label: str, hidden: bool = False) -> str:
        return "" if hidden else f'<label class="st-label">{shell.mdi(label)}</label>'

    def selectbox(self, label: str, opts: list, index: int | None = 0, key: str = "", fmt=str, hide_label: bool = False):
        cur = self._val(key, opts[index] if index is not None and opts else None)
        if cur not in opts:
            cur = self.p.w[key] = opts[index] if index is not None and opts else None
        o = "".join(f'<option value="{i}"{" selected" if x == cur else ""}>{_e(fmt(x))}</option>' for i, x in enumerate(opts))
        self._form(key, self._label(label, hide_label) + f'<select class="st-select" name="i">{o}</select>')
        self.p.w[f"_opts:{key}"] = list(opts)
        self.p.seen.add(f"_opts:{key}")
        return cur

    def radio(self, label: str, opts: list, index: int | None = 0, key: str = "", horizontal: bool = True):
        cur = self._val(key, opts[index] if index is not None and opts else None)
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

    def multiselect(self, label: str, opts: list, default: list | None = None, key: str = "") -> list:
        cur = [x for x in (self._val(key, list(default or [])) or []) if x in opts]
        self.p.w[f"_opts:{key}"] = list(opts)
        self.p.seen.add(f"_opts:{key}")
        chips = "".join(f'<span class="st-tag">{_e(x)}<button name="rm" value="{opts.index(x)}" title="빼기">×</button></span>'
                        for x in cur)
        left = [x for x in opts if x not in cur]
        add = (f'<select name="add" class="st-mpick"><option value="">{"선택" if cur else "Choose options"}</option>'
               + "".join(f'<option value="{opts.index(x)}">{_e(x)}</option>' for x in left) + "</select>") if left else ""
        self._form(key, self._label(label) + f'<div class="st-multi">{chips}{add}</div>', "ms")
        return cur

    def date_input(self, label: str, key: str = "", value: str = "") -> str:
        cur = self._val(key, value) or ""
        self._form(key, self._label(label) + f'<input class="st-input" type="date" name="v" value="{_e(cur)}">')
        return cur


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


def set_widget(S: dict, form) -> None:
    """위젯 폼(act=set) 값을 상태에 넣는다."""
    w = S.setdefault("w", {})
    k = form.get("k", "")
    if not k:
        return
    opts = w.get(f"_opts:{k}")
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
        w[k] = opts[int(form["i"])]
    elif "v" in form:
        vals = form.getlist("v")
        w[k] = (vals[-1] == "1") if vals and vals[0] == "0" else vals[-1]
