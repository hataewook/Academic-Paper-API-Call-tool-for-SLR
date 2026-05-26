# Web of Science 수동 수집 가이드


## 사전 준비

- KAIST 네트워크 안 또는 KAIST VPN 연결
- WoS Core Collection 구독 (KAIST 기관 인증으로 자동 적용)
- 작업 폴더: `resource/wos/` (없으면 생성)
- 쿼리 파일: 가장 최근 [export_db_queries.py](scripts/export_db_queries.py) 실행 결과 (`query/<timestamp>.txt`)

---

## 1. WoS 접속 & 검색

1. https://www.webofscience.com 에 접속합니다. (KAIST IP 자동 인증)
   - 인증이 안 되면 KAIST 도서관 페이지의 WoS 링크를 통해 EZproxy 경유로 접속합니다.
2. 상단 메뉴에서 **`Search` → `Advanced Search`** 선택.
3. 쿼리 입력란에 `query/<timestamp>.txt`의 **`[wos]`** 섹션 내용을 그대로 붙여넣습니다.
   - 예:
     ```
     TS=(( ( ( "bio*" ) AND ( "survey*" ) ) OR ( ( "virtual environment*" ) AND ( "virtual world*" ) ) ) NOT ( "stock price" )) AND PY=(1995-2026)
     ```
4. `Search` 버튼 클릭.
5. 결과 페이지 상단의 **총 결과 수**를 메모합니다. (몇 번 export할지 결정에 사용)

---

## 2. Export 설정

검색 결과 페이지에서:

1. 결과 리스트 상단의 **`Export ▾`** 드롭다운 클릭.
2. 형식 선택: **`Excel`** ← 본 가이드 기준
   - 대안: `Tab delimited file` (텍스트 인코딩 처리가 더 까다로움)
3. Export 모달에서 아래 두 가지를 설정합니다.

| 항목 | 값 |
|---|---|
| **Record Options** | `Records from 1 to 1000` (또는 남은 범위) |
| **Record Content** | **`Full Record`** ← 반드시 선택 (abstract·keywords 포함) |

4. `Export` 클릭 → `.xls` 또는 `.xlsx` 파일이 다운로드됩니다.

---

## 3. 1,000건 초과 시 반복 export

WoS는 한 번에 최대 1,000건만 export 가능하므로 분할 export 합니다.

| 회차 | Records from | Records to |
|---|---|---|
| 1 | 1 | 1000 |
| 2 | 1001 | 2000 |
| 3 | 2001 | 3000 |
| ... | ... | ... |

각 파일을 순서대로 다운로드합니다. (동일 검색 세션 유지)

---

## 4. 파일 저장 규칙

다운로드한 모든 파일을 `resource/wos/` 폴더에 다음 규칙으로 저장합니다.

```
resource/wos/
├── wos_<YYYYMMDD>_001.xlsx     ← Records 1-1000
├── wos_<YYYYMMDD>_002.xlsx     ← Records 1001-2000
└── wos_<YYYYMMDD>_003.xlsx     ← Records 2001-3000
```

- `<YYYYMMDD>` = export 수행 날짜 (예: `20260526`)
- 일련번호는 export 순서대로 `001`, `002`, `003`, ...
- 여러 차례에 걸쳐 수집한 경우 폴더를 분리하거나 날짜 접두로 구분합니다.

---

## 5. 변환 스크립트 실행

```bash
python scripts/import_wos.py --indir resource/wos --outdir results2
```

스크립트가 하는 일:

1. `--indir`(`resource/wos`)의 모든 `.xlsx` / `.xls` 파일을 읽음
2. WoS 필드 코드(AU, TI, DI 등)를 파이프라인의 21컬럼 스키마로 매핑
3. 여러 파일을 합치고 WoS UT(고유 ID) 기준으로 중복 제거
4. 결과를 `<outdir>/wos.csv`로 저장

> **현재 상태**: `scripts/import_wos.py`는 별도 작업으로 작성 예정입니다. 작성이 끝나면 위 명령을 그대로 실행하면 됩니다.

---

## 6. 다른 DB와 통합 (merge)

이후 기존 파이프라인과 동일하게 실행합니다.

```bash
python scripts/merge_csvs.py --outdir results2
```

`merge_csvs.py`는 `results2/` 안의 모든 CSV(scopus.csv, springer.csv, crossref.csv, dblp.csv, semanticscholar.csv, **wos.csv**)를 자동으로 발견하여 DOI/제목 기준으로 통합합니다.

전체 흐름을 한 번에 돌리려면:

```bash
# 1. 자동 처리 DB 실행 (Scopus, Springer, CrossRef, DBLP, Semantic Scholar)
python run_all.py results2

# 2. WoS 수동 export 결과 변환
python scripts/import_wos.py --indir resource/wos --outdir results2

# 3. 다시 merge + coverage 확인 (run_all.py의 마지막 두 단계)
python scripts/merge_csvs.py --outdir results2
python scripts/coverage_baseline.py --outdir results2
```

---

## 필드 매핑 (참고)

`import_wos.py`가 사용할 WoS 필드 코드 → 21컬럼 스키마 매핑:

| 21컬럼 스키마 | WoS 필드 코드 | 비고 |
|---|---|---|
| `source_db` | (고정값) | `"WoS"` |
| `db_id` | `UT` | 예: `WOS:000123456789` |
| `doi` | `DI` | |
| `title` | `TI` | |
| `first_author` | `AU` | `; ` 구분 중 첫 번째 |
| `authors` | `AF` | Full names 사용. 없으면 `AU` |
| `venue` | `SO` | Source/Journal name |
| `document_type` | `DT` | Article, Review, Proceedings Paper 등 |
| `publication_date` | `PD` + `PY` | "MON YYYY" 형식 |
| `year` | `PY` | |
| `volume` | `VL` | |
| `issue` | `IS` | |
| `pages` | `BP`-`EP` | |
| `issn` | `SN` | |
| `publisher` | `PU` | |
| `language` | `LA` | |
| `cited_by_count` | `TC` | Times Cited in Core Collection |
| `is_open_access` | `OA` | 있을 때만 (`Y` / 빈 값) |
| `keywords` | `DE` + `ID` | 저자 키워드 + KeywordsPlus, `; ` 결합 |
| `abstract` | `AB` | |
| `url` | (DOI 파생) | `https://doi.org/<DI>` |
| `matched_terms` | (빈 값) | merge 단계에서 활용 |

---

## 트러블슈팅

**Export 버튼이 없거나 회색**
- KAIST 기관 인증이 안 됐을 가능성. KAIST VPN을 재접속하거나 KAIST 도서관 페이지의 WoS 링크를 통한 EZproxy 경유 접근을 시도합니다.

**다운로드 파일이 비어있거나 abstract가 없음**
- Export 모달의 `Record Content`에서 `Full Record`를 선택하지 않으면 abstract/keywords가 빠집니다. 재export 합니다.

**`import_wos.py`가 컬럼을 찾지 못한다는 에러**
- WoS export의 헤더가 바뀌었을 가능성. 다운로드한 `.xlsx`의 첫 행(필드 코드)을 확인하고, [scripts/import_wos.py](scripts/) 내의 필드 매핑 dict를 업데이트합니다.

**중복 제거 후 결과가 적게 남음**
- 분할 export 시 동일 paper가 여러 파일에 들어갈 수 있습니다. UT 기준 dedup이라 정상입니다.

**Tab delimited(.txt) 파일을 사용하고 싶음**
- WoS 텍스트 export는 UTF-16 LE + BOM에 abstract 안 줄바꿈 포함으로 stdlib `csv` 모듈로는 안정적 파싱이 어렵습니다. Excel(.xlsx) export를 권장합니다.
