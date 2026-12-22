#!/usr/bin/env python3
"""抓六市場日線資料產生 data.json（標準庫 only）。

來源：
- S&P 500 ^GSPC / Nasdaq ^IXIC / SOX ^SOX（量用 SOXX 代替）：Yahoo Finance chart API
- 台灣加權：證交所 FMTQIK 逐月（無開盤價）
- 櫃買：櫃買中心 st41 逐月，量為張數 x1000；連不上改 OpenAPI
  tpex_daily_trading_index（TradeVolume 已是股數，不可再乘；TradeAmount 是金額不可當量；無開盤價）
- BTC/USDT：data-api.binance.vision 日K limit=1000（UTC，進行中當日標明）
"""
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
TAIPEI = timezone(timedelta(hours=8))


def get_json(url, timeout=15, retries=2):
    last = None
    for _ in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last = e
            time.sleep(1)
    raise last


def parallel_months(months, fn):
    from concurrent.futures import ThreadPoolExecutor
    rows = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for part in ex.map(fn, months):
            rows.update(part)
    return rows


def yahoo(symbol, range_="5y"):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?range={range_}&interval=1d")
    d = get_json(url)
    res = d["chart"]["result"][0]
    ts = res["timestamp"]
    q = res["indicators"]["quote"][0]
    rows = {}
    for i, t in enumerate(ts):
        close = q["close"][i]
        if close is None:
            continue
        date = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
        rows[date] = [date, q["open"][i], close, q["volume"][i]]
    return rows


def roc_date(s):
    """115/12/18 -> 2026-12-18；也接受西元。"""
    parts = s.strip().split("/")
    y = int(parts[0])
    if y < 1911:
        y += 1911
    return f"{y:04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"


def num(s):
    if s is None:
        return None
    s = str(s).replace(",", "").strip()
    if s in ("", "--", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def months_back(n):
    now = datetime.now(TAIPEI)
    y, m = now.year, now.month
    out = []
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return list(reversed(out))


def twse_weighted(months=61):
    def one(ym):
        y, m = ym
        rows = {}
        url = (f"https://www.twse.com.tw/exchangeReport/FMTQIK?response=json"
               f"&date={y}{m:02d}01")
        try:
            d = get_json(url)
        except Exception as e:
            print(f"FMTQIK {y}-{m:02d} fail: {e}", file=sys.stderr)
            return rows
        for r in d.get("data", []):
            # 日期, 成交股數, 成交金額, 成交筆數, 發行量加權股價指數, 漲跌點數
            date = roc_date(r[0])
            close, vol = num(r[4]), num(r[1])
            if close is not None:
                rows[date] = [date, None, close, vol]
        return rows
    return parallel_months(months_back(months), one)


def tpex_st41(months=37):
    def one(ym):
        y, m = ym
        rows = {}
        url = (f"https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingIndex"
               f"?date={y}/{m:02d}/01&response=json")
        try:
            d = get_json(url)
        except Exception as e:
            print(f"st41 {y}-{m:02d} fail: {e}", file=sys.stderr)
            return rows
        tables = d.get("tables") or []
        data = tables[0].get("data", []) if tables else d.get("data", [])
        for r in data:
            # 日期, 成交張數, 成交金額(仟元), 成交筆數, 櫃買指數, 漲跌
            date = roc_date(r[0])
            close, lots = num(r[4]), num(r[1])
            if close is not None:
                rows[date] = [date, None, close, lots * 1000 if lots else None]
        return rows
    return parallel_months(months_back(months), one)


def tpex_openapi():
    url = "https://www.tpex.org.tw/openapi/v1/tpex_daily_trading_index"
    d = get_json(url)
    rows = {}
    for r in d:
        raw = str(r.get("Date", "")).strip()
        if len(raw) == 7 and raw.isdigit():  # 民國 YYYMMDD
            date = f"{int(raw[:3]) + 1911}-{raw[3:5]}-{raw[5:7]}"
        elif re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
            date = raw
        else:
            continue
        close = num(r.get("Close"))
        vol = num(r.get("TradeVolume"))  # 已是股數，不可再乘 1000
        if close is not None:
            rows[date] = [date, None, close, vol]
    return rows


def btc():
    url = ("https://data-api.binance.vision/api/v3/klines"
           "?symbol=BTCUSDT&interval=1d&limit=1000")
    d = get_json(url)
    rows = {}
    for k in d:
        date = datetime.fromtimestamp(k[0] / 1000, timezone.utc).strftime("%Y-%m-%d")
        rows[date] = [date, float(k[1]), float(k[4]), float(k[5])]
    return rows


def sorted_rows(rows):
    return [rows[d] for d in sorted(rows)]


def main():
    markets = {}
    errors = {}

    def add(key, name, note, fn):
        try:
            rows = sorted_rows(fn())
            if not rows:
                raise ValueError("empty")
            markets[key] = {"name": name, "note": note, "rows": rows}
            print(f"{key}: {len(rows)} rows, {rows[0][0]}..{rows[-1][0]}")
        except Exception as e:
            errors[key] = str(e)
            print(f"{key} FAIL: {e}", file=sys.stderr)

    add("spx", "S&P 500", "", lambda: yahoo("%5EGSPC"))
    add("nasdaq", "Nasdaq 綜合", "", lambda: yahoo("%5EIXIC"))

    def sox():
        idx = yahoo("%5ESOX")
        etf = yahoo("SOXX")
        for date, row in idx.items():
            row[3] = etf.get(date, [None] * 4)[3]
        return idx
    add("sox", "費城半導體 SOX", "SOX 無成交量，量以 SOXX 代替", sox)

    add("twse", "台灣加權指數", "來源無開盤價，不判出貨／開低走高", twse_weighted)

    def tpex():
        rows = tpex_st41()
        if len(rows) < 100:
            print("st41 too few, fallback OpenAPI", file=sys.stderr)
            rows.update(tpex_openapi())
        return rows
    add("tpex", "櫃買指數", "來源無開盤價，不判出貨／開低走高；量為成交股數", tpex)

    add("btc", "BTC/USDT", "Binance 日K（UTC）", btc)

    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    btc_in_progress = bool(
        markets.get("btc") and markets["btc"]["rows"][-1][0] == today_utc)

    out = {
        "generated_at": datetime.now(TAIPEI).strftime("%Y-%m-%d %H:%M"),
        "generated_at_tz": "Asia/Taipei",
        "btc_in_progress": btc_in_progress,
        "markets": markets,
        "errors": errors,
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("data.json written, errors:", errors or "none")
    if len(markets) < 4:
        sys.exit(1)


if __name__ == "__main__":
    main()
