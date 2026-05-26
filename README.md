# Postmetaverse SLR

systematic literature review(SLR)를 위한 문헌 검색 파이프라인.
공통 Boolean 검색식을 DB별 문법으로 자동 변환하고, 여러 학술 DB 결과를 CSV로 수집한 뒤 중복 제거된 `merge.csv`로 통합합니다.

## 데이터베이스 커버리지

| DB | 처리 방식 | 비고 |
|---|---|---|
| Scopus | 자동 (API) | Elsevier API key |
| SpringerLink | 자동 (API) | Springer Meta API key |
| CrossRef | 자동 (API) | ACM 출판물도 여기서 색인됨 |
| Semantic Scholar | 자동 (API) | API key 권장 (없어도 동작) |
| DBLP | 자동 (API) | 별도 키 불필요 |
| **Web of Science** | **수동 export + 자동 통합** | abstract 필요 / Starter API는 abstract 미포함. [WOS_MANUAL_GUIDE.md](WOS_MANUAL_GUIDE.md) 참고 |
| ACM Digital Library | 생략 | CrossRef + DBLP가 ACM venue 거의 모두 커버 |
| ISO | 생략 | 동료심사 학술 논문이 아님 (필요 시 별도 부록) |

## 폴더 구조

```
.
├── resource/
│   ├── search_query.txt   # 기본 Boolean 검색식 (사용자가 작성)
│   └── wos/               # WoS 수동 export 파일을 두는 곳 (*.xlsx)
├── query/                 # DB별로 변환된 검색식 (자동 생성)
├── scripts/               # 검색·변환·병합 스크립트
├── baseline.csv           # 기준 논문 목록 (커버리지 평가용)
├── results*/              # 검색 + 병합 결과
└── logs/                  # 실행 로그 (자동 생성)
```

## 실행

### WoS까지 포함한 전체 흐름

WoS는 abstract 수집을 위해 웹 수동 export가 필요합니다. 전체 흐름은 두 번의 `run_all.py` 실행으로 마무리됩니다:

```bash
# 1) 첫 실행 — 자동 DB 수집 + 검색식 파일(query/<timestamp>.txt) 생성
python run_all.py results_test

# 2) 수동 WoS export
#    - query/<timestamp>.txt 의 [wos] 섹션을 https://www.webofscience.com 에 붙여넣기
#    - Full Record + Excel 형식으로 export
#    - resource/wos/wos_<YYYYMMDD>_NNN.xlsx 로 저장
#    상세 절차: WOS_MANUAL_GUIDE.md

# 3) 두 번째 실행 — resource/wos/ 의 파일이 자동 감지되어 import_wos.py 실행 + 재merge
python run_all.py results_test
```

### 결과 수 제한 (테스트용)

논문이 너무 많이 잡히면 일부 DB에서 오류가 날 수 있으므로 3,000건 정도로 제한하는 게 안정적입니다:

```bash
python run_all.py results_pilot --max-results 3000
```

`--max-results`를 명시하지 않으면 기본 10으로 동작합니다 (smoke test).

### 연도 범위 변경

기본은 `2018-2026`입니다 ([scripts/export_db_queries.py](scripts/export_db_queries.py)의 `DEFAULT_START_YEAR` / `DEFAULT_END_YEAR`). 특정 실행에서만 다른 범위로 돌리려면 `outdir` **앞에** 플래그를 넣습니다 (argparse `REMAINDER` 구조상 순서가 중요):

```bash
python run_all.py --start-year 2020 --end-year 2024 results_recent
```

각 DB의 native 문법(`PUBYEAR > 2019 AND PUBYEAR < 2025`, `PY=(2020-2024)` 등)으로 자동 변환됩니다.

### 부분 실행 (WoS만 추가 갱신하고 싶을 때)

전체 파이프라인을 재실행하지 않고 WoS만 갱신:

```bash
python scripts/import_wos.py --outdir results2
python scripts/merge_csvs.py --outdir results2
python scripts/coverage_baseline.py --outdir results2
```

### 여러 run 결과 합치기 (`combine_runs.py`)

서로 다른 키워드 세트나 여러 날에 걸쳐 `run_all.py`를 여러 번 돌린 뒤(`results_meta_0/`, `results_meta_1/`, `results_xr_0/` 등), 각각의 `merge.csv`를 **하나의 통합 corpus**로 합치고 싶을 때 사용합니다.

```bash
# 1) 명시적으로 폴더 지정
python scripts/combine_runs.py \
  --inputs results_meta_0 results_meta_1 results_xr_0 \
  --output results_combined

# 2) 또는 glob 패턴으로 한 번에
python scripts/combine_runs.py \
  --pattern "results_*_*" \
  --output results_combined
```

동작:

- 각 입력 폴더에서 `merge.csv` 1개씩 읽고 display 헤더(`DB Source`, `Title`, ...)를 내부 snake_case로 정규화
- `merge_csvs.py`와 **동일한 union-find 중복 제거** 적용 (DOI 일치 OR 정규화된 title + first-author 성)
- `source_db`·`matched_terms`·`db_id`는 누적 결합되어 어떤 원천 run에서 잡혔는지 추적 가능
- `<output>/merge.csv`로 저장 (display 헤더 + 22컬럼 스키마 유지)

전체 corpus 확정 후 [scripts/coverage_baseline.py](scripts/coverage_baseline.py)를 `--outdir results_combined`로 호출해서 baseline 매칭률을 재확인할 수 있습니다.

## API 키

`.env` 파일을 프로젝트 루트에 두고 아래 변수를 설정합니다. 발급 절차는 [API_KEYS_GUIDE.md](API_KEYS_GUIDE.md) 참고.

```bash
# Elsevier (Scopus + ScienceDirect 공용)
SCOPUS_API_KEY=...
SCOPUS_INST_TOKEN=...                # 기관 인증용 (선택)

# Springer Nature
SPRINGER_META_API_KEY=...
SPRINGER_OA_API_KEY=...               # Open Access endpoint용 (선택)

# Semantic Scholar (없어도 public quota로 동작)
SEMANTIC_SCHOLAR_API_KEY=...
```

- **Scopus**: 기본값으로 `COMPLETE` view를 호출하여 abstract를 받아옵니다. KAIST 내부 IP에서는 institutional access가 자동 적용되어 별도 토큰 없이 동작합니다. 기관 외부에서 실행할 때는 `SCOPUS_INST_TOKEN`을 설정하거나 `--view STANDARD`로 override 하세요 (이 경우 abstract는 빠집니다).
- **DBLP, CrossRef**: 별도 키 불필요
- **CrossRef**: polite pool 이메일은 [scripts/search_crossref.py](scripts/search_crossref.py)의 `POLITE_EMAIL` 상수에서 설정
- **Web of Science**: API 사용 안 함 (수동 export 방식, 키 불필요)

## 최종 출력 (`merge.csv`)

최종 통합 파일은 `<outdir>/merge.csv`이며, 컬럼 순서는 아래와 같습니다.

| # | 컬럼 | 비고 |
|---|---|---|
| 1 | `DB Source` | 원천 DB(여러 DB에서 잡힌 경우 `; ` 결합) |
| 2 | `Title` | |
| 3 | `Author(s)` | `; ` 구분 |
| 4 | `Year` | |
| 5 | `DOI` | |
| 6 | `Abstract` | Scopus는 COMPLETE view에서만 채워짐 |
| 7~22 | `db_id`, `first_author`, `venue`, `document_type`, `publication_date`, `volume`, `issue`, `pages`, `issn`, `publisher`, `language`, `cited_by_count`, `is_open_access`, `keywords`, `url`, `matched_terms` | 보조 메타데이터 (snake_case) |

per-DB CSV(`scopus.csv`, `springer.csv` 등)는 기존 schema(22컬럼 snake_case)를 유지합니다. 컬럼 재배치는 최종 `merge.csv`에서만 적용됩니다.

## 개별 스크립트

```bash
python scripts/export_db_queries.py                                    # 검색식 변환
python scripts/search_crossref.py --outdir results2 --max-results 200  # 개별 DB 검색
python scripts/import_wos.py --outdir results2                         # WoS Excel → CSV 변환
python scripts/merge_csvs.py --outdir results2                         # CSV 병합 + 중복 제거
python scripts/coverage_baseline.py --outdir results2                  # baseline 대비 커버리지
python scripts/combine_runs.py --pattern "results_*" --output results_all  # 여러 run 통합
```
