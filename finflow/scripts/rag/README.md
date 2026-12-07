# RAG 평가와 뉴스 검색 재현

FinFlow 프로젝트 디렉터리에서 실행한다. 금융용어·뉴스가 함께 든 ChromaDB와 Python 환경을 준비한다. 실제 평가에는 프로젝트의 Gemini 설정도 필요하다. [프로젝트 데이터 준비와 설정](../../README.md)

## 실제 Gemini 평가

```sh
python -m scripts.rag.evaluate --help
python -m scripts.rag.evaluate --cases scripts/rag/evaluation_cases.json > finflow-evaluation.json
```

CLI는 앱과 같은 `src.rag.ask_finflow()`를 기본값으로 호출한다. 기본 세트는 정의·비교·뉴스·모호한 질문·근거 부족 사례를 합쳐 18문항이다. 질문 분석, 재정렬, 답변 생성은 각각 Gemini를 호출할 수 있다. JSON에는 질문별 자동 판정, 실패 이유와 실행 오류, 응답 시간, 실제 답변, 검색 근거가 들어간다. 종료 코드는 전체 통과 `0`, 기준 미충족 또는 실행 오류 `1`, 입력 오류 `2`다. [질문 세트](evaluation_cases.json)

자동 판정은 기대 용어, 답변 표현 그룹, 뉴스 주제어 조건의 충족 여부를 나타낸다. 실제 결정이나 관측에 근거했는지, 모호한 전제를 밝혔는지, 유보가 적절했는지는 문항의 `manual_review`에 따라 답변과 검색 근거를 대조한다.

## LLM 채점 (Faithfulness, Answer Relevance)

```sh
python -m scripts.rag.judge finflow-evaluation.json --repeats 3 > finflow-judge.json
```

위 평가 CLI가 만든 보고서를 다시 읽어 채점한다. RAG는 다시 실행하지 않는다. 채점 근거는 답변 생성에 넘긴 것과 같은 형식으로 만든다. 금융용어 설명과 기사 제목·요약이 들어간다.

- **Faithfulness:** 답변의 사실 주장 가운데 근거로 뒷받침되는 비율이다. 주장이 없는 답변(보류·되묻기만 한 답변)은 `null`로 둔다.
- **Answer Relevance:** 1~5점이다. 문항의 `manual_review`를 채점 기준으로 함께 넘긴다.

`--repeats`로 같은 문항을 여러 번 채점하면 평균과 최댓값−최솟값(흔들림)이 남는다. 채점 호출이 실패하거나 형식이 틀리면 0점으로 넣지 않는다. 그 회차는 오류로 기록한다. 종료 코드는 전체 채점 완료 `0`, 채점 오류 한 건 이상 `1`, 입력 오류 `2`다. 채점기도 LLM이므로 사람 판정과의 일치도를 확인한 뒤에 개선 전후 비교에 쓴다.

## 저장된 검색어로 오프라인 재생

기록의 세대 `1795834875310250`과 파일 해시가 일치하는 로컬 색인 및 캐시된 `kekeappa/kor-static-embedding-128` 모델을 사용한다. 스크립트는 뉴스 검색만 호출하며, 색인을 임시 디렉터리에 복제하고 저장된 검색어와 시각으로 상위 5건을 출력한다. [평가 집계·질문 해시·색인 해시·저장 검색어](evaluation_record.json)

```sh
HF_HUB_OFFLINE=1 ANONYMIZED_TELEMETRY=False python -m scripts.rag.replay_news --chroma data/chroma > finflow-news-replay.json
HF_HUB_OFFLINE=1 ANONYMIZED_TELEMETRY=False python -m pytest tests
```

## 시장 원인 질문: 근거가 원인을 설명하는가 (#86)

"이번 주 코스피 변동 원인"처럼 변동의 원인을 묻는 질문은 [별도 세트](evaluation_cases_market_cause.json)로 잰다. 기존 18문항 파일에 넣지 않은 이유는 위 오프라인 재생 기록이 그 파일의 해시를 확인하기 때문이다.

```sh
python -m scripts.rag.cause_eval queries > queries.json                          # 검색어 생성 (Gemini)
python -m scripts.rag.cause_eval retrieve --chroma <고정 색인> --queries queries.json > ranking.json
python -m scripts.rag.cause_eval score --ranking ranking.json --labels labels.json > summary.json
```

- 상위 뉴스 근거마다 `원인 설명` / `사실만` / `무관` 라벨을 붙인다. 라벨은 질문마다 따로다. 같은 기사도 질문에 따라 원인 설명이기도 하고 무관하기도 하다.
- 지표: 상위 3·5건 중 원인 설명 비율, Hit@3(상위 3건에 원인 설명이 하나라도 있는 질문 수), 숫자만 다른 템플릿 중복 수, 매체 도메인 분포.
- 검색 순위를 바꾸는 PR은 같은 색인 사본, 같은 검색어, 같은 기준 시각으로 `retrieve`를 다시 돌려 After를 만든다. 새로 올라온 기사는 `score`가 라벨 없음으로 알려 준다. 라벨을 더한 뒤 다시 계산한다.
- `원인 설명`에는 앞으로의 변동 요인(예정된 이벤트, 전망의 근거)도 포함한다.
- Before: [2026-12-07 보고서](evaluation_results/2026-12-07-market-cause-before/report.md)
- After ③ 원인 질문 순위 조정: [보고서](evaluation_results/2026-12-07-market-cause-after-cause-intent/report.md)
- After ① 대상 판정을 제목 주제 위주로: [보고서](evaluation_results/2026-12-07-market-cause-after-title-subject/report.md). 실제 흐름 검증에서 약점이 드러난 검색어 2개와 예시 문구 1개를 더해 10문항으로 쟀다.

## 원인 질문 답변: 원인은 뉴스 근거로만 (#101)

원인 질문의 답변이 금융용어 설명의 일반론을 이번 일의 원인처럼 단정하는지 잰다.

```sh
python -m scripts.rag.cause_grounding run --chroma <고정 색인> --analysis analysis.json --repeats 3 --out runs.json   # 답변 생성 (Gemini)
python -m scripts.rag.cause_grounding judge --runs runs.json --out judged.json                                       # 원인 문장 분류 (Gemini)
python -m scripts.rag.cause_grounding score --judged judged.json > summary.json
```

- 답변은 `runs.json`에 하나 만들 때마다 저장한다. 같은 파일로 `run`을 다시 실행하면 이미 있는 (질문, 회차)는 건너뛰고 빠진 답변만 만든다. 기준 시각(`--as-of`)이 다른 파일과는 섞지 않는다.
- 분류만 다시 돌릴 때는 `judge`만 실행한다. 답변은 새로 만들지 않는다.
  - `--reuse judged.json`을 주면, 같은 분류 기준(`judge_version`)으로 같은 답변을 분류에 성공한 항목은 그대로 쓰고 나머지만 다시 분류한다.
  - 분류 결과 파일에는 근거 자료가 없어서 `--runs`로 쓸 수 없다. 그래서 기록 폴더에는 `runs*.json`을 함께 남긴다.

- 원인 문장마다 `news`(뉴스에 있음) / `general`(일반론임을 밝힘) / `unsupported`(근거 없는 단정)로 나눈다.
- 뉴스에 원인이 있는 질문(예: 이번 주 코스피 변동 원인)은 뉴스 근거 원인 문장이 줄지 않는지 함께 본다.
- 2026-12-07 결과: [보고서](evaluation_results/2026-12-07-cause-grounding/report.md)

## 기록된 검증 범위

| 검증 | 결과 |
| --- | --- |
| 2026년 11월 28일 실제 18문항 평가 | 자동 기준 13건 통과, 5건 미충족, 실행 오류 0건. 신규 11문항 중 7건 통과. [보고서](evaluation_results/2026-11-28/full-18-live-01/report.md) |
| 뉴스 개선 도중 실제 4문항 재평가 | 4건 모두 자동 기준 통과. 응답 모델 버전 `gemini-3.8-flash`. 이 결과는 기존 로컬 코드에서 수집했다. [보고서](evaluation_results/2026-11-28/news-search-4-live-01/report.md) |
| 최신 `main`에 이식한 코드의 고정 색인 재생 | 18개 저장 검색어 중 15개의 상위 5개 제목·URL·순서가 유지됐다. 기준금리 두 질문은 확정 보도가 1·2위에, 원·달러 관측 질문은 해당 장중 보도가 1위에 들었다. |
| 이식한 코드의 오프라인 테스트 | 195건과 하위 테스트 11건 통과. |
| 2026년 12월 6일 LLM 채점 기준선 | 18문항 × 3회 채점, 오류 0건. Faithfulness 평균 0.770, Answer Relevance 평균 4.59/5. 사람 판정과 대조하기 전이라 개선 비교에는 아직 쓰지 않는다. [보고서](evaluation_results/2026-12-06-judge-baseline/report.md) |

위 18문항과 뉴스 4문항을 실행한 뒤, 최신 `main`에 이식한 코드의 오프라인 테스트와 저장 검색어 재생을 확인했다. 최종 PR 브랜치(`64620bc`)에서는 고정 스냅샷으로 실제 Gemini 3문항을 추가 확인했다. 그때의 답변·검색 근거 대조와 미배포 상태는 PR에 기록했다. [PR #13의 최종 리뷰와 실측](https://github.com/gawounnx/finflow/pull/13)
