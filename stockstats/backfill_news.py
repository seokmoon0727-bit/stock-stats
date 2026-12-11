"""One-time: fetch all news since a date (default 2026-04-29, the start of Alpaca's archive) into the encrypted vault.
Run by the 'backfill-news' workflow. python -m stockstats.backfill_news 2026-04-29"""
import sys
from stockstats import daily

if __name__ == "__main__":
    since = (sys.argv[1] if len(sys.argv) > 1 else "2026-04-29") + "T00:00:00Z"
    U = daily.sp500_list(); tickers = sorted(set(U.ticker))
    items = daily.load_news(tickers, since)
    daily.store_news(items)
