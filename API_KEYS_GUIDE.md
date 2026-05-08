# API 키 발급 가이드

이 문서는 `search_scopus.py`, `search_springer.py`, `search_semanticscholar.py` 실행에 필요한 API 키를 발급받고 `.env`에 설정하는 방법을 정리합니다.

> 확인일: 2026-05-08  
> 각 서비스의 정책, 무료 사용량, 승인 방식은 바뀔 수 있으므로 실제 발급 전 공식 페이지를 다시 확인하세요.

## .env 설정 위치

프로젝트 루트의 `.env` 파일에 아래 형식으로 저장합니다.

```bash
SCOPUS_API_KEY=...
SCOPUS_INST_TOKEN=...
SPRINGER_META_API_KEY=...
SPRINGER_OA_API_KEY=...
SEMANTIC_SCHOLAR_API_KEY=...
```

`SCOPUS_INST_TOKEN`, `SPRINGER_OA_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`는 상황에 따라 선택 사항입니다.

## Scopus / Elsevier

공식 페이지:

- Elsevier Developer Portal: https://dev.elsevier.com/
- Scopus APIs 안내: https://dev.elsevier.com/sc_apis.html
- Elsevier API 인증 안내: https://nonprod-devportal.elsevier.com/tecdoc_api_authentication.html

발급 절차:

1. https://dev.elsevier.com/ 에 접속합니다.
2. Elsevier 계정으로 로그인합니다. 계정이 없으면 먼저 회원가입합니다.
3. 상단의 `My API Key` 또는 `I want an API Key`를 선택합니다.
4. 애플리케이션/프로젝트 정보를 입력하고 API 키를 발급받습니다.
5. 발급받은 값을 `.env`에 저장합니다.

```bash
SCOPUS_API_KEY=발급받은_elsevier_api_key
```

기관 구독이 필요한 경우:

- Scopus API의 기본 키만으로는 일부 데이터 또는 `COMPLETE` view 접근이 제한될 수 있습니다.
- Elsevier는 기관 구독자의 경우 기본적으로 기관 IP 기반 인증을 사용합니다.
- 학교/기관 네트워크 밖에서 사용하거나 프록시 환경에서 접근해야 하면 Elsevier 지원팀을 통해 Institutional Token 발급을 문의해야 할 수 있습니다.
- Institutional Token을 받은 경우 아래처럼 추가합니다.

```bash
SCOPUS_INST_TOKEN=발급받은_institutional_token
```

이 프로젝트에서는 Scopus 요청 시 `SCOPUS_API_KEY`를 `X-ELS-APIKey` 헤더로, `SCOPUS_INST_TOKEN`이 있으면 `X-ELS-Insttoken` 헤더로 보냅니다.

## Springer Nature

공식 페이지:

- Springer Nature Developer Portal: https://dev.springernature.com/
- Springer Nature API support: https://support.springernature.com/en/support/solutions/articles/6000195668-springer-nature-link-api-details
- API terms: https://dev.springernature.com/terms-conditions

발급 절차:

1. https://dev.springernature.com/ 에 접속합니다.
2. `Register` 또는 API plan 관련 버튼을 눌러 계정을 만듭니다.
3. 필요한 API를 선택합니다.
   - Meta API: 논문/챕터 등 메타데이터 검색용
   - Open Access API: OA 문헌의 메타데이터와 가능한 경우 full-text 접근용
4. 무료 또는 유료 plan을 선택하고 키를 발급받습니다.
5. 발급받은 키를 `.env`에 저장합니다.

```bash
SPRINGER_META_API_KEY=발급받은_meta_api_key
SPRINGER_OA_API_KEY=발급받은_open_access_api_key
```

이 프로젝트의 기본 Springer 검색은 `--endpoint meta_v1`이고, 이때 `SPRINGER_META_API_KEY`를 사용합니다. `--endpoint openaccess`로 실행하면 `SPRINGER_OA_API_KEY`를 사용합니다.

주의할 점:

- Springer Nature는 Meta API, Open Access API, Full Text/TDM API 등 API별 접근 범위와 plan이 다릅니다.
- `meta_v2`, 고급 필터, 높은 rate limit 등은 premium plan이 필요할 수 있습니다.
- API 약관상 rate limit 우회, 키 여러 개 생성으로 제한 회피, 허용되지 않은 TDM 사용은 금지됩니다.

## Semantic Scholar

공식 페이지:

- Semantic Scholar API overview: https://www.semanticscholar.org/product/api
- API documentation: https://api.semanticscholar.org/api-docs/

발급 절차:

1. https://www.semanticscholar.org/product/api 에 접속합니다.
2. `Request an API Key`를 선택합니다.
3. 이름, 이메일, 사용 목적 등 요청 양식을 작성합니다.
4. 승인되면 이메일로 API 키를 받습니다.
5. 받은 키를 `.env`에 저장합니다.

```bash
SEMANTIC_SCHOLAR_API_KEY=발급받은_semantic_scholar_api_key
```

이 프로젝트에서는 Semantic Scholar 키가 없어도 public quota로 실행할 수 있습니다. 다만 키를 넣으면 요청 식별과 rate limit 측면에서 더 안정적으로 사용할 수 있으며, 요청 시 `x-api-key` 헤더로 전달됩니다.

## 설정 확인

키를 저장한 뒤 짧게 smoke test를 실행합니다.

```bash
python3 scripts/search_scopus.py --max-results 5 --outdir results_api_test
python3 scripts/search_springer.py --max-results 5 --outdir results_api_test
python3 scripts/search_semanticscholar.py --max-results 5 --outdir results_api_test
```

401 또는 403 오류가 나면 다음을 확인하세요.

- `.env` 파일이 프로젝트 루트에 있는지
- 키 이름이 정확한지
- 발급받은 키가 해당 API endpoint에 활성화되어 있는지
- Scopus의 경우 기관 구독/IP 인증 또는 Institutional Token이 필요한 상황인지
- Springer의 경우 선택한 endpoint가 현재 plan에서 지원되는지
