# 정리 에이전트 평가 결과 (2026-12-06)

- 상황 25개, 재료 28개. 에이전트는 3번 돌린 평균
- 모델: google/gemma-4-31b-it:free, nvidia/nemotron-3-ultra-550b-a55b:free, nvidia/nemotron-3-super-120b-a12b:free, google/gemma-4-26b-a4b-it:free (앞에서부터 시도)
- 에이전트 한 상황 평균 시간: 1.5초, 가장 긴 것: 10.9초

| 묶음 | 규칙 | 에이전트 |
|---|---|---|
| basic | 6/6 (100%) | 6.0/6 (100%) |
| same_name | 1/6 (17%) | 3.0/6 (50%) |
| expired | 3/3 (100%) | 3.0/3 (100%) |
| freeze | 1/4 (25%) | 2.0/4 (50%) |
| notes | 2/5 (40%) | 3.0/5 (60%) |
| mixed | 2/4 (50%) | 2.3/4 (58%) |
| 전체 | 15/28 (54%) | 19.3/28 (69%) |

에이전트 계획 중 AI가 못 정해서 규칙으로 채운 재료: 52/84

## 틀린 것

| 방식 | 묶음 | 재료 | 결과 | 정답 | 정한 쪽 |
|---|---|---|---|---|---|
| 규칙 | same_name | 우유 | door | middle | rule |
| 규칙 | same_name | 계란 | middle | door | rule |
| 규칙 | same_name | 맥주 | door | bottom | rule |
| 규칙 | same_name | 대파 | crisper | door | rule |
| 규칙 | same_name | 치즈 | middle | top | rule |
| 규칙 | freeze | 돼지고기 | bottom | ('freezer', 'freezer_door') | rule |
| 규칙 | freeze | 닭가슴살 | bottom | ('freezer', 'freezer_door') | rule |
| 규칙 | freeze | 고등어 | bottom | ('freezer', 'freezer_door') | rule |
| 규칙 | notes | 햄 | top | ('freezer', 'freezer_door') | rule |
| 규칙 | notes | 계란 | middle | top | rule |
| 규칙 | notes | 사과 | crisper | bottom | rule |
| 규칙 | mixed | 돼지고기 | bottom | ('freezer', 'freezer_door') | rule |
| 규칙 | mixed | 우유 | door | middle | rule |
| 에이전트 1 | mixed | 당근 | middle | crisper | ai |
| 에이전트 2 | same_name | 우유 | door | middle | rule |
| 에이전트 2 | same_name | 계란 | middle | door | rule |
| 에이전트 2 | same_name | 맥주 | door | bottom | rule |
| 에이전트 2 | same_name | 치즈 | middle | top | rule |
| 에이전트 2 | freeze | 돼지고기 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 2 | freeze | 닭가슴살 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 2 | freeze | 고등어 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 2 | notes | 햄 | top | ('freezer', 'freezer_door') | rule |
| 에이전트 2 | notes | 계란 | middle | top | rule |
| 에이전트 2 | notes | 사과 | crisper | bottom | rule |
| 에이전트 2 | mixed | 돼지고기 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 2 | mixed | 우유 | door | middle | rule |
| 에이전트 3 | same_name | 우유 | door | middle | rule |
| 에이전트 3 | same_name | 계란 | middle | door | rule |
| 에이전트 3 | same_name | 맥주 | door | bottom | rule |
| 에이전트 3 | same_name | 대파 | crisper | door | rule |
| 에이전트 3 | same_name | 치즈 | middle | top | rule |
| 에이전트 3 | freeze | 돼지고기 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 3 | freeze | 닭가슴살 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 3 | freeze | 고등어 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 3 | notes | 햄 | top | ('freezer', 'freezer_door') | rule |
| 에이전트 3 | notes | 계란 | middle | top | rule |
| 에이전트 3 | notes | 사과 | crisper | bottom | rule |
| 에이전트 3 | mixed | 돼지고기 | bottom | ('freezer', 'freezer_door') | rule |
| 에이전트 3 | mixed | 우유 | door | middle | rule |
