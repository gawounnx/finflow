# 시장 원인 질문 평가 · 출처 등급 적용 (#86 ②)

`origin/main`의 `8acec77`에서 출처 가중치를 적용하기 전에 기준선을 재실행했다. 전후 모두 [고정 검색어와 기준 시각](../2026-12-07-market-cause-after-title-subject/queries.json), [스냅샷 세대 1796612454094442](../2026-12-07-market-cause-after-title-subject/snapshot.json), 동일한 검색 설정을 사용했다. 스냅샷 압축 파일의 SHA-256이 기존 기록과 일치함을 확인했다.

출처 등급은 매체 유형과 주 분야로만 분류했다. 원인 질문에 대상이 뚜렷하면 기존 점수에 최대 ±0.75점을 반영한다. 1등급이어도 기존 원인 점수 조정값이 0 이하면 가점을 주지 않는다. 미등록 매체는 2등급으로 처리한다. 기존 순위·목록형 기사 감점을 유지했다.

| 지표 | 적용 전 | 적용 후 |
| --- | ---: | ---: |
| Hit@3 | 8/10 | 8/10 |
| MRR@3 | 0.700 | 0.700 |
| 상위 3개 중 원인 설명 | 15/30 (50.0%) | 16/30 (53.3%) |
| 상위 5개 중 원인 설명 | 24/50 (48.0%) | 25/50 (50.0%) |
| 상위 3개 출처 등급별 기사 수 (1 / 2 / 3) | 12 / 16 / 2 | 13 / 16 / 1 |
| 상위 5개 템플릿 중복 | 0 | 0 |

MRR@3은 각 질문의 상위 3개에서 첫 원인 설명 기사의 역순위를 평균한다. 해당 기사가 없으면 0점이다. 상위 5개를 모두 채점했으며 기존 라벨에 없던 질문·기사 쌍 하나는 [추가 라벨](labels-added.json)에 기록했다.

대표 질문인 ‘이번 주 코스피 변동 원인’의 상위 3개 기사와 원인 설명 판정은 같았다. ‘최근 원·달러 환율이 오른 이유’의 운영 검색어 고정 케이스에서는 환율 수준을 전하는 기사 대신 유가와 미 국채 금리 상승에 따른 원·달러 NDF 움직임을 설명한 기사가 3위에 들어왔다.

기존 18문항은 저장 검색어로 같은 스냅샷에서 재실행했고, 전후 상위 5개 URL과 순서가 18/18 일치했다. 답변 생성은 실행하지 않았다.

## 기준선 상위 3개

기존 평가의 10개 케이스를 모두 사용했다. 유형은 시장 원인이며, 같은 질문의 고정 검색어 변형도 포함한다. O는 원인 설명, X는 사실만 전달하거나 질문과 무관한 기사다.

| 질문 ID | 상위 기사 순서 (출처 · 제목 · 판정) | Hit@3 | 역순위@3 | 원인 설명 비율 |
| --- | --- | ---: | ---: | ---: |
| `kospi-weekly-cause` | 1. chosun.com · 5000선 유지할까? 코스피 심층 진단 · O<br>2. slist.kr · 코스피, FOMC·옵션 만기 앞두고 변동성 가능성↑…반도체주·외국인 수... · O<br>3. biz.sbs.co.kr · 5100 찍고 반등…코스피 상승 전환 · O | 1 | 1.000 | 3/3 |
| `rate-and-bank-stocks` | 1. kukinews.com · 은행권 예금금리 줄인상…농협銀, 주담대 금리 인하 · X<br>2. sedaily.com · AI·양자컴 보안 위협에 ‘비트코인’ 흔들…美 금리인상까지 겹악재 · X<br>3. news.kbs.co.kr · 미 금리 인상 유력한데…워시 입에 주목해야 하는 이유는? [잇슈 머니] · X | 0 | 0.000 | 0/3 |
| `fx-and-prices` | 1. pinpointnews.co.kr · 금융·법률·기업 데이터에 돈 몰린다…무디스 상승에 국내 수혜주는? · X<br>2. edaily.co.kr · 美 고용 쇼크에 꺾인 강달러…반도체 네고에 환율 추가 하락[외환브리핑... · X<br>3. ajunews.com · [특징주] 항공주, 국제유가·환율 하락에 기대감…제주항공, 13%대 상승 · X | 0 | 0.000 | 0/3 |
| `chip-stocks-rise-reason` | 1. ziksir.com · 반도체주 반등 시도…삼성전자·SK하이닉스 프리마켓서 동반 상승 · O<br>2. jeonmae.co.kr · [특징주] '반도체 소부장주' 삼성전기, AI 투심 개선 조짐 영향 '상승' · O<br>3. widedaily.com · 역대급 실적에도 주가 40~50% 급락…삼성전자·SK하이닉스 경영진, 자사... · X | 1 | 1.000 | 2/3 |
| `krw-usd-rise-reason` | 1. goodkyung.com · [다음주 환율전망] 강달러에도 원화 강세…반도체發 환율 하락 이어지나 · O<br>2. view.asiae.co.kr · [사설]'개인투자자 美 투자확대' 상수로 놓고 환율 대책 새로 수립하라 · O<br>3. joseilbo.com · 원·달러 환율, 1318.2원…달러, 美 고용 부진에 하락 · O | 1 | 1.000 | 3/3 |
| `foreign-net-selling-reason` | 1. edaily.co.kr · 美 고용 쇼크에 꺾인 강달러…반도체 네고에 환율 추가 하락[외환브리핑... · X<br>2. thefairnews.co.kr · [더페어 돋보기] 단기 매물 소화 거치는 국내 증시…12월 FOMC·반도체 실... · O<br>3. thefairnews.co.kr · [심층분석] 단기 매물 소화 거치는 국내 증시…연말·내년 코스피 향방... · O | 1 | 0.500 | 2/3 |
| `treasury-yield-move-background` | 1. jemin.com · 美 국채금리 움직임에 월가 촉각…12월 연준 통화정책 향방 주목 · X<br>2. ziksir.com · [금융 직썰] 연준 긴축 시계 더 길어지나…한은, 금리·시장 조달비용 ... · O<br>3. segye.com · [김정식칼럼] 금리정책의 딜레마 · X | 1 | 0.500 | 1/3 |
| `krw-usd-rise-reason-live` | 1. edaily.co.kr · 美 고용 쇼크에 꺾인 강달러…반도체 네고에 환율 추가 하락[외환브리핑... · O<br>2. view.asiae.co.kr · [사설]'개인투자자 美 투자확대' 상수로 놓고 환율 대책 새로 수립하라 · O<br>3. christiantoday.co.kr · 일본 엔화 환율 800원대 위협...원달러 환율 1310원대, 엔저 어디까지 · X | 1 | 1.000 | 2/3 |
| `foreign-net-selling-reason-live` | 1. thefairnews.co.kr · [심층분석] 단기 매물 소화 거치는 국내 증시…연말·내년 코스피 향방... · O<br>2. edaily.co.kr · 美 고용 쇼크에 꺾인 강달러…반도체 네고에 환율 추가 하락[외환브리핑... · X<br>3. queen.co.kr · [오늘증시] 코스피 4거래일 연속 상승…외국인 9200억 순매수, 반도체주... · X | 1 | 1.000 | 1/3 |
| `fx-impact-on-prices` | 1. munhwa.com · 환율은 안정됐지만… 소비자물가 석달째 2%대 후반 · O<br>2. christiantoday.co.kr · 일본 엔화 환율 800원대 위협...원달러 환율 1310원대, 엔저 어디까지 · X<br>3. kookje.co.kr · AI발 칩플레이션 확산에…내구재 물가 17년 만에 최고 상승 · X | 1 | 1.000 | 1/3 |

## 기준선 오류 메모

- 은행주와 환율·물가 질문에는 검색어와 겹치는 대출금리·환율 기사도 올라왔지만, 질문에서 요구한 관계를 설명하는 기사가 상위 3개에 없었다.
- 외국인 순매도 질문에서 환율 하락 브리핑이 상위에 나왔다. 시장 지표가 비슷해도 기사에서 직접 설명하는 대상이 달랐다.
- 원·달러 질문의 일부 기사에는 환율 수치와 엔화 동향은 있었지만 원·달러 상승 배경이 없었다.

## 재현 명령

FinFlow 디렉터리에서 실행한다. 같은 `retrieve` 명령을 기준 커밋과 작업 브랜치에서 각각 실행하고 `score`로 비교한다.

```bash
prior=scripts/rag/evaluation_results/2026-12-07-market-cause-after-title-subject
report=scripts/rag/evaluation_results/2026-12-11-market-cause-source-tiers
results=$(mktemp -d)
python -m scripts.rag.cause_eval retrieve \
  --chroma data/eval-snapshots/1796612454094442/chroma/chroma \
  --queries "$prior/queries.json" > "$results/ranking.json"
jq -s '.[0] * .[1]' "$prior/labels.json" "$report/labels-added.json" > "$results/labels.json"
python -m scripts.rag.cause_eval score \
  --ranking "$results/ranking.json" --labels "$results/labels.json"
```

기준 커밋의 평가 코드에는 MRR@3 출력이 없으므로 기준선 순위 파일도 작업 브랜치의 평가 코드로 채점한다.
