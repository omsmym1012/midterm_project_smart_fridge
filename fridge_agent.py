"""냉장고 정리 에이전트 (기말 프로젝트)

목표: 새 재료 봉투를 비운다. 봉투의 재료마다 알맞은 칸에 넣거나, 버릴지 사용자에게 묻는다.

[한 단계]
    관찰(observe): 봉투 재료, 칸마다 들어 있는 재료, 같은 이름 재료의 칸, 하루 사용량, 사용자가 한 말
    → AI가 다음 행동 하나를 JSON으로 고른다 (ai_client.ask_json)
    → 검사(check_action)를 통과하면 계획(plan)에만 적는다 (냉장고 데이터는 그대로)
    → 다시 관찰 … 봉투가 다 계획되거나, AI가 끝내거나, 막히거나, MAX_STEPS가 되면 멈춘다
    → 계획에 없는 재료는 지금의 '추천 칸' 규칙으로 채운다 (AI가 막혀도 정리는 된다)
저장은 사용자가 확인 카드에서 [모두 적용]을 누를 때(apply_plan)만 한다.
"""

import json
import re
from datetime import date, timedelta

import ai_client
import classifier
import fridge_store as store
import usage_log
from fridge_board import recommend as rule_zone

MAX_STEPS = 6        # AI에게 묻는 최대 횟수 (무료 모델이 느려서 넉넉히 잡지 않는다)
STEP_TIMEOUT = 25    # 초. 한 번 물을 때 모든 모델을 합쳐 기다리는 시간

PROMPT = """너는 자취생의 냉장고 정리 에이전트다. 목표: '봉투'(bag)의 새 재료를 모두 정리하기.
아래 관찰(JSON)을 보고 다음 행동 하나만 JSON으로 답해라. 설명 없이 JSON만.

행동 형식 (item_ids에는 bag의 id만, 여러 개를 묶어도 된다)
- {{"action": "place", "item_ids": [...], "zone": "<zone_names의 id>", "reason": "한국어 한 문장"}}
- {{"action": "ask_discard", "item_ids": [...], "reason": "버릴지 물어보는 이유"}}
- {{"action": "ask", "item_ids": [...], "reason": "사용자에게 물을 질문"}}
- {{"action": "finish"}}  (bag이 비었을 때)

판단 기준
1. notes(사용자의 말)가 있으면 가장 먼저 따른다. 냉장고 정리와 상관없는 말은 무시한다.
2. same_name_zone이 있으면 그 칸에 둔다. (사용자가 같은 재료를 둔 곳)
3. days_left가 음수면(기한 지남) place 대신 ask_discard.
4. use_up_in_time이 false(기한 안에 다 못 씀)이고 얼릴 수 있는 재료(고기·생선·빵 등)면 zone "freezer". null이면 기록이 없어 모르는 것이다.
5. 그 밖에는 rule_zone을 기본으로 하되, 칸 상황(zones)을 보고 더 나은 칸이 있으면 바꾼다.
6. storage가 "냉장"인 재료는 freezer·outside 말고 냉장 칸, "냉동"은 freezer·freezer_door, "실온"은 outside.
   (예외: 4번처럼 냉장 재료를 얼리는 것은 freezer 허용)
7. 확실하지 않으면 ask.
reason은 사용자가 읽는 한국어 한 문장이다. zone id(crisper 등)나 필드 이름(rule_zone 등) 대신 칸 이름(zone_names의 값)을 쓴다.

관찰:
{observation}"""


def bag_items(items):
    """새 재료 봉투에 있는 재료: 냉장고에 있지만 아직 칸이 정해지지 않은 재료"""
    return [i for i in store.fridge_items_sorted(items) if i.get("zone") not in store.ZONES]


def _expired(item, today):
    return bool(store.expired_batches(item, today))


def observe(items, plan, notes="", events=None, today=None):
    """에이전트가 보는 것. AI에게 그대로 보낼 수 있게 JSON으로 바꿀 수 있는 값만 담는다."""
    today = today or date.today()
    events = usage_log.load() if events is None else events
    cache = classifier.load_cache()
    planned = {e["item_id"] for e in plan}
    placed = [i for i in store.fridge_items_sorted(items) if i.get("zone") in store.ZONES]
    zones = {z: [i["name"] for i in placed if i["zone"] == z] for z in store.ZONES}
    bag = []
    for item in bag_items(items):
        if item["id"] in planned:
            continue
        same = next((i["zone"] for i in placed
                     if store.normalize_name(i["name"]) == store.normalize_name(item["name"])), None)
        quantity = store.total_quantity(item)
        days = store.days_left(store.earliest_batch(item)["expiry"], today)
        per_day = usage_log.daily_use(item["name"], item["unit"], events, today)
        bag.append({
            "id": item["id"], "name": item["name"], "quantity": quantity, "unit": item["unit"],
            "days_left": days, "category": item.get("category"), "storage": item.get("storage"),
            "rule_zone": rule_zone(item, cache), "same_name_zone": same, "daily_use": per_day,
            # 무료 모델이 곱셈 비교(하루 사용량 × 남은 날 < 수량)를 자주 틀려서 코드가 미리 계산해 준다.
            "use_up_in_time": None if per_day is None or days is None else per_day * max(days, 0) >= quantity,
        })
    return {
        "bag": bag, "zones": zones, "zone_names": store.ZONES, "notes": notes,
        "planned": [f"{e['name']}: {e['action']} {e.get('zone') or ''}".strip() for e in plan],
    }


def _entry(item, action, zone, reason, by):
    return {"item_id": item["id"], "name": item["name"], "action": action, "zone": zone, "reason": reason, "by": by}


def _zone_ok(item, zone):
    """보관법에 맞는 칸인지. 냉장 재료를 얼리는 것(freezer)은 허용한다."""
    return store.zone_fits_storage(zone, item.get("storage")) or (
        zone in ("freezer", "freezer_door") and (item.get("storage") or "냉장") == "냉장")


def check_action(data, obs, items, today=None):
    """AI 답을 검사한다. 쓸 수 있으면 {"action", "entries"} (finish는 {"action": "finish"}), 아니면 None"""
    today = today or date.today()
    if not isinstance(data, dict):
        return None
    action = data.get("action")
    if action == "finish":
        return {"action": "finish"}
    if action not in ("place", "ask_discard", "ask"):
        return None
    reason = str(data.get("reason") or "").strip()
    bag_ids = {b["id"] for b in obs["bag"]}
    ids = data.get("item_ids") if isinstance(data.get("item_ids"), list) else []
    chosen = [i for i in items if i["id"] in bag_ids and i["id"] in ids]
    zone = data.get("zone") if action == "place" else None
    # 무료 모델이 id 대신 칸 이름("냉장 가운데칸")으로 답할 때가 있어서 id로 바꿔 받는다.
    zone = next((z for z, title in store.ZONES.items() if title == zone), zone)
    if not chosen or not reason or (action == "place" and (zone not in store.ZONES
                                                           or not all(_zone_ok(i, zone) for i in chosen))):
        return None
    entries = []
    for item in chosen:
        if action == "place" and _expired(item, today):
            # 기한 지난 재료는 AI가 칸을 골라도 넣지 않고 버릴지 묻는다.
            entries.append(_entry(item, "ask_discard", None, "기한이 지났어요. 버릴까요?", "ai"))
        else:
            entries.append(_entry(item, action, zone, reason, "ai"))
    return {"action": action, "entries": entries}


def rule_entry(item, cache, today=None):
    """규칙으로 정한 계획 한 줄 (AI가 막혔거나 남긴 재료)"""
    if _expired(item, today or date.today()):
        return _entry(item, "ask_discard", None, "기한이 지났어요. 버릴까요?", "rule")
    return _entry(item, "place", rule_zone(item, cache), "종류에 맞는 칸이에요.", "rule")


def make_plan(items, notes="", ask=ai_client.ask_json, max_steps=MAX_STEPS, events=None, today=None):
    """봉투 재료마다 정확히 한 줄씩인 계획을 만든다. 냉장고 데이터는 바꾸지 않는다."""
    today = today or date.today()
    bag = bag_items(items)
    if not bag:
        return []
    events = usage_log.load() if events is None else events
    plan = []
    for _ in range(max_steps):
        obs = observe(items, plan, notes, events, today)
        if not obs["bag"]:
            break
        prompt = PROMPT.format(observation=json.dumps(obs, ensure_ascii=False))
        result = ask(prompt, validate=lambda data: check_action(data, obs, items, today),
                     total_timeout=STEP_TIMEOUT)
        if result is None or result["action"] == "finish":
            break  # 막혔거나(시간 초과·이상한 답) AI가 끝냄 → 남은 재료는 아래에서 규칙으로
        plan.extend(result["entries"])
    cache = classifier.load_cache()
    done = {e["item_id"] for e in plan}
    plan.extend(rule_entry(i, cache, today) for i in bag if i["id"] not in done)
    return plan


PARSE_PROMPT = """사용자가 장 본 재료를 말했다. 재료 목록만 JSON으로 답해라. 설명 없이 JSON만.
형식: {{"items": [{{"name": "재료 이름", "quantity": 숫자, "unit": "단위"}}]}}
단위는 다음 중 하나: {units}. 수량을 말하지 않았으면 1.
재료(먹을 것)가 아닌 말이면 {{"items": []}}.
사용자의 말: {text}"""

# 규칙으로 나누기: "우유 2팩, 두부, 대파 한 단 샀어" → 쉼표·랑·하고로 나누고 이름/수량/단위를 뽑는다.
_NUMBER_WORDS = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5}
_SPLIT = re.compile(r"\s*,\s*|(?:이랑|랑|하고)\s+")
_PART = re.compile(r"^(.+?)\s*(\d+(?:\.\d+)?|한|두|세|네|다섯)?\s*(" +
                   "|".join(sorted(store.UNITS, key=len, reverse=True)) + r")?$")


def _clean_purchases(raw):
    """재료 목록 다듬기: 빈 이름·0 이하 수량은 빼고, 목록에 없는 단위는 "개"로"""
    cleaned = []
    for p in raw if isinstance(raw, list) else []:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        try:
            quantity = float(p.get("quantity", 1))
        except (TypeError, ValueError):
            continue
        if name and quantity > 0:
            unit = p.get("unit") if p.get("unit") in store.UNITS else "개"
            cleaned.append({"name": name, "quantity": int(quantity) if quantity.is_integer() else quantity,
                            "unit": unit})
    return cleaned


def _rule_parse(text):
    """AI가 막혔을 때: 말을 규칙으로 나눈다. (재료인지 아닌지는 가리지 못한다)"""
    text = re.sub(r"\s*(샀어요|샀어|샀다|샀음|구매)\s*[.!]*$", "", text.strip())
    parsed = []
    for part in _SPLIT.split(text):
        found = _PART.match(part.strip())
        if found:
            name, number, unit = found.groups()
            quantity = _NUMBER_WORDS.get(number) or float(number or 1)
            parsed.append({"name": name.strip(), "quantity": quantity, "unit": unit or "개"})
    return _clean_purchases(parsed)


def parse_purchase(text, ask=ai_client.ask_json):
    """장 본 재료를 말한 글 → [{"name", "quantity", "unit"}]. 재료가 아닌 말이면 []"""
    prompt = PARSE_PROMPT.format(units=", ".join(store.UNITS), text=text)
    # {"items": [...]}로 감싸서 돌려받는다. (빈 목록도 '답을 받음'으로 구별하려고)
    result = ask(prompt, validate=lambda data: {"items": _clean_purchases(data.get("items"))}
                 if isinstance(data, dict) and isinstance(data.get("items"), list) else None)
    return result["items"] if result else _rule_parse(text)


def add_purchases(items, parsed, events=None, today=None):
    """말한 재료를 분류해서 봉투에 넣는다. 기한은 지난 구매 기록의 보통 기한으로 추정한다.

    반환: 기한을 추정한 재료 이름 목록 (카드에 "기한 추정"으로 표시)
    """
    today = today or date.today()
    events = usage_log.load() if events is None else events
    guessed = []
    for p in parsed:
        days = usage_log.usual_shelf_days(p["name"], p["unit"], events)
        expiry = today + timedelta(days=days) if days else None
        if days:
            guessed.append(p["name"])
        store.add_item(items, p["name"], expiry, p["quantity"], p["unit"],
                       classifier.classify(p["name"]), allow_new_unit=True)
    return guessed


def apply_plan(items, plan, choices=None):
    """계획을 냉장고에 적용하고 저장한다. 처리한 재료 수를 돌려준다.

    choices: 카드에서 사용자가 고른 값 {item_id: {"discard": bool, "zone": 칸 id}}. 없으면 계획대로.
    넣은 재료는 "new"(노란색)로 표시해서 봉투의 [완료]/[취소]로 확정하거나 되돌릴 수 있다.
    """
    choices = choices or {}
    cache = classifier.load_cache()
    count = 0
    for entry in plan:
        item = next((i for i in items if i["id"] == entry["item_id"]), None)
        if item is None or item.get("zone") in store.ZONES:
            continue  # 그사이 지워졌거나 이미 칸에 들어간 재료
        choice = choices.get(entry["item_id"], {})
        if choice.get("discard"):  # 버리기는 사용자가 고른 것만 (되돌릴 수 없어서)
            store.discard_item(items, item["id"])
        else:
            item["zone"] = choice.get("zone") or entry.get("zone") or rule_zone(item, cache)
            item["new"] = True
        count += 1
    if count:
        store.save_items(items)
    return count


if __name__ == "__main__":
    # 자체 확인: 가짜 AI(정해 둔 답을 차례로 돌려줌)로 계획 세우기·검사·적용을 확인한다. (파일은 바꾸지 않음)
    import copy
    from datetime import timedelta
    from unittest import mock

    today = date(2026, 11, 24)

    def it(item_id, name, unit, days, zone=None, category=None, storage="냉장", qty=1):
        expiry = None if days is None else (today + timedelta(days=days)).isoformat()
        return {"id": item_id, "name": name, "unit": unit, "status": store.STATUS_IN_FRIDGE, "zone": zone,
                "category": category, "storage": storage, "tip": "",
                "batches": [{"id": item_id + "b", "expiry": expiry, "quantity": qty}]}

    def fake(*answers):
        """가짜 ask: 답을 차례로 validate에 넣어 돌려준다. 답이 떨어지면 None(막힘). 받은 프롬프트는 calls에"""
        queue = list(answers)

        def ask(prompt, validate=lambda d: d, total_timeout=None):
            ask.calls.append(prompt)
            return validate(queue.pop(0)) if queue else None
        ask.calls = []
        return ask

    def sample():
        return [
            it("milk", "우유", "팩", 5, zone="middle", category="유제품·계란"),   # 사용자가 가운데칸으로 옮겨 둠
            it("milk2", "우유", "L", 7, category="유제품·계란"),                  # 봉투: 단위만 다른 우유
            it("spin", "시금치", "단", -1, category="채소"),                     # 봉투: 기한 지남
            it("carrot", "당근", "개", 7, category="채소"),                      # 봉투
            it("pork", "돼지고기", "g", 3, category="육류", qty=300),             # 봉투
        ]

    def by_id(plan):
        return {e["item_id"]: e for e in plan}

    # empty_bag: 봉투가 비면 AI를 부르지 않는다.
    ask = fake({"action": "finish"})
    assert make_plan([it("a", "우유", "팩", 3, zone="door")], ask=ask, events=[], today=today) == []
    assert ask.calls == []

    # rule_only: AI가 막히면 모두 규칙으로. 기한 지난 시금치는 버릴지 묻고, 당근은 신선칸.
    plan = by_id(make_plan(sample(), ask=fake(), events=[], today=today))
    assert set(plan) == {"milk2", "spin", "carrot", "pork"}
    assert all(e["by"] == "rule" for e in plan.values())
    assert plan["spin"]["action"] == "ask_discard" and plan["carrot"]["zone"] == "crisper"

    # same_name: 관찰에 같은 이름 재료의 칸이 보이고, AI가 고른 칸이 계획에 들어간다.
    obs = observe(sample(), [], events=[], today=today)
    assert {b["id"]: b for b in obs["bag"]}["milk2"]["same_name_zone"] == "middle"
    # use_up_in_time: 돼지고기 300g을 하루 50g씩, 3일 남음 → 150g만 씀 → false. 기록이 없으면 None
    pork_ev = [{"kind": "buy", "name": "돼지고기", "unit": "g", "quantity": 500, "date": "2026-11-14", "expiry": None},
               {"kind": "use", "name": "돼지고기", "unit": "g", "quantity": 500, "date": "2026-11-20"}]
    seen = {b["id"]: b for b in observe(sample(), [], events=pork_ev, today=today)["bag"]}
    assert seen["pork"]["use_up_in_time"] is False and seen["carrot"]["use_up_in_time"] is None
    plan = by_id(make_plan(sample(), ask=fake(
        {"action": "place", "item_ids": ["milk2"], "zone": "middle", "reason": "우유가 가운데칸에 있어요"}),
        events=[], today=today))
    assert plan["milk2"]["zone"] == "middle" and plan["milk2"]["by"] == "ai"

    # expired_guard: AI가 기한 지난 재료를 칸에 넣으려 하면 버릴지 묻기로 바꾼다.
    plan = by_id(make_plan(sample(), ask=fake(
        {"action": "place", "item_ids": ["spin", "carrot"], "zone": "crisper", "reason": "채소라서"}),
        events=[], today=today))
    assert plan["spin"]["action"] == "ask_discard" and plan["spin"]["by"] == "ai"
    assert plan["carrot"]["action"] == "place" and plan["carrot"]["zone"] == "crisper"

    # zone_name: AI가 칸 id 대신 화면 이름("냉장 가운데칸")으로 답해도 받는다. (실제 무료 모델에서 나옴)
    plan = by_id(make_plan(sample(), ask=fake(
        {"action": "place", "item_ids": ["milk2"], "zone": "냉장 가운데칸", "reason": "우유가 가운데칸에 있어요"}),
        events=[], today=today))
    assert plan["milk2"]["zone"] == "middle" and plan["milk2"]["by"] == "ai"

    # bad_actions: 없는 id, 없는 칸, 보관법과 안 맞는 칸은 받지 않고, 남은 재료는 규칙으로 한 줄씩.
    for bad in ({"action": "place", "item_ids": ["nope"], "zone": "middle", "reason": "x"},
                {"action": "place", "item_ids": ["carrot"], "zone": "attic", "reason": "x"},
                {"action": "place", "item_ids": ["carrot"], "zone": "outside", "reason": "x"},
                {"action": "place", "item_ids": ["carrot"], "zone": "crisper", "reason": ""},
                {"action": "fly"}):
        assert check_action(bad, observe(sample(), [], events=[], today=today), sample(), today) is None, bad
        plan = make_plan(sample(), ask=fake(bad), events=[], today=today)
        assert sorted(e["item_id"] for e in plan) == ["carrot", "milk2", "pork", "spin"]

    # step_limit: AI가 끝내지 않으면 MAX_STEPS번만 묻고, 남은 재료는 규칙으로.
    many = [it(f"x{n}", f"재료{n}", "개", 5) for n in range(MAX_STEPS + 2)]
    ask = fake(*[{"action": "place", "item_ids": [f"x{n}"], "zone": "middle", "reason": "가운데"}
                 for n in range(MAX_STEPS + 2)])
    plan = make_plan(many, ask=ask, events=[], today=today)
    assert len(ask.calls) == MAX_STEPS and len(plan) == len(many)
    assert sum(e["by"] == "rule" for e in plan) == 2

    # notes: 사용자가 한 말이 AI에게 가는 프롬프트에 들어간다.
    ask = fake()
    make_plan(sample(), notes="돼지고기는 냉동으로", ask=ask, events=[], today=today)
    assert "돼지고기는 냉동으로" in ask.calls[0]

    # apply: 계획을 세우는 동안은 데이터가 그대로, 적용하면 넣은 재료는 칸 + 노란색(new), 버리기는 다 씀.
    items = sample()
    before = copy.deepcopy(items)
    plan = make_plan(items, ask=fake(), events=[], today=today)
    assert items == before
    with mock.patch.object(store, "save_items") as saved, mock.patch.object(usage_log, "log"):
        count = apply_plan(items, plan, {"spin": {"discard": True}, "pork": {"zone": "freezer"}})
    got = {i["id"]: i for i in items}
    assert count == 4 and saved.called
    assert got["spin"]["status"] == store.STATUS_USED
    assert got["pork"]["zone"] == "freezer" and got["pork"]["new"] is True
    assert got["carrot"]["zone"] == "crisper" and got["milk"].get("new") is None
    # 버릴지 묻는 재료라도 사용자가 [버리기]를 고르지 않았으면 버리지 않고 칸에 넣는다.
    items = sample()
    with mock.patch.object(store, "save_items"), mock.patch.object(usage_log, "log"):
        apply_plan(items, make_plan(items, ask=fake(), events=[], today=today))
    assert {i["id"]: i for i in items}["spin"]["status"] == store.STATUS_IN_FRIDGE

    # 산 재료 말하기: AI 답 → 재료 목록
    got = parse_purchase("우유 2팩, 두부, 대파 한 단 샀어", ask=fake({"items": [
        {"name": "우유", "quantity": 2, "unit": "팩"}, {"name": "두부", "quantity": 1, "unit": "모"},
        {"name": "대파", "quantity": 1, "unit": "단"}]}))
    assert [(p["name"], p["quantity"], p["unit"]) for p in got] == [("우유", 2, "팩"), ("두부", 1, "모"), ("대파", 1, "단")]
    # AI가 막히면 규칙으로 나눈다. 단위가 없으면 1개.
    got = parse_purchase("우유 2팩, 두부, 대파 한 단 샀어", ask=fake())
    assert [(p["name"], p["quantity"], p["unit"]) for p in got] == [("우유", 2, "팩"), ("두부", 1, "개"), ("대파", 1, "단")]
    got = parse_purchase("사과 3개랑 돼지고기 600g", ask=fake())
    assert [(p["name"], p["quantity"], p["unit"]) for p in got] == [("사과", 3, "개"), ("돼지고기", 600, "g")]
    # not_food: 재료가 아닌 말이면 아무것도 넣지 않는다.
    assert parse_purchase("오늘 저녁 뭐 먹지", ask=fake({"items": []})) == []
    # 목록에 없는 단위, 0 이하 수량, 빈 이름
    got = parse_purchase("x", ask=fake({"items": [{"name": "귤", "quantity": 1, "unit": "박스"},
                                                    {"name": "배", "quantity": 0, "unit": "개"},
                                                    {"name": " ", "quantity": 1, "unit": "개"}]}))
    assert [(p["name"], p["unit"]) for p in got] == [("귤", "개")]

    # add_purchases: 분류하고, 기한은 지난 구매 기록으로 추정해서 봉투에 넣는다.
    ev = [{"kind": "buy", "name": "우유", "unit": "팩", "quantity": 2, "date": "2026-11-01", "expiry": "2026-11-11"}]
    items = []
    with mock.patch.object(store, "save_items"), mock.patch.object(usage_log, "log"), \
            mock.patch.object(classifier, "classify",
                              lambda name: {"category": "유제품·계란", "storage": "냉장", "unit": "팩", "tip": ""}):
        guessed = add_purchases(items, [{"name": "우유", "quantity": 2, "unit": "팩"},
                                        {"name": "두부", "quantity": 1, "unit": "개"}], events=ev, today=today)
    assert guessed == ["우유"] and [i["name"] for i in bag_items(items)] == ["우유", "두부"]
    milk = next(i for i in items if i["name"] == "우유")
    assert milk["batches"][0]["expiry"] == "2026-12-04" and milk["category"] == "유제품·계란"
    assert next(i for i in items if i["name"] == "두부")["batches"][0]["expiry"] is None
    print("ok")
