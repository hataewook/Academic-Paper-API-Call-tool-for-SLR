# API 키 발급 가이드

이 문서는 SLR 파이프라인에서 사용하는 학술 DB API 키를 발급받고 `.env`에 설정하는 방법을 정리합니다. 대상 DB: Scopus, SpringerLink, ScienceDirect, Web of Science, IEEE Xplore, ACM Digital Library, ISO, Semantic Scholar.

> 확인일: 2026-05-26
> 각 서비스의 정책, 무료 사용량, 승인 방식은 바뀔 수 있으므로 실제 발급 전 공식 페이지를 다시 확인하세요.

## .env 설정 위치

프로젝트 루트의 `.env` 파일에 아래 형식으로 저장합니다.

```bash
# Elsevier (Scopus + ScienceDirect 공용)
SCOPUS_API_KEY=...
SCOPUS_INST_TOKEN=...

# Springer Nature
SPRINGER_META_API_KEY=...
SPRINGER_OA_API_KEY=...

# Web of Science (Clarivate)
WOS_API_KEY=...

# IEEE Xplore
IEEE_API_KEY=...

# Semantic Scholar
SEMANTIC_SCHOLAR_API_KEY=...
```

`SCOPUS_INST_TOKEN`, `SPRINGER_OA_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`는 상황에 따라 선택 사항입니다.

ACM Digital Library와 ISO는 공개 검색 API를 제공하지 않으므로 별도 키가 없습니다. 자세한 대안은 아래 해당 섹션을 참고하세요.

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

## ScienceDirect (Elsevier)

ScienceDirect는 Scopus와 동일한 Elsevier Developer Portal을 사용합니다. 위 Scopus 섹션에서 발급받은 `SCOPUS_API_KEY`가 그대로 ScienceDirect Search/Article Retrieval API에서 사용됩니다. 별도 가입은 필요 없습니다.

공식 페이지:

- ScienceDirect APIs 안내: https://dev.elsevier.com/sd_apis.html
- ScienceDirect Search API: https://dev.elsevier.com/documentation/ScienceDirectSearchAPI.wadl

주의할 점:

- ScienceDirect Search API(메타데이터 검색)는 일반 `SCOPUS_API_KEY`로 호출 가능합니다.
- ScienceDirect Article Retrieval(full-text)은 기관 구독 + `SCOPUS_INST_TOKEN` 또는 기관 IP 인증이 필요합니다.
- 요청 시 헤더는 Scopus와 동일하게 `X-ELS-APIKey`, (선택) `X-ELS-Insttoken`을 사용합니다.

## Web of Science (Clarivate)

공식 페이지:

- Clarivate Developer Portal: https://developer.clarivate.com/
- Web of Science Starter API: https://developer.clarivate.com/apis/wos-starter
- Web of Science Expanded / Lite API: https://developer.clarivate.com/apis/wos

발급 절차:

1. https://developer.clarivate.com/ 에 접속하여 회원가입/로그인합니다.
2. `APIs` 메뉴에서 "Web of Science Starter API"를 선택합니다. (무료 trial 제공)
3. `Subscribe` 또는 `Get Free Trial`을 눌러 사용 신청을 합니다. 사용 목적(학술 연구/SLR 등)을 기재합니다.
4. 승인 후 `My Apps` 또는 `Subscriptions` 화면에서 API key를 확인합니다.
5. 발급받은 키를 `.env`에 저장합니다.

```bash
WOS_API_KEY=발급받은_wos_api_key
```

주의할 점:

- Starter API는 무료지만 quota(월 단위 호출 수)와 반환 필드가 제한됩니다. 정확한 한도는 발급 시점에 확인해야 합니다.
- 전체 메타데이터(인용 정보, KeyWords Plus 등)와 높은 quota가 필요하면 Web of Science Expanded API 기관 구독이 필요합니다.
- 요청 시 키는 `X-ApiKey` 헤더로 전달합니다.

## IEEE Xplore

공식 페이지:

- IEEE Developer Portal: https://developer.ieee.org/
- IEEE Xplore API 안내: https://developer.ieee.org/docs

발급 절차:

1. https://developer.ieee.org/ 에 접속하여 IEEE 계정으로 로그인합니다. (계정 없으면 무료 가입)
2. 상단의 `Get Started` 또는 `Register New Application`을 선택합니다.
3. 애플리케이션 이름, URL, 사용 목적(학술 연구/SLR 등) 등 요청 양식을 작성합니다.
4. 승인은 즉시 ~ 영업일 기준 수 일 소요됩니다. 비상업 학술 연구 목적은 일반적으로 승인됩니다.
5. 승인 후 `My Apps`에서 API key를 확인하고 `.env`에 저장합니다.

```bash
IEEE_API_KEY=발급받은_ieee_api_key
```

주의할 점:

- 무료 plan은 일일 호출 수(약 200건 내외)와 결과 수가 제한됩니다.
- 키는 URL 파라미터 `&apikey=...` 또는 헤더 방식으로 전달합니다. 공식 문서를 따라 사용하세요.
- IEEE Xplore API 약관상 결과의 영구 저장/재배포는 제한될 수 있습니다. SLR 분석 외 용도에 주의하세요.

## ACM Digital Library

ACM은 검색용 공개 REST API를 제공하지 않습니다. 따라서 별도 API key가 없으며, `.env`에 추가할 환경변수도 없습니다.

대안:

- **CrossRef를 통한 우회 수집(권장)**: ACM에서 출판한 논문의 DOI 메타데이터는 대부분 CrossRef에 색인되어 있어 이미 `search_crossref.py`로 수집됩니다. 필요 시 결과를 `publisher` 또는 `container-title` 기준으로 필터링하여 ACM 출판물만 추출할 수 있습니다.
- **ACM 사이트 수동 export**: https://dl.acm.org/ 검색 후 `Export Citations`(BibTeX/CSV/RIS)로 다운로드하여 `merge_csvs.py`로 합칩니다.
- **TDM(Text & Data Mining) 신청**: 대규모 자동 수집이 필요하면 ACM과 별도 TDM 라이선스를 협의해야 합니다. 일반 SLR 범위에서는 거의 사용하지 않습니다.

## ISO

ISO(International Organization for Standardization)는 공개 검색 API를 제공하지 않습니다. 표준 문서는 일반적으로 유료 구매가 필요하며, 메타데이터 자동 수집은 공식적으로 지원되지 않습니다. 별도 API key가 없으며 `.env` 환경변수도 없습니다.

대안:

- ISO Online Browsing Platform(OBP)/검색 페이지: https://www.iso.org/search.html 에서 수동 검색 후 표준 번호와 제목을 수동으로 정리.
- 국가 표준 기관(KS, ANSI, BSI, DIN 등)을 통한 메타데이터 접근.
- 대부분의 SLR에서는 ISO 표준은 full-text가 아닌 인용/맥락 자료로만 포함되므로, 별도 표를 만들어 수기로 관리하는 방식을 권장합니다.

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
- 키 이름이 정확한지 (`WOS_API_KEY`, `IEEE_API_KEY` 등 새로 추가된 변수 포함)
- 발급받은 키가 해당 API endpoint에 활성화되어 있는지
- Scopus / ScienceDirect의 경우 기관 구독/IP 인증 또는 Institutional Token이 필요한 상황인지
- Springer의 경우 선택한 endpoint가 현재 plan에서 지원되는지
- Web of Science Starter API의 월 quota가 남아있는지
- IEEE 신청이 아직 승인 대기 중인지 (`My Apps`에서 상태 확인)
