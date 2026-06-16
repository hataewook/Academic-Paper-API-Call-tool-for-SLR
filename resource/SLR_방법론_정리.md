# Post-Metaverse SLR — 방법론 정리 (논문 작성용)

> 목적: Physicality–Virtuality–Sociality 3축 프레임의 **문헌적 타당성**과 **포스트 메타버스로의 확장**을 검증.
> 이 문서는 검색–선별–코딩 전 과정을 PRISMA 2020 흐름에 맞춰 정리한 것이며, 방법(Methods) 절과 PRISMA 흐름도 작성에 그대로 사용할 수 있다.
> ※ 검색 범위 2018–2026, 검색 시점 2026-06. PRISMA 수치는 §6에 확정 기재.

---

## 1. 연구 질문 (RQ)
- **RQ1**: 메타버스/포스트 메타버스 연구는 어떤 개념적 속성을 중심으로 정의되는가.
- **RQ2**: 문헌에서 Physicality, Virtuality, Sociality는 어떻게 측정·설명되는가.
- **RQ3**: 각 속성은 어떤 플랫폼·기술·응용 사례와 결합되는가.
- **RQ4**: 세 속성의 조합 패턴은 포스트 메타버스의 필요조건을 어떻게 시사하는가.

## 2. 데이터베이스 (9개)
Scopus · Web of Science Core Collection · IEEE Xplore · SpringerLink · ScienceDirect(Elsevier) · MDPI · DBLP · CrossRef · Semantic Scholar.
- **ACM Digital Library는 직접 검색하지 않음** — ACM 출판물이 Scopus·CrossRef·DBLP에 포괄 색인되어 중복 확보되기 때문. (방법 절에 명시)
- 검색 시점: 2026-06.

## 3. 검색 전략 (PRISMA: Identification)
**1차 핵심 검색식** — 메타버스 대상 추출 (DB별 네이티브 문법으로 번역):
```
( "metaverse*" OR "post-metaverse" OR "post metaverse" OR "next-generation metaverse"
  OR "immersive internet" OR "spatial internet" OR "virtual universe" )
NOT
( "6G" OR "5G" OR "beamforming" OR "MIMO" OR "spectral efficiency"
  OR "intrusion detection" OR "DDoS" OR "physical layer security"
  OR "surgical" OR "dental" OR "nursing" OR "radiology" )
```
- **OR 그룹**: 메타버스 계열 토픽 앵커.
- **NOT 그룹**: 메타버스의 구조적·속성적 관점과 무관한 **순수 통신 인프라·임상 시술** 연구를 배제(배제기준의 "일반 VR/AR/네트워크 연구" 조작화). Scopus/WoS는 `AND NOT`, CrossRef/DBLP는 client-side 제외로 적용.
- **연도**: 2018–2026 (메타버스 키워드 등장 이후. 2018–2020은 초기 개념·정의 문헌 확보용, 실제 문헌은 2022년부터 급증).
- 필드 범위: 가능한 DB는 제목·초록·키워드(TITLE-ABS-KEY 등)로 제한. (Springer 무료 키는 필드 제한이 프리미엄 전용이라 불가 → 4단계 자동 정제에서 보완.)

## 4. 선별 파이프라인 (단계별 구조)

> **핵심 설계 원칙**: 자동 단계는 *명백한 노이즈 제거*와 *우선순위화*에만 사용하고, **실질적인 포함/배제 판단은 전적으로 사람(2인)**이 수행한다. → 선별 편향(selection bias)을 피하기 위함. (특히 §5 참조)

| 단계 | 주체 | 내용 | 산출 |
|---|---|---|---|
| **0. 중복 제거** | 자동 | DOI 일치 OR (정규화 제목 + 제1저자) 일치로 dedupe | merge.csv |
| **1. 자동 정제** | 자동 | ① 토픽 앵커 필터: 메타버스 계열 용어가 제목·키워드·초록에 없는 레코드 제외(단순 색인 매칭 제거) ② 비학술 산출물 제외: 권두·색인, 정오표·철회, 학술대회 표지 레코드 | 정제된 후보 |
| **2. 제목·초록 스크리닝** | **사람 2인** | 포함·배제 기준으로 독립 스크리닝, 불일치는 논의 합의. 과도 배제 회피 | full-text 대상 |
| **3. 전문(full-text) 검토** | **사람 2인** | 메소드·결과·논의 중심으로 적격성 판정, 배제 사유 기록 | 최종 포함 |
| **4. 3축 코딩** | 사람(자동 사전채움) | 포함된 논문을 P/V/S 속성·수준으로 코딩(코드북) | 분석 데이터 |

**자동 보조 도구 (선별을 대체하지 않음, 우선순위화/정리용)**
- `core_relevant` 플래그: 메타버스를 **개념·구조적으로 다루는 신호**(제목의 framework·definition·taxonomy·architecture·paradigm 등 표지어, 메타버스 리뷰/서베이, 포스트 메타버스 직접 언급)로 후보를 **상단 정렬**. → 2단계 사람 스크리닝을 효율화하되, **하드 배제 아님**. 모든 레코드는 검토 대상으로 남는다.
- `axis_count`, `Physicality_YN/Virtuality_YN/Sociality_YN`: 4단계 코딩의 **사전채움**(사람이 검증·수정).

## 5. ⭐ 가장 중요한 방법론적 원칙 — 3축은 "선별"이 아니라 "코딩"
본 SLR은 3축 모델을 **검증**하는 것이 목적이다. 따라서 **3축을 선별(포함/배제) 기준으로 쓰면 순환논증**이 된다(3축에 맞는 것만 남기면 "문헌이 3축으로 구성된다"는 결론은 자명해지고, 3축으로 설명되지 않는 논문이나 3축이 놓치는 차원을 **반증할 수 없음**).
→ 그래서 **3축은 오직 4단계 코딩에서만**, 그것도 **사람이 포함시킨 논문 집합에 대해서만** 적용한다. 선별(2~3단계)은 3축과 **무관한** 기준(메타버스 토픽 적합성 + 개념·구조적 다룸)으로 한다.
**논문 문장 예시**: *"검증 대상인 Physicality–Virtuality–Sociality 3축은 문헌 선별 기준으로 사용하지 않았으며(순환논증 회피), 포함된 문헌에 대한 코딩·분석 단계에서만 적용하였다."*

## 6. PRISMA 흐름도 (본 크롤링 확정 수치, 2018–2026, 검색 2026-06)

### DB별 수집(Identification)
| DB | 수집(raw) | 비고 |
|---|---|---|
| Semantic Scholar | 13,762 | title+abstract bulk |
| CrossRef | 13,782 | query.title + relevance 필터 |
| Scopus | 12,231 | TITLE-ABS-KEY, cursor 전체수집 |
| Springer | 10,400 | meta v1(full-text 매칭) |
| DBLP | 262 | title |
| WoS | 2 | 수동 export |
| **합계 N₁** | **50,439** | |

### 흐름
```
Identification : DB 검색 N₁ = 50,439
Screening      : 자동 정제 제외 −9,471 (토픽앵커 −9,147 / 비학술 −324)
                 중복 제거       −21,088
                 → 고유 레코드 N₄ = 19,880
                 3축-무관 개념 사전선별(자동) → 후보 835
                   ├ 우선순위1 core = 583  (사람 1순위 검수)
                   ├ 우선순위2 도메인-scope 제외 = 138  (사람 2순위)
                   └ 우선순위3 강등 = 114 (2018–2024 & 인용=0) + 나머지 19,159
                 제목·초록·전문 사람 스크리닝 제외 (−)  → 전문검토 N₅ = (사람 확정)
Eligibility    : 전문 검토 배제 (−, 사유별 기록)
Included       : 최종 포함 N₆ = (사람 확정)  →  3축 코딩
```
- 자동 수치는 `merge_csvs.py` 로그(`Filtered out: ...`)·`classify_axes.py` 로그(`core_relevant = 1`)에서 그대로 나온다.
- N₅·N₆(사람 단계)는 스크리닝 시트에서 확정한다.

### 연도 분포 (고유 19,880편)
`2018:26 · 2019:30 · 2020:68 · 2021:211 · 2022:2,483 · 2023:5,008 · 2024:5,366 · 2025:4,963 · 2026:1,725`
→ 메타버스 문헌은 2022년부터 급증. core 후보 835편의 연도: `2021:12 · 2022:94 · 2023:201 · 2024:227 · 2025:215 · 2026:86` (2018–2020 = 0, 초기 문헌 희소).

## 6-1. core 835편 선별 기준 (정확한 정의)

고유 19,880편 각각의 **제목(Title)**·**초록(Abstract)** 텍스트에 대해, 아래 세 조건 중 **하나라도** 만족하면 `core_relevant=1`(전문 검수 후보). 평가는 위에서부터 순서대로 하며 첫 매칭으로 `core_reason`을 부여한다(세 사유는 상호배타적). 모든 매칭은 **대소문자 무시**. 구현: `scripts/classify_axes.py`.

**① postmetaverse (80편)** — 제목+초록에 다음 정규식 매칭
```
post.?metaverse | next.?generation metaverse | future of the metaverse | beyond the metaverse
```
(= post-metaverse, post metaverse, postmetaverse, next-generation/next generation metaverse, future of the metaverse, beyond the metaverse)

**② conceptual (266편)** — 제목에 `metaverse` 포함 **AND** 제목에 강한 개념·정의 표지어 매칭
```
conceptual | conceptualiz | concept of | defining | definition | redefin | taxonom |
ontolog | typology | what is | nature of | essence of | characteristics of |
dimensions of | properties of | a theory | theoriz | paradigm | continuum
```

**③ mv-review (489편)** — 제목에 `metaverse` 포함 **AND** 제목에 구조화된 리뷰 표지어 매칭
```
systematic review | systematic literature | scoping review | literature review |
bibliometric | meta-analysis | a survey | ": a survey" | state-of-the-art
```

**후보 합계 = 80 + 266 + 489 = 835편.**

**④ 도메인-scope 제외 (−152 → 최종 core 683편)** — 본 단계는 RQ1·RQ2(일반 프레임의 정의·측정)에 집중하므로, 위 후보 중 **제목에 협의의 응용 버티컬 또는 의료 도메인**이 명시된 것을 core에서 제외(우선순위2로 강등, 시트에 보존). 제외 키워드(제목 매칭):
```
tourism·hospitality·hotel·heritage·museum · agricultur·food·energy·smart grid ·
industr·manufactur·supply chain·construction·logistics·mining·maritime ·
bank·insurance·accounting·fintech · fashion·music·film·sport·athlet ·
health·medic·clinical·patient·surger·nurs·dental·therap·rehabilit·dementia·mental health·disease
```
- **education·marketing은 의도적으로 유지**: RQ2의 속성 측정(social presence·immersion·embodiment 등) 연구가 다수.
- **`economy/economic`는 제외하지 않음**: 가상경제는 Sociality 축 in-scope.
- RQ3(속성↔실제 서비스·응용)은 SLR 종료 후 실제 플랫폼을 직접 매칭하는 방식으로 별도 수행.
- 제외 사유는 `excluded_domain` 컬럼에 매칭어로 기록 → 완전 감사 가능, 사람이 되살릴 수 있음.

도메인 제외 후 core(임시): postmetaverse 73 · conceptual 215 · mv-review 395 = 683편.

**⑤ stale 0-인용 강등 (−114 → 최종 core 583편)** — 인용수를 최대한 정확히 확보한 뒤(병합 시 Scopus·Semantic Scholar·CrossRef 중 **최댓값** 채택, `scripts/enrich_citations.py`로 Semantic Scholar 추가 보정), **2018–2024년 발행 & 인용수=0**인 후보를 저영향으로 보고 우선순위3으로 강등. 2025–2026년 논문은 발행 1년 내외라 0 인용이 자연스러우므로 **제외 대상에서 빼고 유지**. 강등된 114편은 `stale_zero_cite=1`로 기록(감사 가능).

후보 835 → **core(우선순위1) = 583** (postmetaverse 58 · conceptual 163 · mv-review 362).

### 스크리닝 우선순위 (엑셀 시트 정렬)
`merge_classified.csv`는 `screen_priority` 컬럼으로 정렬되어 상단부터:
- **1 = core = 583** (사람 1순위 전문 검수)
- **2 = 도메인-scope 제외 = 138** (사람 2순위 재검토)
- **3 = 나머지 19,159** — 이 중 **stale 강등 후보 114편**(`stale_zero_cite=1`)과 비후보 19,045편.

감사용 필터: `core_reason`이 채워졌는데 우선순위3이면 강등된 후보 — `excluded_domain`이 있으면 도메인, `stale_zero_cite=1`이면 저인용 사유.

### 설계 원칙 (논문에 명시)
- **3축(Physicality/Virtuality/Sociality)을 선별에 일절 사용하지 않음** → 검증 대상으로 선별하는 순환논증(confirmation bias) 회피. 3축은 §4 4단계 *코딩*에서만 적용.
- ②③은 "metaverse가 제목에 등장하는" 논문으로 한정 → 주변적 언급·약한 표지어(framework/model 등) 배제.
- 이 기준은 **개념·정의·종합(리뷰) 문헌**으로 모집단을 좁히는 명시적 *scope 결정*이다. 순수 경험·응용 연구의 비중이 상대적으로 낮아지므로, 이를 scope·한계에 보고한다.
- core_relevant는 **자동 사전선별(pre-screen)**이며 최종 포함이 아니다. 835편 전부 사람의 전문 검토를 거쳐 최종 포함을 결정한다.

## 7. 신뢰성·타당성 (논문에 반드시 보고)
- **검토자 간 일치도**: 2단계·3단계 각각 Cohen's κ 보고.
- **재현성**: 검색식 전문, NOT 목록, 자동 정제 규칙, `core_relevant`/3축 키워드 사전, 분석 스크립트를 부록 또는 공개 저장소로 제공. (스크립트: `scripts/` — `export_db_queries.py`, `search_*.py`, `merge_csvs.py`, `classify_axes.py`)
- **(권장) Recall 검증**: 자동 정제에서 제외된 레코드의 무작위 표본(예: 200건)을 사람이 검토해 위음성률 보고 → 자동 단계 정당성 강화.
- **3축 모델 타당성 검토(결과 절)**: 각 축 하위요소 빈도, 논문의 3축 배치 시각화, 축별 수준(0–3) 분포, 실제 플랫폼 사례 배치. → "기존 서비스가 3축의 일부에 치중, 빈 영역이 포스트 메타버스"라는 통찰 도출.

## 8. 한계 (Limitations에 명시)
- 자동 토픽앵커·NOT 필터는 키워드 기반이므로, 제목·초록에 신호가 드러나지 않는 적격 논문을 일부 누락할 수 있음.
- `core_relevant` 우선순위화는 개념·구조 문헌을 상단에 두므로, 검토 순서에 영향을 줄 수 있음(단, 배제는 사람이 결정).
- Springer 무료 API 키의 필드 제한 불가로 일부 노이즈는 다운로드 후 정제로 처리.
- 영어 문헌·2018–2026 한정.
- CrossRef는 정확 일치 title 검색을 지원하지 않아 relevance 검색 후 제목/초록 용어 매칭으로 후처리 필터링함(다단어 용어의 long-tail 제거).

---
### 부록: 스크립트 ↔ 단계 매핑
| 스크립트 | 역할 |
|---|---|
| `scripts/export_db_queries.py` | 검색식(§3)을 DB별 문법으로 번역 |
| `scripts/search_*.py` | DB별 크롤링 (scopus/springer/crossref/semanticscholar/dblp), WoS는 xlsx import |
| `scripts/merge_csvs.py` | 중복 제거(0단계) + 자동 정제(1단계) + 인용수 최댓값 병합 |
| `scripts/enrich_citations.py` | Semantic Scholar로 후보 인용수 추가 보정(DOI 기준 max) |
| `scripts/classify_axes.py` | `core_relevant`·우선순위화·도메인 제외·stale 0-인용 강등 + 3축 코딩 사전채움 |
| `run_all.py` | 위 전 과정 일괄 실행 |
