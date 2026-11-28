# 리뷰 수집·분석 스크립트

분야별 Play 스토어 앱의 1~2점 리뷰를 모으고, Claude로 불만 유형을 분류·집계해 리포트를 만든다.
분야 목록은 [`fields.py`](fields.py) (RESEARCH.md의 12개 분야와 같음).

## 준비

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r review_research/requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...  # Windows PowerShell: $env:ANTHROPIC_API_KEY="sk-ant-..."
```

## 실행 (분야 1: 생활 관리)

```bash
# 1) 수집: 키워드 검색 → 앱 목록 → 앱별 1점/2점 최신 리뷰 (API 키 불필요)
python review_research/collect.py --field 1

# 2) 분석: 먼저 소량으로 확인한 뒤 전체 실행
python review_research/analyze.py --field 1 --limit 200 --no-insight
python review_research/analyze.py --field 1
```

결과는 `data/01_life/`에 생긴다.

| 파일 | 내용 | 커밋 |
|---|---|:-:|
| `apps.csv` | 대상 앱 (설치 수, 평점, 개발사, 광고·인앱결제 여부) | O |
| `reviews.csv` | 1~2점 리뷰 원본 (작성자 이름 제외) | X |
| `taxonomy.json` | Claude가 만든 불만 유형 목록 — 직접 고쳐도 됨 | O |
| `classified.jsonl` | 리뷰별 분류 결과 (중단 시 이어하기용) | X |
| `summary.csv` | 유형별 리뷰 수·비율·앱 수·예시 (엑셀용) | O |
| `report.md` | 반복 불만 Top N + 예시 리뷰 + 1인 개발 관점 해석 + 앱 목록 | O |

## 옵션

- `collect.py`: `--apps-per-keyword 8` `--reviews-per-score 200` `--since 2024-01-01` `--min-installs 1000`
- `analyze.py`: `--top 10` `--workers 4` `--limit N` `--retaxonomy` (유형 목록 새로 만들기, 기존 분류 초기화) `--no-insight`

## 메모

- 키워드는 `fields.py`에서 직접 다듬는다. 엉뚱한 앱이 섞이면 키워드를 빼거나 `apps.csv`를 보고 판단.
- `taxonomy.json`을 손으로 고친 뒤에는 `classified.jsonl`을 지우고 다시 `analyze.py`를 돌린다.
- 모델은 `claude-opus-5-5` (analyze.py 상단 `MODEL`). 분류는 effort `low`, 유형 생성·해석은 `high`.
  리뷰 2,000개 기준 분류 호출 약 50회.
- 거절(refusal) 응답 시 서버 측 기본 대체 모델로 자동 재시도하도록 `fallbacks="default"`를 켜 두었다.
