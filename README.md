# Postmetaverse SLR

메타버스/포스트 메타버스 관련 systematic literature review(SLR)를 위한 문헌 검색 파이프라인입니다.  
공통 검색식을 DB별 문법으로 변환하고, 여러 학술 DB 결과를 CSV로 수집한 뒤 중복 제거된 `merge.csv`를 만듭니다.

## 구성

- `resource/search_query.txt`: 기본 Boolean 검색식
- `query/`: DB별로 변환된 검색식 저장 위치
- `scripts/search_*.py`: Scopus, Springer, Crossref, Semantic Scholar, DBLP 검색
- `scripts/merge_csvs.py`: DB별 CSV 병합 및 중복 제거
- `baseline.csv`: 기준 논문 목록
- `results*/`: 검색 및 병합 결과

## 실행

```bash
./run_all.sh {output directory path}
```

```bash
./run_all.sh results2
```

결과 수를 제한해 테스트하려면: (보통 잡히는 논문이 너무 많아서 3000 정도로 제한하는것이 좋음. 그 이상 결과를 가져오려고 하면 오류 날때가 있음)

```bash
./run_all.sh results_pilot --max-results 200
```

파이프라인 순서:

1. `resource/search_query.txt`에 검색하고자 하는 쿼리 입력
2. `export_db_queries.py`로 DB별 검색식으로 변환. query 폴더에 저장됨. 
3. `search_*.py` 가 query 폴더의 가장 최근 파일 가져와서 검색 수행. 
2. 각 DB 검색 결과를 `<outdir>/{db}.csv`로 저장
3. DOI 또는 제목+저자 기준으로 중복 제거해 `<outdir>/merge.csv` 생성
4. `coverage_baseline.py`로 `baseline.csv` 대비 커버리지 출력

## API 키

일부 DB는 `.env` 또는 환경변수에 API 키가 필요합니다.
키 발급 방법은 [API_KEYS_GUIDE.md](API_KEYS_GUIDE.md)를 참고하세요.

```bash
SCOPUS_API_KEY=...
SCOPUS_INST_TOKEN=...
SPRINGER_META_API_KEY=... (Springer 같은 경우 API 한계가 명확. 빼고 하는 것도 괜찮을듯)
SPRINGER_OA_API_KEY=...
SEMANTIC_SCHOLAR_API_KEY=...
```

DBLP는 기본 설정에서 별도 키 없이 실행됩니다.
Semantic Scholar는 별도 키 없어도 되지만 키 있으면 호출 빨라짐.
Crossref는 라인 47 POLITE_EMAIL = "{이메일}" 로 설정 필요. 

## 개별 실행

```bash
python3 scripts/export_db_queries.py
python3 scripts/search_crossref.py --outdir results2 --max-results 200
python3 scripts/merge_csvs.py --outdir results2
python3 scripts/coverage_baseline.py --outdir results2
```
