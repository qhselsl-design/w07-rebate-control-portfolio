"""2 규칙 검증 — AI 규칙 묶음 추천 에이전트 (12/09, 5 정책 선택의 후보 에이전트와 같은 구조).

흐름: 사람이 정한 조작(policy_holes) → 코드 구멍 계산 → 코드 흔적 계산(hole_traces) → **AI가 흔적을 근거로 규칙 묶음 추천(이 파일)**
     → 코드 채점(hole_rules.Exam.score) → 마스터관리담당 채택.

사람이 정한 것
    조각: 조건 재료(hole_rules.FEATURES) × 문턱 = 24개. AI는 이 안에서만 고른다 (자유 조합식 없음).
    조각 ↔ 조작 연결(LINK). 조각을 쓸 수 있는지는 매번 자동: 연결된 조작이 확정 정책의 구멍이고 그 흔적이
    뚜렷하면 "흔적 뚜렷", 약하면 "흔적 약함", 그 밖은 "못 씀" (5번의 근거 카드 등급과 같은 자리).
    묶음의 성격 세 가지(보수·균형·낙관)와 추천 조건(묶음 전체 잘못 잡음 MAX_BUNDLE_WRONG곳 이하).
AI가 하는 일: 성격이 다른 묶음 3개를 짜고(구멍마다 규칙 하나, 조각 하나 또는 둘), 채점 도구로 결과를 보며 고치고, 하나를 추천.
숫자는 코드가 낸다. AI가 없거나 끝내지 못하면 코드가 조각 조합을 전부 채점해 같은 모양의 묶음 3개를 만든다.
정황이지 부정 판단이 아님(M6). 채택은 마스터관리담당(M1~M4).
"""
from __future__ import annotations

import itertools
import json
import re
from typing import Any, Callable, Optional

from . import ai, config
from . import hole_rules as HR
from . import hole_traces as HT

PROMPT_VERSION = "r1-20261209"
MAX_TURNS, MAX_CALC = 8, 4
MAX_BUNDLE_WRONG = 3            # 추천 묶음: 손대지 않은 실제 대리점 37곳 중 묶음 전체로 3곳 이하
KINDS = ("보수", "균형", "낙관")
KIND_SAY = {"보수": "규칙마다 잘못 잡음 2곳까지 허용하고 넣은 조작을 가장 많이 잡음",
            "균형": "규칙마다 잘못 잡음 1곳까지, 묶음 전체 잘못 잡음을 줄이면서 잡는 비율을 지킴",
            "낙관": "손대지 않은 실제 대리점을 한 곳도 잡지 않음, 대신 덜 잡음"}
KIND_CAP = {"보수": HR.MAX_WRONG, "균형": 1, "낙관": 0}
BANNED = ("부정행위", "횡령", "착복", "조작했", "범죄")

# 사람이 정한 연결: 조건 재료 → 그 흔적을 남기는 조작 (12/09)
LINK = {"분기 성장": ["M2", "M3", "M7"], "분기 감소": ["M3", "M4", "M7"], "4월÷3월": ["M2"], "3월÷2월": ["M2"],
        "1분기 실적 없음": ["M4"], "장려율": ["M1"], "그룹 분기 성장": ["M3", "M5", "M7"], "구간 경계 바로 위": ["M7"]}
_CMPW = {">": "넘음", ">=": "이상", "<": "미만", "<=": "이하"}


# ---------------------------------------------------------------- 조각

def pieces() -> list[dict]:
    out, n = [], 0
    for name, unit, e, opts in HR.FEATURES:
        for c, t in opts:
            n += 1
            th = t["fixed"] if "fixed" in t else HR.DISTS[t["dist"]]
            label = f"{name} {'없음' if name == '1분기 실적 없음' else (f'{th:g}' if isinstance(th, (int, float)) else th) + ' ' + _CMPW[c]}"
            out.append(dict(id=f"P{n:02d}", feature=name, unit=unit, cond={"value": e, "cmp": c, "threshold": t},
                            label=label, link=LINK.get(name, [])))
    return out


PIECES = pieces()
PIECE = {p["id"]: p for p in PIECES}


def status(p: dict, key: str, holes: list[str], tr: dict) -> str:
    """조각 p를 구멍 key에 쓸 수 있는지: 연결 + 구멍 + 흔적 등급."""
    if key not in p["link"] or key not in holes:
        return "못 씀"
    g = HT.grade_of(tr, key, p["feature"])
    return {"뚜렷": "흔적 뚜렷", "약함": "흔적 약함"}.get(g, "못 씀")


def usable(p: dict, key: str, holes: list[str], tr: dict) -> bool:
    return status(p, key, holes, tr) != "못 씀"


# ---------------------------------------------------------------- 채점

class Scorer:
    """같은 규칙은 한 번만 채점한다 (에이전트와 코드 묶음이 같은 채점을 나눠 씀)."""

    def __init__(self, exam: HR.Exam):
        self.exam = exam
        self.memo: dict = {}
        self.names = {r["key"]: r["name"] for r in exam.holes["rows"]}
        self.gain = {k: sum(max(0.0, r["gain"]) for r in exam.effective[k]) for k in exam.holes["holes"]}
        self.feasible: dict[str, set] = {}   # 성격 → 그 상한 안에서 잡는 조합이 있는 구멍 (code_bundles가 채움)

    def rule(self, key: str, ids: list[str]) -> Optional[dict]:
        sig = (key, tuple(sorted(ids)))
        if sig not in self.memo:
            ps = [PIECE[i] for i in ids]
            rule = dict(id="+".join(sorted(ids)), name=" + ".join(p["label"] for p in ps), unit=ps[0]["unit"],
                        all=[p["cond"] for p in ps], **{"for": [key]})
            s = self.exam.score(rule, [key])
            if not s["available"]:
                self.memo[sig] = None
            else:
                p = s["per"][key]
                hits = sorted(HR.flagged(s["rule"], self.exam.base, s["lines"]))
                self.memo[sig] = dict(hole=key, hole_name=self.names[key], pieces=sorted(ids), rule=s["rule"], say=s["say"],
                                      lines=s["lines"], wrong=s["wrong"], g01=s["g01"], hits=hits, bounds=self.exam.bounds,
                                      caught=p["caught"], n=p["n"], share=p["share"], left=p["left"])
        return self.memo[sig]

    def bundle(self, b: dict) -> dict:
        rules = [r for r in (self.rule(x["구멍"], list(x["조각"])) for x in b.get("규칙") or []) if r]
        covered = {r["hole"] for r in rules}
        wrong = sorted(set().union(*[set(r["wrong"]) for r in rules])) if rules else []
        left = sum(r["left"] for r in rules) + sum(g for k, g in self.gain.items() if k not in covered)
        total = sum(self.gain.values())
        bad = [f"{r['hole']} 규칙이 넣은 조작을 하나도 못 잡음" for r in rules if r["caught"] == 0]
        cap = KIND_CAP.get(b.get("성격"))
        if cap is not None:
            bad += [f"{r['hole']} 규칙 잘못 잡음 {len(r['wrong'])}곳 — '{b.get('성격')}'은 규칙마다 {cap}곳까지"
                    for r in rules if len(r["wrong"]) > cap]
        miss = sorted(self.feasible.get(b.get("성격"), set()) - covered)
        if miss:
            bad.append(f"규칙을 둘 수 있는 구멍이 빠짐: {', '.join(miss)} (이 성격의 상한 안에서 잡는 조각 조합이 있음)")
        if b.get("추천") and len(wrong) > MAX_BUNDLE_WRONG:
            bad.append(f"추천 묶음의 실제 대리점 잘못 잡음 {len(wrong)}곳 (최대 {MAX_BUNDLE_WRONG}곳)")
        return dict(name=b.get("이름", "?"), kind=b.get("성격", ""), recommend=bool(b.get("추천")), why=b.get("이유", ""),
                    rules=rules, wrong=wrong, left=left, total=total, left_share=left / total if total else 0.0,
                    uncovered=[k for k in self.exam.holes["holes"] if k not in covered], violations=bad)


def short(z: dict) -> dict:
    """AI에 돌려줄 짧은 채점 결과."""
    return dict(이름=z["name"], 성격=z["kind"],
                규칙=[dict(구멍=r["hole"], 조각=r["pieces"], 말=r["say"], 잡음=f"{r['caught']}/{r['n']} ({r['share']:.0%})",
                         잘못_잡음=len(r["wrong"])) for r in z["rules"]],
                묶음_전체_잘못_잡음=f"{len(z['wrong'])}곳" + (f" ({', '.join(z['wrong'])})" if z["wrong"] else ""),
                규칙_없는_구멍=z["uncovered"], 남은_이득_비율=f"{z['left_share']:.0%}", 제약_위반=z["violations"])


# ---------------------------------------------------------------- 검증

def _sig(b: dict) -> str:
    return json.dumps(sorted((x.get("구멍"), sorted(x.get("조각") or [])) for x in b.get("규칙") or []), ensure_ascii=False)


def check(bundles: list[dict], holes: list[str], tr: dict, final: bool = True) -> dict:
    probs = []   # 성격이 달라도 규칙이 같을 수 있음(잘못 0곳 규칙이 균형에도 최선일 때) → 같은 묶음은 막지 않음
    if final:
        if len(bundles) != 3:
            probs.append(f"묶음 수 {len(bundles)}개 (3개)")
        if sorted(b.get("성격", "") for b in bundles) != sorted(KINDS):
            probs.append(f"성격이 {', '.join(KINDS)} 하나씩이 아님")
        if sum(bool(b.get("추천")) for b in bundles) != 1:
            probs.append("추천이 하나가 아님")
    elif not 1 <= len(bundles) <= 4:
        probs.append(f"한 번에 채점할 묶음 {len(bundles)}개 (1~4개)")
    for b in bundles:
        n = b.get("이름", "?")
        if b.get("성격") not in KINDS:
            probs.append(f"{n}: 없는 성격 {b.get('성격')}")
        rs = b.get("규칙") or []
        if not rs:
            probs.append(f"{n}: 규칙이 없음")
        ks = [x.get("구멍") for x in rs]
        if len(ks) != len(set(ks)):
            probs.append(f"{n}: 한 구멍에 규칙 둘 이상")
        for x in rs:
            k, ids = x.get("구멍"), list(x.get("조각") or [])
            if k not in holes:
                probs.append(f"{n}: 구멍이 아닌 {k}")
                continue
            if not 1 <= len(ids) <= 2:
                probs.append(f"{n} {k}: 조각은 하나 또는 둘")
                continue
            if any(i not in PIECE for i in ids):
                probs.append(f"{n} {k}: 없는 조각 {', '.join(i for i in ids if i not in PIECE)}")
                continue
            ps = [PIECE[i] for i in ids]
            for p in ps:
                if not usable(p, k, holes, tr):
                    probs.append(f"{n} {k}: 못 쓰는 조각 {p['id']} {p['label']} ({status(p, k, holes, tr)})")
            if len({p["unit"] for p in ps}) > 1:
                probs.append(f"{n} {k}: 단위가 다른 조각은 함께 못 씀")
            if len(ps) == 2 and (ps[0]["feature"] == ps[1]["feature"] or {ps[0]["feature"], ps[1]["feature"]} == {"분기 성장", "분기 감소"}):
                probs.append(f"{n} {k}: 같은 재료의 조각 둘")
        text = f"{n} {b.get('이유', '')}"
        if re.search(r"\d+(?:\.\d+)?\s*%", text):
            probs.append(f"{n}: 이유에 숫자(%) — 숫자는 채점 코드가 냄")
        if re.search(r"P\d{2}", text):
            probs.append(f"{n}: 이유에 조각 번호 — 조건을 말로 쓰세요")
        hit = [w for w in BANNED if w in text]
        if hit:
            probs.append(f"{n}: 쓰지 않는 낱말 {', '.join(hit)}")
    return dict(ok=not probs, problems=probs)


# ---------------------------------------------------------------- AI 없이: 코드 묶음

def code_bundles(sc: Scorer, tr: dict) -> list[dict]:
    """조각 조합(하나 또는 같은 단위 둘)을 구멍마다 전부 채점 → 성격마다 규칙당 잘못 잡음 상한 안에서 가장 많이 잡는 것."""
    holes = sc.exam.holes["holes"]
    best: dict = {k: {} for k in KINDS}
    for k in holes:
        ok = [p for p in PIECES if usable(p, k, holes, tr)]
        combos = [[p["id"]] for p in ok] + [[a["id"], b["id"]] for a, b in itertools.combinations(ok, 2)
                                              if a["unit"] == b["unit"] and a["feature"] != b["feature"]
                                              and {a["feature"], b["feature"]} != {"분기 성장", "분기 감소"}]
        scored = [r for r in (sc.rule(k, c) for c in combos) if r and r["caught"] > 0]
        for kind in KINDS:
            cand = [r for r in scored if len(r["wrong"]) <= KIND_CAP[kind]]
            cand.sort(key=lambda r: (-r["share"], len(r["wrong"]), len(r["pieces"])))
            if cand:
                best[kind][k] = cand[0]["pieces"]
    sc.feasible = {kind: set(best[kind]) for kind in KINDS}
    out = [{"이름": f"{kind} 묶음", "성격": kind, "규칙": [{"구멍": k, "조각": ids} for k, ids in best[kind].items()],
            "이유": KIND_SAY[kind]} for kind in KINDS]
    bal = sc.bundle(out[1])
    rec = 1 if len(bal["wrong"]) <= MAX_BUNDLE_WRONG else 2
    out[rec]["추천"] = True
    return out


# ---------------------------------------------------------------- 에이전트

SYSTEM = """당신은 화장품 제조사 대리점 판매장려금의 지급 통제팀에서 부정 신호 규칙 묶음을 설계하는 보조자입니다. 쉬운 한국어 합쇼체로 씁니다.
확정된 지급 기준에서 대리점이 돈을 더 받거나 통제를 피할 수 있는 조작(구멍)과, 조작을 넣었을 때 데이터에 남는 흔적(코드가 계산)이 주어집니다.
사람이 정해 둔 규칙 조각 안에서만 골라, 구멍마다 그 흔적을 잡는 규칙을 하나씩 두어 규칙 묶음을 만듭니다. 규칙 하나는 조각 하나, 또는 같은 단위의 조각 둘(둘 다 참이면 걸림)입니다.
흔적이 뚜렷한 재료의 조각을 우선 봅니다. 상태가 '못 씀'인 조각은 쓸 수 없습니다. 쓸 조각이 없는 구멍은 규칙을 두지 않습니다.
성격이 다른 묶음 3개를 냅니다: {kinds}.
숫자(잡는 비율, 잘못 잡은 곳)는 채점 코드가 냅니다. 이유에는 숫자와 조각 번호(P01 같은)를 쓰지 않고, 이 기준에서 왜 이 성격의 묶음이 맞는지 장단을 말로 씁니다.
규칙에 걸리는 것은 소명을 요청할 정황이지 부정 판단이 아닙니다. 결정은 마스터관리담당이 합니다.

[에이전트 방식] 한 번에 답하지 말고 도구를 쓰며 여러 차례에 걸쳐 묶음을 다듬습니다. 차례마다 JSON 하나로 답합니다:
{{"생각": 이번 차례에 무엇을 왜 하는지, "행동": "채점" | "흔적" | "끝", "묶음": [...] (채점·끝일 때), "구멍": [...] (흔적일 때)}}
- 채점: 묶음 1~4개를 채점 코드에 보냅니다. 다음 차례에 규칙마다 넣은 조작을 잡은 수·잘못 잡은 실제 대리점 수, 묶음 전체 잘못 잡음, 남은 이득 비율, 제약 위반을 받습니다.
- 흔적: 구멍(최대 3개)의 재료별 흔적 전체를 받습니다.
- 끝: 최종 묶음 3개(성격마다 하나)와 추천 하나. 최종 묶음은 모두 이미 채점해 본 것이어야 합니다.
제약: 모든 묶음의 규칙은 넣은 조작을 하나 이상 잡아야 하고(못 잡으면 그 구멍은 규칙을 두지 않음), 규칙마다 잘못 잡은 실제 대리점이 성격의 상한({caps}) 안이어야 합니다. 추천 묶음은 묶음 전체로 {cap}곳 이하만 잡아야 합니다.
채점은 최대 {calc}번, 차례는 최대 {turns}번입니다. 채점 결과를 보고 고칠 것이 없으면 일찍 끝내도 됩니다."""

RULE = {"type": "object", "properties": {"구멍": {"type": "string"}, "조각": {"type": "array", "items": {"type": "string"}}},
        "required": ["구멍", "조각"]}
BUNDLE = {"type": "object", "properties": {
    "이름": {"type": "string"}, "성격": {"type": "string", "enum": list(KINDS)}, "규칙": {"type": "array", "items": RULE},
    "추천": {"type": "boolean"}, "이유": {"type": "string"}}, "required": ["이름", "성격", "규칙", "이유"]}
SCHEMA = {"type": "object", "properties": {
    "생각": {"type": "string"}, "행동": {"type": "string", "enum": ["채점", "흔적", "끝"]},
    "묶음": {"type": "array", "items": BUNDLE}, "구멍": {"type": "array", "items": {"type": "string"}}}, "required": ["생각", "행동"]}


def system() -> str:
    return SYSTEM.format(kinds=" · ".join(f"{k}({v})" for k, v in KIND_SAY.items()), cap=MAX_BUNDLE_WRONG,
                         caps=", ".join(f"{k} {v}곳" for k, v in KIND_CAP.items()), calc=MAX_CALC, turns=MAX_TURNS)


def _trace_short(t: dict) -> dict:
    if t["grade"] == "계산 불가":
        return dict(재료=t["feature"], 흔적="계산 불가")
    return dict(재료=t["feature"], 흔적=t["grade"], 정상_밖=f"{t['out']:.0%}", 움직임=f"{t['moved']:.0%}", 이동=f"{t['shift']:.1f}σ")


def piece_scores(sc: Scorer, tr: dict) -> dict:
    """구멍마다 쓸 수 있는 조각 하나짜리 규칙의 채점 (코드 계산 결과 — AI가 조합을 고르는 근거)."""
    holes = sc.exam.holes["holes"]
    out = {}
    for k in holes:
        rs = [r for r in (sc.rule(k, [p["id"]]) for p in PIECES if usable(p, k, holes, tr)) if r]
        rs.sort(key=lambda r: (-r["share"], len(r["wrong"])))
        out[k] = [dict(조각=r["pieces"][0], 잡음=f"{r['caught']}/{r['n']} ({r['share']:.0%})", 잘못_잡음=len(r["wrong"]),
                       잘못_잡은_곳=r["wrong"]) for r in rs]
    return out


def facts(exam: HR.Exam, tr: dict, sc: Optional[Scorer] = None) -> dict:
    from . import policy_spec as PS
    holes = exam.holes["holes"]
    rows = {r["key"]: r for r in exam.holes["rows"]}
    extra = {"조각 하나짜리 규칙 채점 (구멍마다, 잘못 잡은 곳이 겹치면 묶음 전체에서 한 번만 셈)": piece_scores(sc, tr)} if sc else {}
    return extra | {
        "확정 지급 기준": PS.describe(exam.spec),
        "구멍": [dict(구멍=k, 조작=rows[k]["name"], 모양=rows[k]["kinds"], 효과_난_시도=len(exam.effective[k]),
                    흔적=tr[k]["grade"], 흔적_상위=[_trace_short(t) for t in tr[k]["rows"][:3]]) for k in holes],
        "조각": [dict(id=p["id"], 조건=p["label"], 단위={"agency": "대리점마다", "group": "관련자 그룹 합산"}[p["unit"]],
                    구멍별_상태={k: status(p, k, holes, tr) for k in p["link"] if k in holes})
               for p in PIECES if any(usable(p, k, holes, tr) for k in holes)],
        "잘못 잡음 기준": f"손대지 않은 실제 대리점 {len(exam.pool)}곳 중 걸린 곳",
    }


def _gemini_caller() -> Callable[..., Any]:
    from . import verify
    model = f"Gemini {config.GEMINI_MODEL}"

    def call(sysmsg, prompt, schema):
        path = config.AI_CACHE_DIR / f"{verify.cache_key('규칙 묶음 에이전트 차례', dict(p=prompt, s=sysmsg, v=PROMPT_VERSION), model)}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))["answer"]
        got = ai._call(sysmsg, prompt, schema)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "규칙 묶음 에이전트 차례", "answer": got}, ensure_ascii=False, indent=1), encoding="utf-8")
        return got
    return call


def _done(sc: Scorer, bundles: list[dict], log: list[dict], source: str, note: str, tr: dict, code: Optional[list[dict]] = None) -> dict:
    """code: 비교 기준인 코드 묶음 (AI가 낸 묶음이 코드 조합보다 못하지 않은지 화면에서 같이 봄)."""
    zs = [sc.bundle(b) for b in bundles]
    return dict(bundles=zs, log=log, source=source, note=note, check=check(bundles, sc.exam.holes["holes"], tr),
                cap=MAX_BUNDLE_WRONG, kinds=KIND_SAY, code=[sc.bundle(b) for b in code] if code else None)


def agent(exam: HR.Exam, tr: Optional[dict] = None, call: Optional[Callable[..., Any]] = None) -> dict:
    """call: (system, prompt, schema) → dict 한 차례 (테스트용). 없으면 Gemini 모드면 Gemini, 아니면 코드 묶음."""
    tr = tr if tr is not None else HT.traces(exam)
    sc, holes = Scorer(exam), exam.holes["holes"]
    if not holes:
        return dict(bundles=[], log=[], source="없음", note="이 기준에는 구멍이 없음", check=dict(ok=True, problems=[]),
                    cap=MAX_BUNDLE_WRONG, kinds=KIND_SAY)
    if call is None and config.AI_MODE == "gemini":
        call = _gemini_caller()
        ai.clear_pause()
    if call is None:
        return _done(sc, code_bundles(sc, tr), [], "코드 묶음(AI 없이)", "", tr)
    code = code_bundles(sc, tr)      # 비교 기준 + 구멍마다 성격별로 규칙을 둘 수 있는지(빠진 구멍 검사)
    f, sysmsg = facts(exam, tr, sc), system()
    hist, log, seen, ncalc, note, final = [], [], set(), 0, "", None
    for turn in range(1, MAX_TURNS + 1):
        prompt = json.dumps(dict(사실=f, 지금까지=hist, 남은_채점=MAX_CALC - ncalc, 남은_차례=MAX_TURNS - turn + 1), ensure_ascii=False, default=str)
        try:
            got = call(sysmsg, prompt, SCHEMA)
        except Exception as e:  # noqa: BLE001
            note = f"AI 호출 실패({type(e).__name__}, {turn}차례)"
            break
        act, bs = got.get("행동"), list(got.get("묶음") or [])
        if act == "채점":
            ck = check(bs, holes, tr, final=False)
            if ncalc >= MAX_CALC:
                obs = dict(거절="채점 횟수를 다 씀 — 끝을 내세요")
            elif not ck["ok"]:
                obs = dict(검증_문제=ck["problems"])
            else:
                ncalc += 1
                obs = dict(채점=[short(sc.bundle(b)) for b in bs])
                seen |= {_sig(b) for b in bs}
            res = f"{len(bs)}개 " + ("채점" if "채점" in obs else "거절: " + "; ".join(obs.get("검증_문제", [obs.get("거절", "")]))[:140])
            if "채점" in obs:
                res += " · " + " / ".join(f"{o['이름']}({o['성격']}): 잘못 {o['묶음_전체_잘못_잡음']}, 남은 이득 {o['남은_이득_비율']}"
                                           + (" ⚠" + ",".join(o["제약_위반"]) if o["제약_위반"] else "") for o in obs["채점"])
        elif act == "흔적":
            ks = [k for k in (got.get("구멍") or []) if k in tr][:3]
            obs, res = dict(흔적={k: [_trace_short(t) for t in tr[k]["rows"]] for k in ks}), f"흔적 {', '.join(ks) or '없음'} 봄"
        elif act == "끝":
            ck = check(bs, holes, tr)
            miss = [b.get("이름", "?") for b in bs if _sig(b) not in seen]
            viol = [f"{b.get('이름', '?')}: {v}" for b in bs for v in sc.bundle(b)["violations"]] if ck["ok"] else []
            probs = ck["problems"] + [f"채점 안 해 본 묶음: {', '.join(miss)}"] * bool(miss) + [f"제약 위반 — {'; '.join(viol)}"] * bool(viol)
            if not probs:
                final, res = bs, f"끝 — 최종 {len(bs)}개"
                log.append(dict(차례=turn, 생각=got.get("생각", ""), 행동=act, 결과=res))
                break
            obs, res = dict(끝_거절=probs), "끝 거절: " + "; ".join(probs)[:180]
        else:
            obs, res = dict(오류="행동은 채점·흔적·끝 중 하나"), "알 수 없는 행동"
        log.append(dict(차례=turn, 생각=got.get("생각", ""), 행동=act, 결과=res))
        hist.append(dict(차례=turn, 생각=got.get("생각", ""), 행동=act, 보낸_묶음=bs if act != "흔적" else None, 결과=obs))
    if final is None:
        r = _done(sc, code, [], "코드 묶음(AI 없이)",
                  (note or f"AI가 {MAX_TURNS}차례 안에 끝내지 못함") + " → 코드 묶음으로 대신", tr)
        return dict(r, ai_log=log)
    return _done(sc, final, log, "AI 에이전트", note, tr, code=code)


if __name__ == "__main__":   # python -X utf8 -m w07.rule_agent [--code]
    import sys

    from . import policy_spec as PS
    if "--code" in sys.argv:
        config.AI_MODE = "가짜"
    ex = HR.Exam(PS.SPEC_C)
    tr = HT.traces(ex)
    res = agent(ex, tr)
    print(f"[{PS.SPEC_C['label']}] {res['source']} {res['note']}")
    for z in res["bundles"]:
        print(f"\n  {'★ ' if z['recommend'] else ''}{z['name']} ({z['kind']}) — 전체 잘못 잡음 {len(z['wrong'])}곳 {z['wrong']} · 남은 이득 {z['left_share']:.0%}"
              + (f" · 규칙 없는 구멍 {z['uncovered']}" if z["uncovered"] else "") + (f" ⚠{z['violations']}" if z["violations"] else ""))
        for r in z["rules"]:
            print(f"     {r['hole']}: {r['caught']}/{r['n']} ({r['share']:.0%}) · 잘못 {len(r['wrong'])} — {r['say']}")
        print(f"     이유: {z['why']}")
    for z in res.get("code") or []:
        print(f"  비교 코드 묶음 {z['kind']}: 전체 잘못 잡음 {len(z['wrong'])}곳 · 남은 이득 {z['left_share']:.0%}")
    for l in res["log"] + res.get("ai_log", []):
        print(f"  [{l['차례']}] {l['행동']}: {l['결과']}")
