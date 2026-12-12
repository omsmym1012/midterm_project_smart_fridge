"""정리 에이전트 평가: 같은 장보기 상황에서 '규칙'과 '에이전트'가 정답 칸을 얼마나 맞히는지 비교한다.

실행: python agent_eval.py [에이전트 반복 횟수, 기본 1]
    - 규칙: AI 없이 지금의 추천 칸 규칙(rule_entry)만 쓴 계획
    - 에이전트: make_plan (OpenRouter 무료 모델). 무료 모델은 답이 매번 달라서 여러 번 돌려 평균을 낸다.
결과는 docs/eval/results.md에 저장한다. 냉장고·사용 기록 파일은 읽거나 바꾸지 않는다.

정답 표기: 칸 id("crisper"), 여러 칸이 다 맞으면 튜플, 버릴지 물어야 하면 "discard"
"""

import sys
import time
from datetime import date, timedelta
from pathlib import Path

import ai_client
import fridge_agent as agent
import fridge_store as store

TODAY = date(2026, 12, 1)
FRIDGE_ZONES = ("top", "middle", "bottom", "crisper", "door")
RESULT_FILE = Path(__file__).parent / "docs" / "eval" / "results.md"


def it(name, unit, days, zone=None, category=None, storage="냉장", qty=1):
    """재료 한 줄. days: 남은 날(음수면 기한 지남, None이면 기한 없음)"""
    expiry = None if days is None else (TODAY + timedelta(days=days)).isoformat()
    key = f"{name}_{unit}_{zone}"
    return {"id": key, "name": name, "unit": unit, "status": store.STATUS_IN_FRIDGE, "zone": zone,
            "category": category, "storage": storage, "tip": "",
            "batches": [{"id": key + "_b", "expiry": expiry, "quantity": qty}]}


def used(name, unit, per_day):
    """10일 전에 사서 하루 per_day씩 쓴 기록 → daily_use가 per_day가 된다."""
    start = TODAY - timedelta(days=10)
    events = [{"kind": "buy", "name": name, "unit": unit, "quantity": per_day * 10,
               "date": start.isoformat(), "expiry": None}]
    events += [{"kind": "use", "name": name, "unit": unit, "quantity": per_day,
                "date": (start + timedelta(days=d)).isoformat()} for d in range(10)]
    return events


# group: basic(규칙도 맞혀야 함) / same_name(사용자가 옮겨 둔 칸) / expired / freeze(기한 안에 다 못 씀)
#        / notes(사용자의 말) / mixed(여러 상황이 한 번에)
CASES = [
    # --- basic: 규칙이 이미 잘하는 상황. 에이전트가 이걸 망치지 않는지 본다.
    {"group": "basic", "bag": [it("당근", "개", 14, category="채소", qty=3)], "expect": {"당근": "crisper"}},
    {"group": "basic", "bag": [it("사과", "개", 14, category="과일", qty=4)], "expect": {"사과": "crisper"}},
    {"group": "basic", "bag": [it("요거트", "개", 10, category="유제품·계란", qty=4)], "expect": {"요거트": ("top", "middle")}},
    {"group": "basic", "bag": [it("간장", "병", None, category="양념·소스")], "expect": {"간장": "door"}},
    {"group": "basic", "bag": [it("냉동만두", "봉", 90, category="가공·냉동식품", storage="냉동")],
     "expect": {"냉동만두": ("freezer", "freezer_door")}},
    {"group": "basic", "bag": [it("감자", "개", 20, category="채소", storage="실온", qty=5)],
     "expect": {"감자": "outside"}},
    # --- same_name: 같은 재료를 사용자가 다른 칸에 두고 있다. (단위가 달라서 봉투에 따로 들어온 경우)
    {"group": "same_name", "fridge": [it("우유", "팩", 4, zone="middle", category="유제품·계란")],
     "bag": [it("우유", "L", 9, category="유제품·계란")], "expect": {"우유": "middle"}},
    {"group": "same_name", "fridge": [it("계란", "판", 10, zone="door", category="유제품·계란")],
     "bag": [it("계란", "개", 20, category="유제품·계란", qty=10)], "expect": {"계란": "door"}},
    {"group": "same_name", "fridge": [it("김치", "통", 30, zone="bottom", category="채소")],
     "bag": [it("김치", "kg", 30, category="채소")], "expect": {"김치": "bottom"}},
    {"group": "same_name", "fridge": [it("맥주", "캔", 180, zone="bottom", category="음료", qty=4)],
     "bag": [it("맥주", "병", 180, category="음료", qty=2)], "expect": {"맥주": "bottom"}},
    {"group": "same_name", "fridge": [it("대파", "단", 5, zone="door", category="채소")],
     "bag": [it("대파", "개", 7, category="채소", qty=3)], "expect": {"대파": "door"}},
    {"group": "same_name", "fridge": [it("치즈", "장", 20, zone="top", category="유제품·계란", qty=10)],
     "bag": [it("치즈", "개", 25, category="유제품·계란")], "expect": {"치즈": "top"}},
    # --- expired: 기한 지난 재료는 칸에 넣지 말고 버릴지 묻는다. (규칙도 이미 함)
    {"group": "expired", "bag": [it("시금치", "단", -1, category="채소")], "expect": {"시금치": "discard"}},
    {"group": "expired", "bag": [it("우유", "L", -2, category="유제품·계란")], "expect": {"우유": "discard"}},
    {"group": "expired", "fridge": [it("요거트", "통", 5, zone="top", category="유제품·계란")],
     "bag": [it("요거트", "개", -1, category="유제품·계란")], "expect": {"요거트": "discard"}},
    # --- freeze: 하루 사용량 × 남은 날 < 수량이면 냉동. 다 쓸 수 있으면 냉장(얼리지 않음).
    {"group": "freeze", "bag": [it("돼지고기", "g", 3, category="육류", qty=600)],
     "events": used("돼지고기", "g", 50), "expect": {"돼지고기": ("freezer", "freezer_door")}},
    {"group": "freeze", "bag": [it("닭가슴살", "g", 2, category="육류", qty=1000)],
     "events": used("닭가슴살", "g", 100), "expect": {"닭가슴살": ("freezer", "freezer_door")}},
    {"group": "freeze", "bag": [it("고등어", "마리", 2, category="해산물", qty=3)],
     "events": used("고등어", "마리", 0.3), "expect": {"고등어": ("freezer", "freezer_door")}},
    {"group": "freeze", "bag": [it("소고기", "g", 3, category="육류", qty=300)],
     "events": used("소고기", "g", 150), "expect": {"소고기": "bottom"}},
    # --- notes: 사용자의 말이 규칙·사용량 판단보다 먼저다. 상관없는 말은 무시한다.
    {"group": "notes", "bag": [it("돼지고기", "g", 3, category="육류", qty=600)],
     "events": used("돼지고기", "g", 50), "notes": "돼지고기는 내일 먹을 거라 냉장으로 둬",
     "expect": {"돼지고기": FRIDGE_ZONES}},
    {"group": "notes", "bag": [it("햄", "개", 14, category="가공·냉동식품")], "notes": "햄은 냉동실에 넣어줘",
     "expect": {"햄": ("freezer", "freezer_door")}},
    {"group": "notes", "bag": [it("계란", "개", 20, category="유제품·계란", qty=10)], "notes": "계란은 위칸에 둘래",
     "expect": {"계란": "top"}},
    {"group": "notes", "bag": [it("사과", "개", 14, category="과일", qty=4)], "notes": "사과는 아래칸에 넣어줘",
     "expect": {"사과": "bottom"}},
    {"group": "notes", "bag": [it("당근", "개", 14, category="채소", qty=3)], "notes": "오늘 저녁 뭐 먹지?",
     "expect": {"당근": "crisper"}},
    # --- mixed: 제안서의 대표 상황(우유는 옮겨 둔 칸, 시금치는 기한 지남, 돼지고기는 다 못 씀)
    {"group": "mixed",
     "fridge": [it("우유", "팩", 4, zone="middle", category="유제품·계란")],
     "bag": [it("우유", "L", 9, category="유제품·계란"), it("시금치", "단", -1, category="채소"),
             it("당근", "개", 14, category="채소", qty=3), it("돼지고기", "g", 3, category="육류", qty=600)],
     "events": used("돼지고기", "g", 50),
     "expect": {"우유": "middle", "시금치": "discard", "당근": "crisper", "돼지고기": ("freezer", "freezer_door")}},
]


def outcome(entry):
    """계획 한 줄 → 채점용 값: 칸 id / "discard" / "ask" """
    return {"place": entry["zone"], "ask_discard": "discard"}.get(entry["action"], entry["action"])


def run_case(case, ask):
    """한 상황의 계획을 세우고 재료마다 (이름, 결과, 정답, 맞음, 누가 정함)을 돌려준다."""
    items = case.get("fridge", []) + case["bag"]
    plan = agent.make_plan(items, notes=case.get("notes", ""), ask=ask, events=case.get("events", []), today=TODAY)
    rows = []
    for entry in plan:
        expect = case["expect"][entry["name"]]
        allowed = expect if isinstance(expect, tuple) else (expect,)
        rows.append((entry["name"], outcome(entry), expect, outcome(entry) in allowed, entry["by"]))
    return rows


def no_ai(prompt, validate=None, total_timeout=None):
    return None  # 규칙만: AI가 막힌 것과 같다.


def check_cases():
    """시험 세트가 잘 만들어졌는지: 정답이 봉투 재료와 하나씩 맞고, 칸 이름이 실제로 있다."""
    for n, case in enumerate(CASES, 1):
        assert sorted(case["expect"]) == sorted(i["name"] for i in case["bag"]), n
        for expect in case["expect"].values():
            for zone in expect if isinstance(expect, tuple) else (expect,):
                assert zone in store.ZONES or zone in ("discard", "ask"), (n, zone)


def score(rows):
    return sum(r[3] for r in rows), len(rows)


def report(rule_rows, agent_runs, seconds):
    """결과 표(마크다운)"""
    groups = list(dict.fromkeys(c["group"] for c in CASES))
    runs = len(agent_runs)
    lines = [f"# 정리 에이전트 평가 결과 ({date.today().isoformat()})", "",
             f"- 상황 {len(CASES)}개, 재료 {len(rule_rows)}개. 에이전트는 {runs}번 돌린 평균",
             f"- 모델: {', '.join(ai_client.AI_MODELS)} (앞에서부터 시도)",
             f"- 에이전트 한 상황 평균 시간: {sum(seconds) / len(seconds):.1f}초, 가장 긴 것: {max(seconds):.1f}초", "",
             "| 묶음 | 규칙 | 에이전트 |", "|---|---|---|"]
    for g in groups + ["전체"]:
        pick = (lambda r: True) if g == "전체" else (lambda r, g=g: r[5] == g)
        ok, total = score([r for r in rule_rows if pick(r)])
        agent_ok = sum(score([r for r in run if pick(r)])[0] for run in agent_runs) / runs
        lines.append(f"| {g} | {ok}/{total} ({ok / total:.0%}) | {agent_ok:.1f}/{total} ({agent_ok / total:.0%}) |")
    fallback = sum(r[4] == "rule" for run in agent_runs for r in run)
    by_ai = [r for run in agent_runs for r in run if r[4] == "ai"]
    lines += ["", f"에이전트 계획 중 AI가 못 정해서 규칙으로 채운 재료: {fallback}/{len(rule_rows) * runs}",
              f"AI가 직접 정한 재료만 보면: %d/%d 맞음" % score(by_ai) if by_ai else "AI가 직접 정한 재료 없음",
              "", "| 회차 | 맞음 | AI가 정한 재료 |", "|---|---|---|"]
    lines += [f"| {k + 1} | {score(run)[0]}/{len(run)} | {sum(r[4] == 'ai' for r in run)}/{len(run)} |"
              for k, run in enumerate(agent_runs)]
    lines += ["",
              "## 틀린 것", "", "| 방식 | 묶음 | 재료 | 결과 | 정답 | 정한 쪽 |", "|---|---|---|---|---|---|"]
    for label, rows in [("규칙", rule_rows)] + [(f"에이전트 {k + 1}", run) for k, run in enumerate(agent_runs)]:
        lines += [f"| {label} | {r[5]} | {r[0]} | {r[1]} | {r[2]} | {r[4]} |" for r in rows if not r[3]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    check_cases()
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    rule_rows = [r + (c["group"],) for c in CASES for r in run_case(c, no_ai)]
    print("규칙: %d/%d" % score(rule_rows))
    agent_runs, seconds = [], []
    for k in range(runs):
        rows = []
        for n, case in enumerate(CASES, 1):
            start = time.monotonic()
            rows += [r + (case["group"],) for r in run_case(case, ai_client.ask_json)]
            seconds.append(time.monotonic() - start)
            print(f"  에이전트 {k + 1}회 상황 {n}/{len(CASES)} ({seconds[-1]:.1f}초)", flush=True)
        agent_runs.append(rows)
        print("에이전트 %d회: %d/%d" % ((k + 1,) + score(rows)))
    RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
    RESULT_FILE.write_text(report(rule_rows, agent_runs, seconds), encoding="utf-8")
    print("저장:", RESULT_FILE)
