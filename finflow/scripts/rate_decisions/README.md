# 기준금리 결정 카드 데이터 (#55)

2004년 이후 한국은행이 기준금리를 바꾼 결정 52건마다 아래 항목을 모읍니다.
- 결정 이유: 한국은행 결정문에서 뽑은 문단과 AI 요약
- 시장 변화: 코스피·원/달러 환율의 발표일 기준 1일·1주·1달 변화율

결과는 BigQuery 테이블 `finflow.rate_decisions`와 앱이 읽는 `data/rate_decisions/cards.json`입니다.

## 실행

`finflow/`에서 실행합니다. `.env`에 `ECOS_API_KEY`(수집)와 `GEMINI_API_KEY`(요약)가 필요합니다.

```bash
pip install -r requirements-rate-decisions.txt                      # requirements.txt + olefile
python -m scripts.rate_decisions.build collect                      # 한국은행·ECOS 수집 → data/rate_decisions/work/decisions.json
python -m scripts.rate_decisions.build summarize                    # 요약이 없거나 지침이 바뀐 결정만 요약 → data/rate_decisions/summaries.json
python -m scripts.rate_decisions.build export                       # 합치고 검증 → cards.json, work/rows.jsonl
python -m scripts.rate_decisions.build load                         # BigQuery dry-run
python -m scripts.rate_decisions.build load --execute --confirm-table melodic-furnace-501500-g4.finflow.rate_decisions
```

- `data/rate_decisions/work/`에는 원본 HTML·HWP·ECOS 응답과 중간 파일이 쌓입니다. 저장소에는 넣지 않습니다.
  - 받은 파일은 이 폴더에 보관했다가 다시 씁니다. 처음부터 다시 받으려면 이 폴더를 지웁니다.
- BigQuery 적재는 `WRITE_TRUNCATE`입니다. 테이블 전체를 새로 씁니다.

## 사건 날짜: 금통위 결정·발표일
- ECOS 기준금리(`722Y001`/`0101000`) 일별 값과 한국은행 '기준금리 추이'의 변경일자는 **적용일**입니다.
- 발표일은 한국은행 [통화정책방향 결정회의 일정 및 자료](https://www.bok.or.kr/portal/singl/crncyPolicyDrcMtg/listYear.do?mtgSe=A&menuNo=200755)에서 가져옵니다.
  - 적용일과 같거나 그보다 앞선 가장 가까운 결정회의 날짜를 씁니다.
  - 차이가 3일을 넘으면 실패로 처리합니다.
- 2004년 이후 52건 가운데 두 날짜가 다른 결정은 한 건입니다. 2020-03-16에 임시회의에서 발표했고, 3월 17일부터 적용했습니다.

## 결정문 본문과 결정 이유
- 결정회의 일정 페이지 '결정문' 칸의 국문보도자료 HWP를 씁니다.
  - 내려받으려면 같은 연도 페이지의 쿠키와 Referer가 필요합니다.
  - PDF는 줄바꿈 자리에서 단어가 끊겨 쓰지 않습니다(예: "가 계부채").
  - HWP 5.x 본문 문단은 `hwp.py`가 읽습니다.
- `raw_text`: 보도자료 본문 전체입니다(문단마다 줄바꿈).
- `statement_text`: 붙임 '통화정책방향'(의결문)의 문단들입니다.
- `reason_text`: 결정 이유 문단입니다. 형식에 따라 고르는 방법이 다르고, 어느 쪽인지는 `reason_format`에 남깁니다.

| reason_format | 건수 | 시기 | reason_text | 요약을 만든 글 |
| --- | ---: | --- | --- | --- |
| `reason_paragraph` | 13 | 2020-03-16, 2022-07 이후 | "판단하였다"가 든 첫 '□' 문단(결정 + 이유) | `reason_text` |
| `first_paragraph` | 39 | 2004~2022-05 | 의결문의 '□' 첫 문단. 2007년부터는 결정 문장뿐이고, 2004~2006년은 경기 평가로 시작한다 | `statement_text`(이유가 여러 문단에 나뉨) |

- 2000~2003년 9건은 결정문이 HWP 3.0이라 아직 넣지 않았습니다(#109).

## 결정 이유 요약: 결정마다 한 번
- `summarize`는 `summaries.json`에 요약이 없는 결정만 Gemini로 만듭니다. 이미 있는 요약은 다시 만들지 않습니다.
  - 다시 만들려면 `--redo <결정일>`로 직접 지정합니다.
- 요약 지침(`build.py`의 `SUMMARY_INSTRUCTIONS`)
  - 결정 이유만 한두 문장, **150자 이내**로 씁니다. 넘으면 한 번 더 요청하고, 그래도 넘으면 실패합니다.
  - 원문의 정도 표현(둔화 흐름·다소·점진적 등)을 더 센 말로 바꾸지 않습니다.
  - 결정문이 '…하지만'으로 함께 경계한 위험이 있으면 짧게 덧붙입니다.
  - 글에 없는 내용(시장 반응·전망·평가)과 금리 수치는 넣지 않습니다.
- 요약마다 두 해시를 저장합니다.
  - `source_digest`(요약한 원문): 원문이 바뀌었는데 요약이 그대로면 `export`가 실패합니다. `--redo`로 직접 다시 만듭니다.
  - `prompt_digest`(요약 지침): 지침이 바뀌면 `summarize`가 그 지침으로 만들지 않은 요약을 모두 다시 만듭니다. 다시 만들기 전에는 `export`가 실패합니다.
- 앱은 저장된 요약을 읽기만 하고 Gemini를 부르지 않습니다.

## 시장 변화율
- 코스피: ECOS `802Y001`/`0001000` 종가
- 원/달러: ECOS `731Y003`/`0000003` 종가(15:30)
  - 매매기준율(`731Y001`)은 쓰지 않습니다. 아침에 전날 시세로 정해져서 발표일의 움직임이 들어가지 않습니다.
- 기준값은 발표 직전 종가입니다. 장중 발표면 전 영업일 종가, 장 마감 뒤 발표면 발표일 종가를 씁니다.
- 1일은 발표 뒤 첫 종가입니다. 1주·1달은 발표일로부터 7일·1개월이 되는 날의 종가이고, 그날이 휴장이면 직전 영업일 종가를 씁니다.
- 기간이 아직 끝나지 않았으면 값을 비웁니다. 화면에는 '기간 진행 중'으로 나옵니다.

### 장 마감 뒤 발표(예외 목록)
`build.py`의 `AFTER_CLOSE_ANNOUNCEMENTS`에 출처와 함께 둡니다. 여기에 없는 결정은 장중 발표로 봅니다.

| 결정일 | 발표 | 출처 |
| --- | --- | --- |
| 2020-03-16 | 16:30 임시회의(장 마감 15:30 뒤) | [뉴시스](https://www.newsis.com/view/NISX20200316_0000957725) |

장중 발표인지 따로 확인한 임시회의는 `CHECKED_INTRADAY_ANNOUNCEMENTS`에 근거만 남깁니다.

| 결정일 | 확인 결과 | 출처 |
| --- | --- | --- |
| 2008-10-27 | 오전 발표(10:02 기사). 당시 장은 09:00~15:00 | [이투데이](https://www.etoday.co.kr/news/view/191133) |

## 화면
- 메뉴 '기준금리 결정 카드'에서 인상·인하 중 한 방향을 고르면, 그 방향의 가장 최근 결정 3건만 보여줍니다.
- 처음에는 가장 최근 결정과 같은 방향을 보여줍니다.
- 화면에는 "변화율은 금리 결정 때문이라고 단정할 수 없다"는 안내를 항상 띄웁니다.
