# 나만의 S&P 500 일일 통계

매일 미국장 마감 후(한국 시간 화~토 오전 7시 17분) GitHub Actions가 자동으로 실행돼요. 컴퓨터가 꺼져 있어도 돌아가요.

- **보고서:** [`reports/latest.md`](reports/latest.md) (날짜별 기록은 `reports/daily/`)
- **내 보유 종목·대기 종목:** `config.json` (3개월마다 교체할 때 여기 종목만 바꾸면 돼요)
- **쌓이는 데이터:** `data/snapshots/`(매일 전 종목 상태), `data/events_live.csv`(사건 기록과 그 뒤 수익률), `data/news/`(뉴스 원문 제목)
- **통계:** `data/stats_seed.csv`(2016~2026 10년 기록), `data/stats_live.csv`(이 시스템이 쌓는 실시간 기록)

수동 실행: Actions 탭 → daily-stats → Run workflow.
Alpaca 키는 Settings → Secrets and variables → Actions 의 `ALPACA_KEY_ID`, `ALPACA_SECRET_KEY` 에만 있어요.

과거 통계일 뿐이며 투자 권유가 아니에요.
