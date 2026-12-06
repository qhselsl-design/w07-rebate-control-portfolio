"""화면에 보여 줄 값 모으기 (판단하지 않고, 저장된 규칙 판정·AI 결과·작업 상태를 읽기만 한다)."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date

from w07 import config, ui
from w07.enums import OPEN_WORK, WorkKind
from w07.workflow import add_bdays, allowed_decisions, final_approver

PERIOD = "2026-06"
WEEK = "월화수목금토일"
ROLES = [config.TEAM_SALES_SUPPORT, config.TEAM_SALES_EXEC, config.TEAM_AR, config.TEAM_MASTER, "회계팀"]
MENU = [("home", "업무 요약"), ("approvals", "결재"), ("inquiries", "소명"), ("ar", "채권 협의"),
        ("post", "사후검토"), ("history", "이력")]
KIND_MENU = {"승인": "approvals", "에스컬레이션": "approvals", "소명요청": "inquiries", "채권협의": "ar",
             "조건이행": "ar", "사후검토": "post"}
STAGE = {1: ("확인 표시", "amber"), 2: ("건별 조건", "orange"), 3: ("건별 보류", "red")}
DEPT = {"채권관리팀": ("채권", "orange"), "마스터관리": ("마스터", "purple"), "영업지원팀": ("영업", "blue"),
        "회계팀": ("회계", "teal"), "내부통제": ("내부통제", "red"), "업무 흐름": ("업무 흐름", "gray")}
OPEN = {str(x) for x in OPEN_WORK}


# ------------------------------------------------------------------ 글자 모양
def won(n) -> str:
    return f"{int(n or 0):,}원"


def num(n) -> str:
    return f"{int(n or 0):,}"


def md(iso) -> str:
    if not iso:
        return "—"
    d = iso if isinstance(iso, date) else date.fromisoformat(str(iso)[:10])
    return f"{d:%m-%d} ({WEEK[d.weekday()]})"


def rd(text) -> str:
    """번호 → 이름 (ui.readable). 저장값은 그대로 두고 보여 줄 때만."""
    return ui.readable(str(text or ""))


def initial(role: str) -> str:
    return {"영업지원팀": "영", "영업임원": "임", "채권관리팀": "채", "마스터관리담당": "마", "회계팀": "회"}.get(role, role[:1])


# ------------------------------------------------------------------ 작업
def detail(w) -> dict:
    return json.loads(w["detail"] or "{}")


def lines_of(s, wid: str) -> list:
    return s.active_lines(wid)


def amount_of(s, wid: str) -> tuple[int, int]:
    ls = s.active_lines(wid)
    return len(ls), sum(s.claim(l["rebate_id"])["amount"] for l in ls)


def finding(s, wid: str) -> tuple[list, dict]:
    """AI가 찾은 확인할 점(가장 최근)과 AI 최종 추천."""
    r = s.one("SELECT * FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))
    if not r:
        return [], {}
    return json.loads(r["findings_json"] or "[]"), json.loads(r["final_json"] or "{}")


def review(s, wid: str):
    r = s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
    if not r:
        return None
    raw = json.loads(r["raw_json"] or "{}")
    return {"rec": r["recommendation"], "source": r["source"], "verdict": r["verdict"], "fact": r["fact_conf"],
            "conf": r["rec_conf"], "summary": raw.get("summary", ""), "bullets": raw.get("bullets") or [],
            "brief": raw.get("brief") or {}, "ai_id": r["ai_id"]}


def signals(s, wid: str, members: set | None = None) -> list[dict]:
    """AI 부서 신호 종합: 판단 단위별 결과 + 부서별 눈에 띄는 사실 (주의 이상만)."""
    r = s.one("SELECT * FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))
    if not r:
        return []
    units = json.loads(r["result_json"] or "[]")
    facts = {u.get("unit") or u.get("id"): u for u in (json.loads(r["facts_json"] or "{}").get("단위") or [])}
    out = []
    for u in units:
        if u.get("level") in (None, "낮음"):
            continue
        f = facts.get(u["unit"], {})
        depts = []
        for dname, cards in (f.get("cards") or {}).items():
            notes = [c["text"] for c in cards if c.get("notable")]
            if notes:
                lab, color = DEPT.get(dname, (dname, "gray"))
                depts.append({"dept": dname, "label": lab, "color": color, "notes": notes})
        out.append({"unit": u["unit"], "label": ui.glabel(u["unit"]) if u["unit"].startswith("G-") else rd(u["unit"]),
                    "level": u["level"], "why": u.get("why", ""), "tasks": u.get("tasks") or [], "source": u.get("source", ""),
                    "depts": depts})
    order = {"높음": 0, "주의": 1}
    return sorted(out, key=lambda x: order.get(x["level"], 2))


def combos(s, wid: str) -> dict:
    """12/02 부서 신호 겹침 (Streamlit app.py와 같은 기준, 코드 판정): 신호가 서로 다른 부서 2곳 이상이고
    그중 하나 이상은 눈에 띄는 신호, 또는 약한 신호만 2곳 이상인데 AI 종합이 '주의' 이상. 돌려줌: {대리점: {depts, weak, level, why}}."""
    from w07 import signals as sig
    r = s.one("SELECT facts_json, result_json FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))
    if not r:
        return {}
    lab = lambda d: DEPT.get(d, (d, "gray"))[0]
    return {a: dict(c, depts=[lab(d) for d in c["depts"]], weak=[lab(d) for d in c["weak"]])
            for a, c in sig.combo_map(r["facts_json"], r["result_json"]).items()}


def handoffs(s, wid: str) -> list[dict]:
    """12/02 다른 부서에서 넘어온 확인할 일 (부서 신호 종합 → 각 부서 열린 업무로 자동 전달, Streamlit과 같은 signals.deliveries).
    신호가 아니라 인계라서 결재 단위 요약을 없앤 뒤에도 남긴다 (핵심 확장 ② 인계 누락)."""
    from w07 import signals as sig
    out = []
    for x in sig.deliveries(s, wid):
        if x["level"] == "낮음":  # 종합 '낮음' 단위의 할 일은 결재 화면에 올리지 않음 (정보 줄이기, Streamlit과 같게)
            continue
        out.append({"level": x["level"], "dept": x["dept"], "task": x["task"], "from": x["from"],
                    "unit": ui.glabel(x["unit"]) if str(x["unit"]).startswith("G-") else rd(x["unit"]),
                    "waiting": x["waiting"], "own": x["from"] == wid})
    return out


def menu_of(w) -> str:
    return KIND_MENU.get(w["kind"], "approvals")


def summary(s, w, role: str, today: date) -> dict:
    d = detail(w)
    n, total = amount_of(s, w["work_id"])
    finds, final = finding(s, w["work_id"])
    due = w["due_date"]
    left = None
    if due and w["status"] in OPEN:
        left = (date.fromisoformat(due) - today).days
    return {"wid": w["work_id"], "kind": w["kind"], "name": ui.name(w), "headline": ui.headline(w), "todo": ui.todo(w),
            "assignee": w["assignee"], "status": w["status"], "open": w["status"] in OPEN, "due": due, "left": left,
            "n": n, "total": total, "ai_n": len({f.get("agency") for f in finds}), "mine": w["assignee"] == role,
            "approver": final_approver(w) if w["kind"] == "승인" else w["assignee"], "stage": d.get("단계"),
            "decision": w["decision"], "menu": menu_of(w), "final": final.get("decision")}


def works(s, kinds: tuple, role: str, today: date) -> list[dict]:
    marks = ",".join("?" * len(kinds))
    rows = s.q(f"SELECT * FROM work_item WHERE kind IN ({marks}) ORDER BY work_id", kinds)
    out = [summary(s, w, role, today) for w in rows]
    return sorted(out, key=lambda x: (not x["open"], not x["mine"], x["due"] or "9999", x["wid"]))


# ------------------------------------------------------------------ 업무 요약
def gaps(s, today: date, names: dict) -> list[dict]:
    """부서 사이 틈 (핵심 확장 ②): 전체 작업 상태를 훑어 '누가 무엇을 놓치고 있나'를 모은다.
    시스템 점검 결과이며 부정 판단이 아니다 (M6). 할 일은 각 담당 부서가 정한다."""
    out = []
    open_works = s.open_works()
    # ① 같은 대리점에 여러 부서 업무가 동시에 열려 있음
    by_ag = defaultdict(dict)
    for w in open_works:
        for l in s.active_lines(w["work_id"]):
            by_ag[s.claim(l["rebate_id"])["agency_id"]][w["assignee"]] = w
    for ag, depts in by_ag.items():
        if len(depts) >= 2:
            out.append({"tone": "amber", "who": names.get(ag, ag), "title": "여러 부서가 같은 대리점을 따로 처리 중",
                        "body": " · ".join(f"{dp}: {ui.name(w)}" for dp, w in depts.items()),
                        "wid": next(iter(depts.values()))["work_id"]})
    # ② 기한이 지났거나 2영업일 안에 끝나는 업무
    soon = add_bdays(today, 2)
    for w in open_works:
        if w["due_date"] and date.fromisoformat(w["due_date"]) <= soon:
            late = date.fromisoformat(w["due_date"]) < today
            out.append({"tone": "red" if late else "amber", "who": w["assignee"],
                        "title": "기한 경과" if late else f"기한 임박 ({md(w['due_date'])})",
                        "body": ui.name(w), "wid": w["work_id"]})
    # ③ 소명 요청서를 아직 보내지 않음 (지급이 막혀 있는데 대리점은 모름)
    for w in open_works:
        d = detail(w)
        if w["kind"] == "소명요청" and not d.get("발송일") and not d.get("replies"):
            out.append({"tone": "amber", "who": w["assignee"], "title": "소명 요청서 아직 안 보냄",
                        "body": ui.name(w), "wid": w["work_id"]})
    # ④ 지급예정인데 정보가 바뀐 대리점 (회계팀 이체 목록과 어긋날 수 있음)
    changed = {c.agency_id for c in s.processor.corrections}
    for c in s.q("SELECT * FROM claim WHERE status='지급예정'"):
        if c["agency_id"] in changed:
            out.append({"tone": "red", "who": "회계팀", "title": "지급예정 중 대리점 정보 변경",
                        "body": f"{names.get(c['agency_id'], c['agency_id'])} {won(c['amount'])} — 이체 계좌 다시 확인", "wid": None})
    seen, uniq = set(), []
    for g in out:
        k = (g["title"], g["body"])
        if k not in seen:
            seen.add(k)
            uniq.append(g)
    return uniq[:12]


def status_counts(s, period: str = PERIOD) -> list[tuple[str, int, int]]:
    rows = s.q("SELECT status, COUNT(*) n, SUM(amount) a FROM claim WHERE period_ym=? GROUP BY status ORDER BY n DESC", (period,))
    return [(r["status"], r["n"], r["a"]) for r in rows]


def flow(s, role: str, today: date) -> list[dict]:
    """업무 흐름: 판정 묶음 → 담당 부서 할 일 (이번 달 결재·작업)."""
    rows = s.q("SELECT * FROM work_item WHERE title LIKE ? AND kind IN ('승인','채권협의') ORDER BY work_id", (f"%{PERIOD}%",))
    out = []
    for w in rows:
        sm = summary(s, w, role, today)
        title = w["title"]
        tag = ("관련자", "rose") if "G-" in title else ("90일 초과 연체", "blue") if w["kind"] == "채권협의" else \
              ("부서 신호", "purple") if "신호" in title else ("표시 없음", "gray") if "통과" in title else ("예외", "red")
        act = {"상신": "상신"}.get(sm["stage"]) or ("채권 협의" if w["kind"] == "채권협의" else
                                                   "묶음 승인" if "통과" in title else
                                                   "건별 확인 후 승인" if "신호" in title else "예외 승인")  # 12/02 겹침 결재
        sm.update(tag=tag, act=act)
        out.append(sm)
    return out


# ------------------------------------------------------------------ 결재
def group_info(s, members: list[str], agencies: dict, names: dict) -> dict:
    """관계 근거: 구성원 정보와 서로 같은 항목, 월별 합산."""
    fields = [("representative", "대표자"), ("address", "주소"), ("bank_account", "정산계좌")]
    rows = []
    for m in members:
        a = agencies.get(m)
        rows.append({"id": m, "name": names.get(m, m), **{f: getattr(a, f, "") if a else "" for f, _ in fields}})
    same = {f: {v for v, c in Counter(r[f] for r in rows).items() if c > 1 and v} for f, _ in fields}
    pairs = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            m = [lab for f, lab in fields if a[f] and a[f] == b[f]]
            pairs.append({"a": a["name"], "b": b["name"], "matched": m})
    marks = ",".join("?" * len(members))
    months = [(r["period_ym"], r["a"]) for r in
              s.q(f"SELECT period_ym, SUM(amount) a FROM claim WHERE agency_id IN ({marks}) GROUP BY period_ym ORDER BY period_ym",
                  members)]
    peak = max([a for _, a in months] + [config.LIMIT_KRW if hasattr(config, "LIMIT_KRW") else 2_000_000])
    return {"rows": rows, "same": same, "pairs": pairs, "months": months, "peak": peak}


def approval(s, w, role: str, today: date, names: dict, agencies: dict) -> dict:
    wid = w["work_id"]
    d = detail(w)
    lines = s.active_lines(wid)
    finds, final = finding(s, wid)
    items = {i.get("rebate_id"): i for i in final.get("items") or [] if i.get("rebate_id")}
    by_ag = defaultdict(list)
    for f in finds:
        by_ag[f.get("agency")].append(f)
    rows, groups = [], set()
    cmb = combos(s, wid)  # 12/02 부서 신호 겹침 (건마다 표시, 결재 단위 '부서 신호 종합' 칸은 없앰)
    for l in lines:
        c = s.claim(l["rebate_id"])
        e = s.claim_eval(l["rebate_id"])
        flags = [x.strip() for x in (e["flags"] or "").split(",") if x.strip()]
        it = items.get(l["rebate_id"])
        stage = (it or {}).get("stage")
        if e["group_id"]:
            groups.add(e["group_id"])
        cond = (it or {}).get("condition") or ""
        if stage == 2 and cond not in config.CONDITION_OPTIONS:
            cond = config.AR_PLAN_CHECK if "채권" in json.dumps(by_ag.get(c["agency_id"], []), ensure_ascii=False) \
                else config.CONDITION_OPTIONS[2]
        pick = {3: "보류", 2: "조건"}.get(stage, "통과")
        rows.append({"rid": l["rebate_id"], "ag": c["agency_id"], "name": names.get(c["agency_id"], c["agency_id"]),
                     "amount": c["amount"], "flags": ui.flags(", ".join(flags)) if flags else "", "group": e["group_id"],
                     "gsum": e["group_sum"], "overdue": e["overdue_ar"], "status": c["status"],
                     "stage": stage, "stage_label": STAGE.get(stage, ("", ""))[0], "stage_color": STAGE.get(stage, ("", "gray"))[1],
                     "finds": by_ag.get(c["agency_id"], []), "pick": pick, "cond": cond, "result": l["result"],
                     "combo": cmb.get(c["agency_id"])})
    for r in rows:  # 12/02 채권 신호 단독 + AI 처리 '확인 표시'까지 → 채권관리팀 참고 (확인 필수 아님, Streamlit과 같은 기준)
        kinds = {f.get("kind") for f in r["finds"]}
        r["ar_ref"] = bool(kinds) and kinds <= {"규모 위험", "시점 위험"} and (r["stage"] or 1) <= 1 and not r["combo"]
    rows.sort(key=lambda r: (not r["combo"], -(r["stage"] or 0), -r["amount"]))
    flagged = [r for r in rows if r["finds"] or r["stage"] or r["combo"]]
    calm = [r for r in rows if not (r["finds"] or r["stage"] or r["combo"])]
    group_mode = final_approver(w) == config.TEAM_SALES_EXEC and len(groups) == 1
    gi = None
    if groups and len(groups) == 1:
        g = next(iter(groups))
        mem = [m.strip() for m in (s.claim_eval(lines[0]["rebate_id"])["group_members"] or "").split(",") if m.strip()]
        gi = dict(group_info(s, mem, agencies, names), gid=g, label=ui.glabel(g))
    rv = review(s, wid)
    allowed = [x.value for x in allowed_decisions(w)] if w["status"] in OPEN else []
    n, total = len(rows), sum(r["amount"] for r in rows)
    return {"w": w, "d": d, "rows": rows, "flagged": flagged, "calm": calm, "calm_total": sum(r["amount"] for r in calm),
            "final": final, "review": rv, "rule_rec": rv["rec"] if rv else None, "allowed": allowed, "group_mode": group_mode,
            "group": gi, "signals": [], "stage": d.get("단계"), "approver": final_approver(w),  # 12/02 결재 단위 요약 칸 없앰
            "handoffs": handoffs(s, wid),
            "facts": d.get("사실 확인") or [], "sub": d.get("상신"), "hold": d.get("보류"), "rejected": d.get("불인정") or {},
            "n": n, "total": total, "open": w["status"] in OPEN, "can": w["assignee"] == role and w["status"] in OPEN,
            "conditions": config.CONDITION_OPTIONS, "draft": final.get("why", "") if d.get("단계") == "상신" else ""}


# ------------------------------------------------------------------ 채권 협의
def ar_units(s, w, names: dict) -> list[dict]:
    """채권 협의 판단 단위 (관련자 그룹은 그룹 하나). 기본안 = AI 채권 카드 추천, 없으면 코드 기본안(상계가능 있으면 전액 상계)."""
    d = detail(w)
    offset = d.get("offset") or {}
    card = s.one("SELECT * FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (w["work_id"],))
    recs = {}
    if card:
        for u in json.loads(card["result_json"] or "[]"):
            if isinstance(u, dict) and u.get("단위"):
                recs[u["단위"]] = u
    from w07 import arcard
    cuts = s.processor._plan_deadlines()["회차"]  # 12/02 회수 계획 초안이 3회차를 넘으면 장기 → 사유 칸 (G54)
    units = defaultdict(list)
    for l in s.active_lines(w["work_id"]):
        c = s.claim(l["rebate_id"])
        units[s.claim_eval(l["rebate_id"])["group_id"] or c["agency_id"]].append(c["agency_id"])
    out = []
    for key, ags in units.items():
        ags = sorted(set(ags))
        o = [offset.get(a, {}) for a in ags]
        rec = recs.get(key, {})
        can = sum(x.get("상계가능", 0) for x in o)
        choice = rec.get("추천") or ("전액 상계" if can else "그대로 지급")
        out.append({"key": key, "label": ui.glabel(key) if key.startswith("G-") else names.get(key, key),
                    "members": [names.get(a, a) for a in ags], "overdue": sum(x.get("90일초과연체", 0) for x in o),
                    "rebate": sum(x.get("장려금", 0) for x in o), "can": can,
                    "choice": choice if choice in ("전액 상계", "그대로 지급", "보류") else "전액 상계",
                    "ai": bool(rec), "brief": [rd(b) for b in rec.get("브리핑") or []],
                    "plan": (rec.get("회수 계획 초안") or {}).get("분할") or [],
                    "long": arcard.is_long((rec.get("회수 계획 초안") or {}).get("분할") or [], cuts)})
    return sorted(out, key=lambda u: -u["overdue"])
