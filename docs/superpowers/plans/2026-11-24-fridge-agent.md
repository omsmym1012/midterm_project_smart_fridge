# 냉장고 정리 에이전트 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 새 재료 봉투의 재료를 에이전트가 냉장고 상황을 보고 정리 계획(칸·냉동·폐기 질문)을 세워, 휴대폰에서 확인 카드 한 장으로 적용하게 한다.

**Architecture:** 새 모듈 `fridge_agent.py`가 관찰(봉투·칸·사용 기록·사용자 말) → AI가 다음 행동 JSON 하나 선택(`ai_client.ask_json`) → 저장하지 않는 계획(plan)에만 반영 → 반복, 실패하거나 단계가 다하면 남은 재료는 규칙으로 채운다. 저장은 `apply_plan`에서만 하고, 넣은 재료는 기존 "new"(노란색) 표시를 써서 봉투의 [완료]/[취소]로 되돌릴 수 있게 한다. 화면은 `views/fridge.py`의 휴대폰 머리 영역 버튼 + `st.dialog` 팝업.

**Tech Stack:** Python, Streamlit, OpenRouter 무료 모델(`ai_client.ask_json`). 새 의존성 없음.

**Spec:** `docs/superpowers/specs/2026-11-24-fridge-agent-design.md`

## Global Constraints
- 커밋·푸시하지 않는다 (사용자 지시). 태스크가 끝나면 사용자에게 커밋할지 묻는다 (CLAUDE.md).
- 공개 저장소: API 키, `.env`, 개인정보, `data/` 아래 파일을 커밋하지 않는다.
- 코드에 한국어 설명 주석, 불필요한 안내 문구 추가하지 않기 (CLAUDE.md).
- AI는 OpenRouter 무료 모델만. 새 패키지 설치 없음 (pytest 없음 → 이 저장소 방식대로 `python 모듈.py`의 `if __name__ == "__main__":` 자체 확인 assert).
- [모두 적용]을 누르기 전에는 냉장고 데이터(`fridge_store.save_items`)와 사용 기록이 바뀌지 않는다. 예외: "산 재료 말하기"로 봉투에 넣는 것 (지금의 [+ 추가]와 같음).
- 냉장고 정리와 무관한 요청에는 행동하지 않고 "냉장고에 넣는 일만 도와드려요" 안내.
- 로컬 실행·확인은 Supabase 키를 비운 채로: `SUPABASE_URL= SUPABASE_KEY= .venv/bin/streamlit run app.py --server.port 8599`, 시험 계정 이름은 `zz_`로 시작, 확인 후 `data/users/zz_*` 삭제.

## Review Focus
1. 봉투가 비어 있을 때 [정리] → AI를 부르지 않고 "넣을 새 재료가 없어요" (Task 2 테스트 `empty_bag`).
2. AI가 봉투에 없는 id·없는 칸·보관법과 안 맞는 칸(냉장 재료를 `outside`)을 고름 → 그 행동은 버리고 다음 단계로, 끝내 남으면 규칙 (Task 2 `bad_actions`).
3. AI가 기한 지난 재료를 칸에 넣으려 함 → 받아들이지 않고 `ask_discard`로 바꿈 (Task 2 `expired_guard`).
4. AI가 같은 행동을 반복하거나 끝내지 않음 → `max_steps`(6)에서 멈추고 남은 재료는 규칙 (Task 2 `step_limit`).
5. "산 재료 말하기"에 "오늘 저녁 뭐 먹지" 같은 재료 아닌 말 → 아무것도 넣지 않고 안내 (Task 3 `not_food`).

---

### Task 1: 사용 기록 도우미 (하루 사용량, 보통 유통기한)

**Files:**
- Modify: `usage_log.py` (함수 2개 추가, `__main__` 자체 확인에 assert 추가)

**Interfaces:**
- Produces: `daily_use(name: str, unit: str, events: list | None = None, today: date | None = None) -> float | None` — 최근 `RECENT_BUYS`번 구매 기간 동안 하루 평균 사용량. 구매 기록이 없거나 사용이 0이면 None.
- Produces: `usual_shelf_days(name: str, unit: str, events: list | None = None) -> int | None` — 산 날부터 기한까지 일수의 평균(반올림). 기한 있는 구매가 없으면 None.
- `advice()` 안의 같은 계산(하루 사용량, 보통 기한)을 이 두 함수로 바꿔 중복을 없앤다. `advice`의 결과는 그대로여야 한다.

- [ ] **Step 1: 자체 확인 assert 작성** — `sample_data._history_events()`로 만든 기록에서
  - `daily_use("계란", "개", events) == approx 1` (±0.15), `usual_shelf_days("계란", "개", events) == 20`
  - `daily_use("없는재료", "개", events) is None`, `usual_shelf_days("없는재료", "개", events) is None`
  - `advice("계란", "개", events)["quantity"] == 20` (바꾸기 전과 같음)
- [ ] **Step 2: 실행해서 실패 확인** — `.venv/bin/python usage_log.py` → `AttributeError: ... daily_use`
- [ ] **Step 3: 두 함수 구현, `advice`가 쓰게 바꾸기**
- [ ] **Step 4: 실행해서 통과 확인** — `.venv/bin/python usage_log.py` → 오류 없이 끝남
- [ ] **Step 5: 사용자에게 커밋할지 묻기**

### Task 2: 정리 에이전트 핵심 (`fridge_agent.py`)

**Files:**
- Create: `fridge_agent.py` (모듈 설명 주석 + `__main__` 자체 확인)

**Interfaces:**
- Consumes: Task 1의 `usage_log.daily_use`; `fridge_store.ZONES`, `zone_fits_storage`, `expired_batches`, `earliest_batch`, `days_left`, `fridge_items_sorted`; `fridge_board.recommend(item, cache)`; `classifier.load_cache()`; `ai_client.ask_json(prompt, validate, total_timeout)`.
- Produces:
  - `bag_items(items) -> list[dict]` — 냉장고에 있고(`status == in_fridge`) `zone`이 `ZONES`에 없는 재료.
  - `observe(items, plan, notes="", events=None, today=None) -> dict` — JSON으로 바꿀 수 있는 관찰. 키: `bag`(계획에 아직 없는 봉투 재료: `id,name,quantity,unit,days_left,category,storage,rule_zone,same_name_zone,daily_use`), `zones`(칸 id → 재료 이름 목록), `planned`(지금까지 계획 요약), `notes`(사용자 말), `zone_names`(`ZONES`).
    - `same_name_zone`: 봉투 재료와 이름(`fridge_store.normalize_name`)이 같은 재료가 이미 칸에 있으면 그 칸 (단위가 달라도). 없으면 None.
  - 계획 한 줄(entry): `{"item_id", "name", "action": "place"|"ask_discard"|"ask", "zone": str|None, "reason": str, "by": "ai"|"rule"}`
  - `check_action(data, obs, items) -> dict | None` — AI 답 검사. 허용 형태:
    - `{"action": "place", "item_ids": [...], "zone": "<ZONES id>", "reason": "..."}`
    - `{"action": "ask_discard", "item_ids": [...], "reason": "..."}`
    - `{"action": "ask", "item_ids": [...], "reason": "<사용자에게 물을 말>"}`
    - `{"action": "finish"}`
    - 봉투에 없는(또는 이미 계획된) id 제외, 칸이 `ZONES`에 없거나 `zone_fits_storage`가 거짓이면 None, `reason`이 비면 None.
    - 기한 지난 재료(`expired_batches`)에 `place`면 그 재료는 `ask_discard`로 바꿔 받는다 (Review Focus 3).
  - `rule_entry(item, cache) -> dict` — 기한 지남 → `ask_discard`, 아니면 `place` + `fridge_board.recommend`, `by="rule"`, reason은 "종류 규칙으로 정함" 같은 짧은 말.
  - `make_plan(items, notes="", ask=ai_client.ask_json, max_steps=6, events=None, today=None) -> list[dict]` — 봉투가 비면 `[]`(AI 안 부름). 매 단계 `observe` → `ask(prompt, validate=…)` → `check_action` → 계획에 추가; `ask`가 None이면(막힘·시간 초과) 반복 중단; `finish`인데 남은 재료가 있으면 중단; 끝나면 남은 재료는 `rule_entry`로 채움. 모든 봉투 재료가 정확히 한 줄씩 들어 있어야 한다.
  - `apply_plan(items, plan, choices) -> int` — `choices`: `{item_id: {"discard": bool, "zone": str|None}}`(카드에서 사용자가 고른 값, 없으면 계획대로). 버리기 → `fridge_store.discard_item`; 넣기 → `zone` 설정 + `item["new"] = True`(기존 [완료]/[취소]가 그대로 동작) → `save_items` 한 번. 처리한 재료 수 반환. `ask_discard`/`ask`인데 사용자가 칸을 고르지 않고 넣기로 하면 `fridge_board.recommend` 칸에 넣는다.
- 프롬프트(구현자 문구): 목표("봉투를 비우기"), 행동 4가지 JSON 형식, 판단 기준(같은 이름 재료가 있는 칸 우선 / 기한 지남은 ask_discard / `daily_use × days_left < quantity`면 냉동 가능한 재료는 `freezer` 고려 / 확실하지 않으면 ask / 사용자 `notes`가 최우선 / 정리와 무관한 말은 무시), 관찰 JSON. 한 번에 여러 재료를 묶어도 된다고 적어 단계 수를 줄인다.
- 시간: `ask_json(..., total_timeout=25)`, `max_steps=6` (모듈 상수 `MAX_STEPS`, `STEP_TIMEOUT`).

- [ ] **Step 1: 자체 확인 assert 작성** — 가짜 `ask`(정해 둔 JSON을 차례로 돌려주는 함수)와 손으로 만든 `items`로:
  - `empty_bag`: 봉투 없음 → `make_plan(...) == []`, 가짜 `ask` 호출 0번
  - `rule_only`: `ask`가 늘 None → 모든 줄 `by == "rule"`, 기한 지난 시금치는 `ask_discard`, 당근은 `crisper`
  - `same_name`: 냉장고 `middle`에 우유(팩), 봉투에 우유(L); 가짜 AI가 `place middle` → 우유 줄 `zone == "middle"`, `by == "ai"`; `observe`의 우유 `same_name_zone == "middle"`
  - `expired_guard`: 가짜 AI가 기한 지난 시금치를 `place crisper` → 시금치 줄 `action == "ask_discard"`
  - `bad_actions`: 없는 id, 칸 `"attic"`, 냉장 재료를 `"outside"` → 버려지고 남은 재료는 규칙으로, 각 재료 한 줄씩
  - `step_limit`: 가짜 AI가 늘 같은 재료(이미 계획됨)를 고름 → 호출 수 ≤ `MAX_STEPS`, 결과 줄 수 == 봉투 재료 수
  - `notes`: `make_plan(items, notes="돼지고기는 냉동으로", ask=…)`에서 가짜 `ask`가 받은 프롬프트에 그 말이 들어 있음
  - `apply`: `apply_plan` 뒤 넣은 재료는 `zone` 설정 + `new is True`, 버리기 고른 재료는 `status == used`; `save_items`는 `unittest.mock.patch`로 막아 파일을 안 바꿈(`fridge_store.py`의 `__main__`과 같은 방식); `apply_plan` 전에는 `items`가 바뀌지 않음(`copy.deepcopy` 비교)
- [ ] **Step 2: 실행해서 실패 확인** — `.venv/bin/python fridge_agent.py` → `ModuleNotFoundError`/`NameError`
- [ ] **Step 3: 함수 구현** (위 Interfaces 그대로)
- [ ] **Step 4: 실행해서 통과 확인** — `.venv/bin/python fridge_agent.py` → 오류 없음
- [ ] **Step 5: 실제 무료 모델로 한 번 돌려 보기** — 테스트 데이터와 같은 재료(`sample_data` FRIDGE)로 `make_plan` 실행하는 짧은 스크립트를 scratchpad에 두고 실행, 계획 줄과 `by`, 걸린 시간을 `checks.md`에 기록 (키는 출력하지 않음)
- [ ] **Step 6: 사용자에게 커밋할지 묻기**

### Task 3: 산 재료 말하기 (말 → 재료 목록)

**Files:**
- Modify: `fridge_agent.py` (함수 추가, 자체 확인에 assert 추가)

**Interfaces:**
- Produces: `parse_purchase(text: str, ask=ai_client.ask_json) -> list[dict]` — `[{"name": str, "quantity": float, "unit": str}]`. 단위는 `fridge_store.UNITS` 안에 있는 것만, 아니면 "개". 수량 ≤ 0 또는 이름 빈 것 제외. AI가 None이면 규칙 파서: 쉼표·"랑"·"하고"·"와/과"로 나누고, 숫자 또는 한/두/세/네/다섯 + `UNITS` 단위를 뽑는다. 재료가 아닌 말(AI가 빈 목록)이면 `[]`.
- Produces: `add_purchases(items, parsed, today=None) -> list[str]` — 각 재료를 `classifier.classify(name)`로 분류하고, 기한은 `usage_log.usual_shelf_days`로 추정(`today + days`, 없으면 None)해서 `fridge_store.add_item(items, name, expiry, quantity, unit, classification, allow_new_unit=True)`로 넣는다. 추정한 재료 이름 목록을 돌려준다(카드에 "기한 추정" 표시용).

- [ ] **Step 1: 자체 확인 assert** —
  - 가짜 AI가 `{"items":[{"name":"우유","quantity":2,"unit":"팩"},{"name":"두부","quantity":1,"unit":"모"},{"name":"대파","quantity":1,"unit":"단"}]}` → 3개 그대로
  - 규칙 파서(`ask`가 None): `"우유 2팩, 두부, 대파 한 단 샀어"` → `[("우유",2,"팩"),("두부",1,"개"),("대파",1,"단")]` (두부처럼 단위 없으면 1·"개")
  - `not_food`: 가짜 AI가 `{"items": []}` → `[]`
  - 단위 `"박스"` → `"개"`
- [ ] **Step 2: 실행해서 실패 확인** — `.venv/bin/python fridge_agent.py`
- [ ] **Step 3: 구현**
- [ ] **Step 4: 실행해서 통과 확인**
- [ ] **Step 5: 실제 무료 모델로 `"우유 2팩, 두부, 대파 한 단 샀어"` 한 번 → 결과를 `checks.md` 기준 3에 기록**
- [ ] **Step 6: 사용자에게 커밋할지 묻기**

### Task 4: 휴대폰 화면 — [정리] 버튼과 확인 카드 팝업

**Files:**
- Modify: `views/fridge.py` (휴대폰 머리 영역에 버튼, 팝업 함수 추가)
- Modify: `ui.py:208` `HEAD_HEIGHT_MOBILE` (버튼 줄 하나만큼 키움. 장보기 머리도 같은 값을 써서 문 위치가 계속 맞는다)

**Interfaces:**
- Consumes: Task 2 `bag_items`, `make_plan`, `apply_plan`; Task 3 `parse_purchase`, `add_purchases`.
- 화면 (휴대폰만, PC는 그대로):
  - 머리 영역 버튼 줄 위에 한 줄: `🧺 장 본 재료 정리 (N)` (N = `len(bag_items(items))`, 0이면 `(N)` 없이), 누르면 `organize_dialog()` 열기. 기존 팝업 열기 방식(`close_dialogs` 등)을 따른다.
  - `organize_dialog()` (`@st.dialog("장 본 재료 정리")`):
    1. "산 재료 말하기" `st.text_input` + [봉투에 넣기] → `parse_purchase` → `add_purchases` → 넣은 재료를 짧게 보여 줌 (이건 바로 저장됨, Global Constraints 예외)
    2. [정리 시작] → `st.spinner("에이전트가 냉장고를 살펴보는 중…")` 안에서 `make_plan` → 계획을 `st.session_state.agent_plan`에 둠
    3. 카드: 재료마다 한 줄 — 이름, 칸 이름(`ZONES`), 이유, `by == "rule"`이면 "규칙", 기한 추정이면 "기한 추정". `ask_discard`/`ask` 줄은 [버리기]/[넣기] 또는 칸 고르기(`st.selectbox`, 보관법에 맞는 칸만). 다른 줄도 칸을 바꿀 수 있게 `st.selectbox`(기본값 = 계획 칸).
    4. "고칠 점 말하기" `st.text_input` + [다시 짜기] → `make_plan(items, notes=말)`로 계획 교체
    5. [모두 적용] → `apply_plan(items, plan, choices)` → 팝업 닫기 → 넣은 재료는 노란색, 봉투의 기존 [완료]/[취소] 사용. [취소] → 계획만 버림
  - 정리와 무관한 말이 "고칠 점"에 오면 계획은 그대로 두고 "냉장고에 넣는 일만 도와드려요" 한 줄.

- [ ] **Step 1: 로컬 실행** (Global Constraints의 명령, `zz_agent` 계정, 테스트 데이터 넣기)
- [ ] **Step 2: 구현**
- [ ] **Step 3: 390px 화면으로 확인** — Chrome 탭에서 `document.write`로 폭 390px iframe에 `http://localhost:8599/`를 띄워(2026-11-24에 쓴 방법) 스크린샷: ① 머리 영역에 버튼이 보이고 냉장고 그림·장보기 문 위치가 어긋나지 않음 ② 팝업 카드 ③ 적용 후 노란 재료와 [완료]/[취소]. 스크린샷은 scratchpad에 저장
- [ ] **Step 4: 완료 기준 1~5를 화면에서 확인하고 `checks.md`에 결과 기록** (기준 5는 `OPENROUTER_API_KEY=` 로 비워서 실행)
- [ ] **Step 5: `data/users/zz_*` 지우고 앱 끄기**
- [ ] **Step 6: 사용자에게 커밋할지 묻기**
