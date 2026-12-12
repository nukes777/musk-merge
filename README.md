# 테슬라·스페이스X 교환비율 계산기

테슬라(TSLA)와 스페이스X(SPCX)가 주식 교환으로 합병한다고 가정하고, 교환비율이 몇 대 몇일 때 어느 주식을 사는 쪽이 유리한지 계산하는 페이지입니다. 수익률, 합병 후 지분, 무산 위험을 넣은 기대수익률, 투자금 배분, 양도세 추정, 시세비율 추이와 관련 뉴스를 한 화면에서 봅니다.

- 페이지: https://nukes777.github.io/musk-merge/ (아래 "처음 한 번 설정"을 마친 뒤 열립니다)

## 자동 갱신 (Claude 사용량 없음)

`.github/workflows/update-data.yml`이 `scripts/update_data.py`를 일정에 따라 실행해 `data/` 폴더의 시세와 뉴스를 바꿉니다.

| 언제 | 얼마나 자주 |
|---|---|
| 미국 장 시간, 월~금 (프리마켓·애프터마켓 포함, 뉴욕 04:00~20:00) | 30분마다 |
| 그 밖의 시간과 주말 | 3시간마다 (주로 뉴스) |

- 공개 저장소라 GitHub Actions 비용이 들지 않고, API 키도 필요 없습니다.
- 바뀐 값이 있을 때만 `data/`에 커밋합니다. 장이 쉬는 동안에는 커밋이 거의 생기지 않습니다.
- 페이지는 열 때, 그리고 열어 둔 동안 10분마다 최신 데이터 파일을 다시 읽습니다. 화면의 '다시 불러오기' 버튼으로도 읽을 수 있습니다.
- GitHub는 바쁜 시간에 예약 실행을 몇 분에서 수십 분 늦추기도 합니다.

## 처음 한 번 설정

1. 저장소의 **Settings → Pages**에서 Build and deployment의 Source를 **GitHub Actions**로 고릅니다. 고르는 즉시 적용되고 저장 버튼은 없습니다. 그다음 **Actions** 탭 → **페이지 배포** → **Run workflow**를 누르면 1~2분 뒤 위 주소에서 페이지가 열립니다. 이후에는 저장소에 무엇을 올릴 때마다 자동으로 다시 배포합니다.
   - Source를 **Deploy from a branch**로 쓰려면 Branch를 **main**, 폴더를 **/ (root)**로 두고 **Save**를 꼭 눌러야 합니다.
   - **페이지 배포** 실행 기록의 단계 이름에 지금 어떤 설정인지 나옵니다(꺼져 있음 / GitHub Actions / 브랜치 배포).
2. (선택) **Actions** 탭 → **시세·뉴스 갱신** → **Run workflow**를 누르면 일정을 기다리지 않고 시세와 뉴스를 바로 한 번 받아 옵니다.

## 데이터 출처

| 항목 | 출처 | 참고 |
|---|---|---|
| 가격, 정규장 종가 | Yahoo Finance 차트 API, 안 되면 CNBC 시세 | 공식 API가 아니라 가끔 막힐 수 있습니다. 막히면 마지막 값이 그대로 보이고 화면에 실패가 표시됩니다. |
| 발행주식수 | SEC EDGAR 회사 공시 수치 (하루 한 번) | 새 분기 보고서가 나오면 바뀝니다. 주식 종류가 여럿인 스페이스X는 자동으로 못 받을 수 있습니다. |
| 관련 뉴스 | Google 뉴스 검색 RSS (한국어·영어) | 최근 14일, 최대 6건. 제목과 매체만 있고 요약은 없습니다. |

정규장 중에는 장중가, 프리마켓·애프터마켓에는 시간외 가격, 그 밖에는 마지막 정규장 종가를 씁니다. 두 종목은 같은 종류, 비슷한 시각의 가격일 때만 함께 바꿉니다.

## 직접 고치는 값

**합병 상황**은 자동으로 판단하지 않습니다. 상황이 바뀌면 `data/deal.json`을 GitHub에서 바로 고치세요(파일 열기 → 연필 아이콘 → Commit changes).

```json
{
  "status": "announced",
  "ratio": 3.05,
  "date": "2027-01-15",
  "note": "1/15 양사 합병 계약 발표: TSLA 1주당 SPCX 3.05주"
}
```

| status | 뜻 |
|---|---|
| `talks` | 협상 중 (ratio는 `null`) |
| `announced` | 합병 계약 발표. ratio에 TSLA 1주당 SPCX 주식 수를 적으면 계산기 기본값이 그 비율이 됩니다 |
| `terminated` | 협상 종료. 페이지 위에 안내가 뜹니다 |

**발행주식수**를 직접 맞추려면 `data/market.json`의 `nT`, `nS`(주식 수), `sharesAsOf`(기준일), `sharesNote`(설명)를 고치세요. 자동 갱신은 이 값을 그대로 두고, SEC에 더 새로운 보고서가 나왔을 때만 바꿉니다.

## 파일

| 파일 | 내용 |
|---|---|
| `index.html` | 계산기 페이지 (라이브러리 없이 한 파일) |
| `data/market.json` | 최신 가격, 가격 종류와 시각, 발행주식수, 마지막 실행 결과 |
| `data/history.json` | 정규장 종가 `[날짜, TSLA, SPCX]` |
| `data/news.json` | 관련 뉴스 |
| `data/deal.json` | 합병 상황 (직접 고침) |
| `scripts/update_data.py` | 데이터 갱신 스크립트 (파이썬 표준 라이브러리만 사용) |
| `.github/workflows/update-data.yml` | 시세·뉴스 갱신 일정 |
| `.github/workflows/pages.yml` | 페이지 배포 (Source가 GitHub Actions일 때) |
| `tests/test_update_data.py` | 네트워크 없이 가짜 응답으로 돌리는 테스트: `python3 -m unittest tests/test_update_data.py` |

발표 전의 교환비율과 성사 여부는 모두 가정입니다. 숫자로 바꿔 보는 도구이며 투자 권유가 아닙니다.
