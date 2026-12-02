"""AI 부서 신호 종합 판단 (11/27, 발표 기능 카드 01 · 주요 문제 ②).

흐름: 코드가 판단 단위(관련자 그룹은 묶어서 한 번, 나머지는 대리점 하나)마다 부서별 칸에 '사실'만 모은다
→ AI가 규칙 없이 칸을 함께 읽고 종합 위험(낮음/주의/높음)·이유·부서별 할 일을 낸다
→ 코드가 인용 줄·숫자·바닥선을 검사한다 → 할 일은 각 부서가 이미 가진 업무의 'AI 확인할 점'으로 자동 전달된다.

- 칸 구조: DEPT_CARDS에 부서별 함수를 등록한다. 새 신호(B 확장)는 함수 안에 줄을 더하거나 함수를 하나 더 등록하면 된다.
- 칸에는 판단 규칙을 넣지 않는다. notable은 AI가 없을 때 쓰는 규칙 문장(대체)과 AI에 보낼 단위 고르기에만 쓴다.
- 바닥선: 규칙 판정 표시(영업임원 결재·채권 협의·입금 정황·정보 변경 보류·대상 아님)가 있으면 '주의'보다 낮출 수 없다.
- 상한: 결재 결정(승인·보류 등)은 내지 않는다. 위험 수준과 확인할 일만 낸다(M4·M7). 정황은 부정 판단이 아니다(M6).
- 계좌 사용 사유처럼 대리점에 묻는 일은 영업지원팀(소명)으로 보낸다(11/27 사용자 결정). 회계팀 칸은 입금 기록 사실만.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional

from . import config, engine, verify

PROMPT_VERSION = "s1-20261127"
LEVELS = ["낮음", "주의", "높음"]
DEPT_SALES, DEPT_MASTER, DEPT_AR, DEPT_ACC, DEPT_IC, DEPT_FLOW = "영업지원팀", "마스터관리", "채권관리팀", "회계팀", "내부통제", "업무 흐름"
TASK_DEPTS = [config.TEAM_SALES_SUPPORT, config.TEAM_AR, config.TEAM_MASTER, "회계팀", "내부통제담당"]
FLOOR_FLAGS = {engine.FLAG_EXEC, engine.FLAG_AR, engine.FLAG_DEPOSIT, engine.FLAG_HOLD, engine.FLAG_INELIGIBLE}
AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+")
NEAR_LOW = 1_500_000   # [가정] 한도 근접 하한 (Y2: 150만~200만원 13건 중 6건이 G-01)
NEAR_MONTHS = 3        # [가정] 한도 근접 달이 이만큼 이상이면 눈에 띄는 줄(규칙 문장용)


# ---------------------------------------------------------------- 1. 부서별 칸 (사실만)

def _sales(ctx: dict) -> list[tuple[str, bool]]:
    u, out = ctx["unit"], []
    total = sum(c["amount"] for c in u["claims"])
    out.append((f"{ctx['period']} 장려금 {len(u['claims'])}건 {total:,}원", False))
    g = ctx.get("group")
    if g:
        out.append((f"그룹 월 합산 {g['group_sum']:,}원 → {g['required_approver']} 결재",
                    g["required_approver"] == config.TEAM_SALES_EXEC))
    med = ctx["hist"].get("전체 장려율 중앙값%")
    for aid in u["members"]:
        row = ctx["rows"].get(aid) or {}
        rates = [r for r in row.get("회차", [])]
        now = [r["장려율%"] for r in rates if r["이번 결재 대상"] and r["장려율%"] is not None]
        before = [r["장려율%"] for r in rates if not r["이번 결재 대상"] and r["장려율%"] is not None]
        if now and before:
            out.append((f"{aid} 장려율 {now[0]}% (이전 {min(before)}~{max(before)}%, 전체 중앙값 {med}%)", False))
        for r in rates:
            if r["원본 상태"] == engine.STATUS_REJECTED:
                out.append((f"{aid} {r['월']} 원본 반려 ({r['장려금 번호']})", True))
        # 11/27 한도 근접도: 월 장려금이 200만원 바로 아래(150만~200만원)인 달 (쪼개기 정황 Y2, [가정] 3개월 이상이면 눈에 띔)
        near = [r["월"][5:] for r in rates if NEAR_LOW <= r["장려금"] <= engine.THRESHOLD_KRW]
        if near:
            out.append((f"{aid} 한도 바로 아래(150만~200만원) {len(near)}개월 ({'·'.join(near)}월)", len(near) >= NEAR_MONTHS,
                        len(near) < NEAR_MONTHS))  # 12/02 1~2개월은 약한 신호 (다른 부서 신호와 겹칠 때만 본다)
    # 11/27 장려율 추세: 그룹이면 구성원 전체 1~6월 범위를 전체 중앙값과 나란히 (Y1)
    if ctx.get("group"):
        allr = [r["장려율%"] for aid in u["members"] for r in (ctx["rows"].get(aid) or {}).get("회차", []) if r["장려율%"] is not None]
        if allr:
            out.append((f"그룹 장려율 1~6월 {min(allr)}~{max(allr)}% (전체 중앙값 {med}%)", False))
    return out


def _master(ctx: dict) -> list[tuple[str, bool]]:
    u, out = ctx["unit"], []
    g = ctx.get("group")
    if g:
        for lk in g.get("links") or []:
            out.append((f"관련자 연결 {lk}", True))
        if not g.get("links"):
            out.append((f"관련자 그룹 {', '.join(g['members'])} (식별정보 2개 이상 같음)", True))
    for aid in u["members"]:
        row = ctx["rows"].get(aid) or {}
        for ch in row.get("마스터 변경", []):
            out.append((f"{aid} {ch['적용일']} {'·'.join(ch['바뀐 항목'])} 변경", True))
        for p in row.get("관계 후보", []):
            out.append((f"{aid}와 {p['상대 대리점']} {'·'.join(p['같은 항목'])}만 같음 (그룹 아님)", True))
    flags = ctx["flags"]
    if engine.FLAG_HOLD in flags:
        out.append(("식별정보 변경 뒤 소명 전 (R9 보류)", True))
    if engine.FLAG_INELIGIBLE in flags:
        out.append(("장려금 대상 아님으로 등록된 대리점 건", True))
    return out


def _ar(ctx: dict) -> list[tuple[str, bool]]:
    out = []
    for aid in ctx["unit"]["members"]:
        a = (ctx["rows"].get(aid) or {}).get("채권")
        if not a:
            continue
        # 12/02 채권 기준 하나(verify.ar_flags): 눈에 띔 = 90일 초과(오늘·지급일)·규모 큼 / 약한 신호 = 지급일 근접·10배 이상
        out.append((f"{aid} 미회수 {a['미회수 합계']:,}원 · 최대 연체 {a['최대 연체일']}일 · 지급일 기준 {a['지급일 기준 최대 연체일']}일"
                    f" · 장려금의 {a['이번 장려금 대비 배수']}배 · 회수율 {a['회수율%']}%", verify.ar_notable(a), verify.ar_weak(a)))
        rc = (ctx.get("recon") or {}).get(aid)
        if rc and (rc["차이 건수"] or rc["날짜 안 맞는 입금"]):  # A6 (11/27): 입금·채권 대사 차이 (X4·X5), 정황만
            out.append((f"{aid} 입금·채권 대사 차이 {rc['차이 건수']}건 (입금 기록 없는 회수 {rc['입금 기록 없음']}건, "
                        f"날짜 안 맞는 입금 {rc['날짜 안 맞는 입금']}건) · 입금 파일은 일부 기록", False))
        out += card_lines(aid, (ctx.get("card_ref") or {}).get(aid))
    return out


# 11/29 결재 화면 중복 줄이기: 눈에 띄는 줄 중 규칙 판정·AI 확인할 점이 이미 보여 주는 것은 '같음', 나머지는 '새로 알게 된 것'
_RULE_SHOWN = ("영업임원 결재", "관련자 연결", "관련자 그룹", "R9 보류", "장려금 대상 아님", " 계좌에서", "다른 대리점 계좌 입금")  # 판정 표시·결재 요약에 이미 있음
_AI_SHOWN = {"원본 반려": {"지난 회차 처리 결과"}, " 변경": {"마스터 변경", "관계 위험"},
             "(그룹 아님)": {"관계 위험"}, " 미회수 ": {"시점 위험", "규모 위험"}}
_AID = re.compile(r"^(D-\d{3})")


def split_new(unit: dict, ai_kinds: dict[str, set], overdue: set) -> tuple[list[dict], list[dict]]:
    """부서 칸의 눈에 띄는 줄을 (새로 알게 된 것, 판정·AI와 같은 것)으로 나눈다. 판단은 없고 출처만 맞춰 본다.
    ai_kinds: 대리점 → 이 결재의 AI 확인할 점 종류 / overdue: 규칙(R7)이 90일 초과 연체로 표시한 대리점."""
    new, same = [], []
    for dept, ls in unit["cards"].items():
        for l in ls:
            if not l["notable"]:
                continue
            text, m = l["text"], _AID.match(l["text"])
            aid = m.group(1) if m else None
            covered = any(k in text for k in _RULE_SHOWN)
            if not covered and aid:
                if " 미회수 " in text and aid in overdue:
                    covered = True
                for k, kinds in _AI_SHOWN.items():
                    if k in text and ai_kinds.get(aid, set()) & kinds:
                        covered = True
            (same if covered else new).append(dict(l, dept=dept))
    return new, same


def card_lines(aid: str, ref: Optional[dict]) -> list[tuple[str, bool]]:
    """11/29 채권 카드 참고 줄 (사실만): 카드 지표 · 카드 예외 · 회수 계획 이행 · 채권 검토 결과.
    눈에 띄는 줄은 '약속을 안 지킴(회수 계획 미이행·일부 이행)'과 '채권 검토 보류·확인 대기'뿐. 나머지는 참고."""
    if not ref:
        return []
    out = []
    n = ref.get("신규 연체") or {}
    out.append((f"{aid} 채권 카드: 연체율 {ref.get('연체율%')}% · 장기연체율 {ref.get('장기연체율%')}%"
                f" · 6월 새로 90일 초과 {n.get('6월 새로 90일 초과', 0):,}원 · 30일 안에 90일 초과 예정 {n.get('30일 안에 90일 초과 예정', 0):,}원",
                False))
    ex = ref.get("예외") or []
    if ex:
        out.append((f"{aid} 채권 카드 예외: " + " / ".join(e["사실"] for e in ex),
                    any(e["종류"].startswith("회수 계획") for e in ex)))
    r = ref.get("검토 결과")
    if r:
        out.append((f"{aid} 채권 검토 결과: {r['결과']}" + (f" · {r['설명']}" if r.get("설명") else ""),
                    r["결과"].startswith(("보류", "확인 대기"))))
    return out


def _acc(ctx: dict) -> list[tuple[str, bool]]:
    out, members, seen = [], set(ctx["unit"]["members"]), set()
    for d in ctx["deposits"]:
        if d["payer"] in members or set(d["account_owners"]) & members:
            if d.get("요약"):  # 11/30 C21: 입금한 대리점마다 요약 한 줄 (건수·달·비중·계좌 주인·그룹 안/밖·반복)
                if d["요약"] not in seen:
                    seen.add(d["요약"])
                    out.append((d["요약"], True))
                continue
            out.append((f"{d['deposit_id']} {d['payer']} 입금 {d['amount']:,}원이 {'·'.join(d['account_owners'])} 계좌에서", True))
    for aid in sorted(members):
        n = ctx["deposit_count"].get(aid, 0)
        out.append((f"{aid} 입금 파일 기록 {n}건", False))
    return out


def _ic(ctx: dict) -> list[tuple[str, bool]]:
    g = ctx.get("group")
    if g and g.get("gap_count"):
        return [(f"1~5월 영업지원팀 전결 {g['gap_count']}건 {g['gap_amount']:,}원 (현재 마스터 기준 권한 미달, 사후검토)", True)]
    return []


def _flow(ctx: dict) -> list[tuple[str, bool]]:
    out = []
    for w in ctx["open_works"]:
        late = bool(w["due_date"]) and w["due_date"] < ctx["today"]
        out.append((f"{w['kind']} {w['work_id']} 열림 · 담당 {w['assignee']} · 기한 {w['due_date'] or '-'}"
                    + (" (기한 지남)" if late else ""), late))
    return out


# 칸 구조: (부서 칸 이름, 줄 만드는 함수). 새 신호는 여기에 등록한다.
DEPT_CARDS: list[tuple[str, Callable[[dict], list[tuple[str, bool]]]]] = [
    (DEPT_SALES, _sales), (DEPT_MASTER, _master), (DEPT_AR, _ar), (DEPT_ACC, _acc), (DEPT_IC, _ic), (DEPT_FLOW, _flow)]


def collect(claims: list[dict], groups: list[dict], deposits: list[dict], hist: dict, open_works: Callable[[list[str]], list],
            deposit_count: dict[str, int], today: str, this_work: str, recon: Optional[dict] = None,
            card_ref: Optional[dict] = None) -> dict:
    """판단 단위별 부서 칸. 결과: {"단위": [{unit, members, rebate_ids, floor, cards: {부서: [{id, text, notable}]}}]}"""
    rows = {r["대리점"]: r for r in hist.get("대리점 이력", [])}
    period = max((c["period"] for c in claims), default="")
    gmap = {g["group_id"]: g for g in groups}
    units: dict[str, dict] = {}
    for c in claims:
        key = c["group_id"] or c["agency_id"]
        u = units.setdefault(key, {"unit": key, "members": [], "claims": []})
        u["claims"].append(c)
        if c["agency_id"] not in u["members"]:
            u["members"].append(c["agency_id"])
    out = []
    for key in sorted(units):
        u = units[key]
        if key in gmap:
            u["members"] = list(gmap[key]["members"])
        rids = [c["rebate_id"] for c in u["claims"]]
        flags = {f for c in u["claims"] for f in c["flags"]}
        works = [w for w in open_works(rids) if w["work_id"] != this_work]
        ctx = {"unit": u, "group": gmap.get(key), "rows": rows, "hist": hist, "period": period, "flags": flags,
               "deposits": deposits, "deposit_count": deposit_count, "open_works": works, "today": today, "recon": recon,
               "card_ref": card_ref or {}}
        cards, n = {}, 0
        for dept, fn in DEPT_CARDS:
            lines = []
            for text, notable, *rest in fn(ctx):  # 12/02 셋째 값 = 약한 신호(기준 아래·근처), 없으면 False
                n += 1
                lines.append({"id": f"{key}#{n}", "text": text, "notable": notable, "weak": bool(rest and rest[0]) and not notable})
            if lines:
                cards[dept] = lines
        out.append({"unit": key, "members": u["members"], "rebate_ids": rids,
                    "floor": "주의" if flags & FLOOR_FLAGS else "낮음", "cards": cards})
    return {"단위": out}


def _lines(u: dict) -> list[dict]:
    return [dict(l, dept=d) for d, ls in u["cards"].items() for l in ls]


def signal_depts(u: dict, weak: bool = True) -> list[str]:
    """12/02 신호가 있는 부서 칸 (눈에 띄는 줄, weak=True면 약한 신호 줄도). 겹침 = 서로 다른 부서 2개 이상."""
    return [d for d in TASK_ORDER if any(l["notable"] or (weak and l.get("weak")) for l in u["cards"].get(d, []))]


def combo_map(facts_json: str, result_json: str) -> dict:
    """12/02 부서 신호 겹침 (화면 공통: Streamlit·Flask·적재 판정표가 같은 기준을 쓴다). 코드 판정:
    신호가 서로 다른 부서 2곳 이상이고 그중 하나 이상은 눈에 띄는 신호, 또는 약한 신호만 2곳 이상인데 AI 종합이 '주의' 이상.
    돌려줌: {대리점: {depts, strong, weak, level, why}} — depts·strong·weak는 부서 칸 이름."""
    fu = {u["unit"]: u for u in (json.loads(facts_json or "{}").get("단위") or [])}
    out = {}
    for r in json.loads(result_json or "[]"):
        u = fu.get(r.get("unit"))
        if not u:
            continue
        anyd, strong = signal_depts(u), signal_depts(u, weak=False)
        if len(anyd) >= 2 and (strong or r.get("level") != "낮음"):
            for a in u["members"]:
                out[a] = {"depts": anyd, "strong": strong, "weak": [d for d in anyd if d not in strong],
                          "level": r.get("level"), "why": r.get("why", "")}
    return out


def is_signal(l: dict) -> bool:
    return bool(l.get("notable") or l.get("weak"))


def ai_input(facts: dict) -> list[dict]:
    """AI에 보낼 단위: 눈에 띄는 줄이 있거나 바닥선이 '주의'인 단위, 그리고 12/02부터 약한 신호라도 서로 다른 부서 2곳 이상에
    걸친 단위(하나하나는 기준 아래지만 모이면 볼 것). 나머지는 코드가 '낮음'. notable·weak 표시는 보내지 않는다."""
    keep = [u for u in facts["단위"] if u["floor"] != "낮음" or any(l["notable"] for l in _lines(u))
            or len(signal_depts(u)) >= 2]
    return [{"unit": u["unit"], "members": u["members"], "규칙 바닥선": u["floor"],
             "부서 칸": {d: [{"id": l["id"], "사실": l["text"]} for l in ls] for d, ls in u["cards"].items()}} for u in keep]


# ---------------------------------------------------------------- 2. 규칙 문장 (AI 미연결·실패 대체)

FAKE_TASK = {DEPT_SALES: (config.TEAM_SALES_SUPPORT, "지난 회차 반려 사유·결재 근거 확인"),
             DEPT_MASTER: (config.TEAM_SALES_SUPPORT, "관계·정보 변경 사유 소명 확인"),
             DEPT_AR: (config.TEAM_AR, "회수 계획·상계안 확인"),
             DEPT_ACC: (config.TEAM_SALES_SUPPORT, "다른 대리점 계좌 입금 사유 확인 (소명 질문)"),
             DEPT_IC: (config.TEAM_SALES_SUPPORT, "1~5월 권한 미달 사후검토 진행 확인"),
             DEPT_FLOW: (config.TEAM_SALES_SUPPORT, "기한 지난 업무 확인")}


TASK_ORDER = [DEPT_ACC, DEPT_MASTER, DEPT_AR, DEPT_SALES, DEPT_IC, DEPT_FLOW]  # 대체 문장에서 할 일 고르는 순서 (최대 3개)


def fake_unit(u: dict) -> dict:
    """겹침만 본다: 3개 부서 이상 = 높음, 2개 = 주의, 1개 = 그 부서가 이미 처리 중이라 바닥선 그대로(할 일 없음).
    12/02: 약한 신호(기준 아래·근처)도 다른 부서와 겹치면 센다. 단, 높음은 눈에 띄는 신호만 3개 부서 이상일 때."""
    hit = signal_depts(u)
    strong = signal_depts(u, weak=False)
    level = "높음" if len(strong) >= 3 else "주의" if len(hit) >= 2 else "낮음"
    level = max(level, u["floor"], key=LEVELS.index)
    cites = [l["id"] for l in _lines(u) if is_signal(l)]
    why = (f"부서 신호 겹침: {' · '.join(hit)} → 함께 확인 필요" if len(hit) >= 2 else
           f"{hit[0]} 신호 하나 (해당 부서 처리)" if hit else "부서 신호 없음")
    tasks, seen = [], set()
    for d in (hit if len(hit) >= 2 else []):
        dept, task = FAKE_TASK[d]
        if (dept, task) not in seen and len(tasks) < 3:
            seen.add((dept, task))
            tasks.append({"dept": dept, "task": task, "cites": [l["id"] for l in u["cards"][d] if is_signal(l)]})
    return {"unit": u["unit"], "level": level, "why": why, "cites": cites, "tasks": tasks, "source": "규칙 문장"}


# ---------------------------------------------------------------- 3. AI (Gemini) 지시문·형식

SYSTEM = """당신은 대리점 판매장려금 지급통제에서 여러 부서의 신호를 함께 읽는 검토자입니다. 담당자가 바로 읽을 한국어로 씁니다.
회사 규칙(금액 기준, 관련자 그룹 합산, 90일 초과 연체 등)은 이미 코드가 판정했습니다.
지금 회사의 문제는 부서마다 자기 신호만 보고 처리해, 한 대리점(또는 관련자 그룹)에 신호가 겹쳐도 아무도 함께 보지 않는 것입니다.

[재료]
- 판단 단위마다 '부서 칸'(영업지원팀 · 마스터관리 · 채권관리팀 · 회계팀 · 내부통제 · 업무 흐름)에 사실이 한 줄씩 있습니다. 줄마다 id가 있습니다.
- '규칙 바닥선'은 규칙 판정으로 정해진 최소 수준입니다. 이보다 낮게 내지 않습니다.

[할 일]
- 단위마다 칸을 함께 읽고 종합 위험 수준(낮음 / 주의 / 높음)을 스스로 판단합니다. 정해진 공식은 없습니다.
  서로 다른 부서의 신호가 같은 단위에 겹치는지, 한 신호가 다른 신호를 설명하거나 키우는지 봅니다.
- why: 이유를 요약체(명사형 끝맺음) 1~2줄로. 어느 부서 신호가 어떻게 겹치는지 씁니다.
- cites: 이유에 쓴 줄 id. 칸에 없는 id는 쓰지 않습니다.
- tasks: 결재 전에 확인할 일을 부서별로(최대 3개). dept는 목록에서 고릅니다.
  대리점에 물어야 하는 일(계좌 사용 사유, 관계, 정보 변경 사유)은 영업지원팀(소명 질문)으로 보냅니다.
  채권 회수·상계는 채권관리팀으로 보냅니다. task는 '~ 확인'으로 끝냅니다. cites도 붙입니다.

[쓰는 법]
- 칸에 있는 숫자·번호(D-, G-, RB-, DP-, AR-, CO-)만 씁니다. 새 숫자를 계산하지 않습니다.
- '부정', '횡령', '사기', '과다 지급', '불법' 같은 단정 표현을 쓰지 않습니다. 정황은 정황으로만 씁니다.
- 승인·보류·반려 같은 결재 결정은 추천하지 않습니다(결정은 결재권자).
- 의미 있는 겹침이 없으면 '낮음'(바닥선이 '주의'면 '주의')과 짧은 이유를 냅니다. 억지로 위험을 만들지 않습니다.
- '검사 지적'이 함께 오면 그 지적을 모두 고쳐 다시 씁니다."""


def schema(units: list[str]) -> dict:
    arr = {"type": "array", "items": {"type": "string"}}
    return {"type": "object", "properties": {"units": {"type": "array", "items": {"type": "object", "properties": {
        "unit": {"type": "string", "enum": units}, "level": {"type": "string", "enum": LEVELS},
        "why": {"type": "string"}, "cites": arr,
        "tasks": {"type": "array", "items": {"type": "object", "properties": {
            "dept": {"type": "string", "enum": TASK_DEPTS}, "task": {"type": "string"}, "cites": arr},
            "required": ["dept", "task", "cites"]}}},
        "required": ["unit", "level", "why", "cites", "tasks"]}}}, "required": ["units"]}


# ---------------------------------------------------------------- 4. 코드 검사 (인용·숫자·단정·바닥선)

def _bad_words(text: str) -> bool:
    return any(not verify.NEGATION.search(text[m.end():m.end() + 12]) for m in verify.FORBIDDEN.finditer(text))


def _bad_numbers(text: str, allowed: str) -> list[str]:
    return [x for x in AMOUNT.findall(text) if x not in allowed]


def check(facts: dict, got) -> tuple[list[dict], list[dict]]:
    """AI 답 검사. 결과: (단위별 최종 판단 전체, 검사에서 고친·뺀 항목). 빠진 단위·틀린 단위는 규칙 문장으로 채운다."""
    by_unit = {u["unit"]: u for u in facts["단위"]}
    sent = {u["unit"] for u in ai_input(facts)}
    answers = {}
    for a in (got.get("units") if isinstance(got, dict) else None) or []:
        if isinstance(a, dict) and a.get("unit") in sent and a["unit"] not in answers:
            answers[a["unit"]] = a
    final, dropped = [], []
    for key, u in by_unit.items():
        fb = fake_unit(u)
        a = answers.get(key)
        if a is None:
            if key in sent and got is not None:
                dropped.append({"unit": key, "why": "AI 답에 없는 단위 → 규칙 문장"})
            final.append(fb if key in sent else dict(fb, source="코드(신호 없음)"))
            continue
        ids = {l["id"] for l in _lines(u)}
        text_all = " ".join(l["text"] for l in _lines(u)) + " " + " ".join(u["members"])
        cites = [c for c in a.get("cites") or [] if c in ids]
        if len(cites) < len(a.get("cites") or []):
            dropped.append({"unit": key, "why": "칸에 없는 줄 인용 제외"})
        level = a.get("level") if a.get("level") in LEVELS else "낮음"
        if LEVELS.index(level) < LEVELS.index(u["floor"]):
            dropped.append({"unit": key, "why": f"규칙 바닥선보다 낮음({level}) → {u['floor']}"})
            level = u["floor"]
        why = str(a.get("why") or "")
        if level != "낮음" and not cites:
            dropped.append({"unit": key, "why": "근거 줄 없이 위험 판단 → 규칙 문장"})
            final.append(fb)
            continue
        if _bad_words(why) or _bad_numbers(why, text_all):
            dropped.append({"unit": key, "why": "이유에 단정 표현 또는 칸에 없는 숫자 → 규칙 문장 이유"})
            why = fb["why"]
        # 12/02 겹침 근거 검사: '겹침'이라고 쓰려면 인용한 신호 줄(눈에 띔·약한 신호)이 서로 다른 부서 2곳 이상이어야 한다
        # (예: 모든 대리점에 있는 '입금 파일 기록 n건'은 신호가 아니라 겹침 근거가 못 된다)
        sig_dept = {l["id"]: l["dept"] for l in _lines(u) if is_signal(l)}
        if "겹" in why and len({sig_dept[c] for c in cites if c in sig_dept}) < 2:
            dropped.append({"unit": key, "why": "겹침이라 썼지만 인용한 신호 줄이 한 부서뿐 → 규칙 문장 이유"})
            why = fb["why"]
        tasks = []
        for t in a.get("tasks") or []:
            task = str(t.get("task") or "")
            if t.get("dept") not in TASK_DEPTS or not task or _bad_words(task) or _bad_numbers(task, text_all):
                dropped.append({"unit": key, "why": f"할 일 제외: {task[:40]}"})
                continue
            tasks.append({"dept": t["dept"], "task": task, "cites": [c for c in t.get("cites") or [] if c in ids]})
        final.append({"unit": key, "level": level, "why": why, "cites": cites, "tasks": tasks[:3], "source": "AI"})
    return final, dropped


# ---------------------------------------------------------------- 5. 실행 (가짜 / Gemini + 저장한 답)

def judge(facts: dict, call: Optional[Callable] = None) -> dict:
    """결과: {status, model, key, units: [...], dropped: [...]}. AI가 없거나 실패하면 규칙 문장(결재는 그대로 진행)."""
    from . import ai  # 순환 참조 피함
    inp = ai_input(facts)
    model = f"Gemini {config.GEMINI_MODEL}"
    key = verify.cache_key("부서 신호 종합", {"units": inp, "_prompt": PROMPT_VERSION}, model)
    if config.AI_MODE != "gemini" or not inp:
        units, _ = check(facts, None)
        return {"status": "규칙 문장" if inp else "신호 없음", "model": "-", "key": key, "units": units, "dropped": []}
    path = config.AI_CACHE_DIR / f"{key}.json"
    if path.exists():
        got, status = json.loads(path.read_text(encoding="utf-8"))["answer"], "저장한 답"
    else:
        call = call or ai._call
        prompt = json.dumps({"판단 단위": inp}, ensure_ascii=False, sort_keys=True)
        try:
            got = call(SYSTEM, prompt, schema([u["unit"] for u in inp]))
            _, bad = check(facts, got)
            if bad:  # 지적이 있으면 한 번 다시 쓰게 하고, 지적이 줄었을 때만 바꾼다
                try:
                    second = call(SYSTEM, json.dumps({"판단 단위": inp, "검사 지적": [b["why"] for b in bad]},
                                                     ensure_ascii=False, sort_keys=True), schema([u["unit"] for u in inp]))
                    if len(check(facts, second)[1]) < len(bad):
                        got = second
                except Exception:  # noqa: BLE001
                    pass
        except Exception as e:  # noqa: BLE001 — 실패해도 결재는 그대로 진행
            units, _ = check(facts, None)
            return {"status": "실패", "model": model, "key": key, "units": units, "dropped": [], "error": type(e).__name__}
        status = "AI"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "부서 신호 종합", "model": model, "prompt": PROMPT_VERSION, "answer": got},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    units, dropped = check(facts, got)
    return {"status": status, "model": model, "key": key, "units": units, "dropped": dropped}


# ---------------------------------------------------------------- 6. 각 부서 업무로 자동 전달 (읽을 때 계산)

def deliveries(store, work_id: str) -> list[dict]:
    """이 업무에 자동으로 들어온 할 일(다른 결재의 부서 신호 종합에서 온 것 포함).
    대상: 영업지원팀·영업임원 = 그 결재 / 채권관리팀 = 그 건의 열린 채권 협의 / 그 밖 = 그 부서의 열린 업무.
    담당 업무가 없으면 원래 결재에 '담당 업무 없음'으로 남긴다."""
    out = []
    latest = store.q("SELECT s.* FROM ai_signal s JOIN (SELECT work_id, MAX(signal_id) m FROM ai_signal GROUP BY work_id) x "
                     "ON s.signal_id = x.m ORDER BY s.work_id")
    for row in latest:
        src = row["work_id"]
        facts = {u["unit"]: u for u in json.loads(row["facts_json"])["단위"]}
        for u in json.loads(row["result_json"]):
            for t in u["tasks"]:
                target, waiting = _target(store, src, t["dept"], facts[u["unit"]]["rebate_ids"])
                if target == work_id:
                    out.append({"from": src, "signal_id": row["signal_id"], "unit": u["unit"], "level": u["level"],
                                "dept": t["dept"], "task": t["task"], "why": u["why"], "waiting": waiting,
                                "source": u.get("source", "")})
    return out


def _target(store, src: str, dept: str, rids: list[str]) -> tuple[str, bool]:
    if dept in (config.TEAM_SALES_SUPPORT, config.TEAM_SALES_EXEC):
        return src, False
    for rid in rids:
        for w in store.open_works_of_claim(rid):
            if w["assignee"] == dept and w["work_id"] != src:
                return w["work_id"], False
    return src, True
