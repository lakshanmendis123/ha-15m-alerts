from datetime import datetime, timezone
import os
import numpy as np
import pandas as pd
import requests

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

SYMBOLS = [
    {"tv": "XAUUSD",    "binance": None,      "yahoo": "GC=F"},
    {"tv": "USDJPY",    "binance": None,      "yahoo": "USDJPY=X"},
    {"tv": "BTCUSDT",   "binance": "BTCUSDT", "yahoo": None},
    {"tv": "GBPUSD",    "binance": None,      "yahoo": "GBPUSD=X"},
    {"tv": "EURUSD",    "binance": None,      "yahoo": "EURUSD=X"},
    {"tv": "GBPJPY",    "binance": None,      "yahoo": "GBPJPY=X"},
    {"tv": "AUDUSD",    "binance": None,      "yahoo": "AUDUSD=X"},
    {"tv": "USDCAD",    "binance": None,      "yahoo": "USDCAD=X"},
    {"tv": "ETHUSDT.P", "binance": "ETHUSDT", "yahoo": None},
]


def send_telegram(message: str):
    if not BOT_TOKEN or not CHAT_ID:
        print("Missing Telegram token or chat ID")
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
    }
    r = requests.post(url, json=payload, timeout=15)
    r.raise_for_status()


def fetch_binance_15m(symbol: str, limit: int = 80) -> pd.DataFrame:
    url = "https://api.binance.com/api/v3/klines"
    params = {"symbol": symbol, "interval": "15m", "limit": limit}
    r = requests.get(url, params=params, timeout=20)
    r.raise_for_status()
    raw = r.json()

    rows = []
    for k in raw[:-1]:
        rows.append({
            "time": datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
        })
    return pd.DataFrame(rows)


def fetch_yahoo_15m(ticker: str) -> pd.DataFrame:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
    params = {"interval": "15m", "range": "5d"}
    headers = {"User-Agent": "Mozilla/5.0"}
    r = requests.get(url, params=params, headers=headers, timeout=20)
    r.raise_for_status()
    data = r.json()

    result = data.get("chart", {}).get("result", [])
    if not result:
        return pd.DataFrame()

    res = result[0]
    timestamps = res.get("timestamp", [])
    quote = res.get("indicators", {}).get("quote", [{}])[0]

    opens = quote.get("open", [])
    highs = quote.get("high", [])
    lows = quote.get("low", [])
    closes = quote.get("close", [])

    rows = []
    for i in range(len(timestamps) - 1):
        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        if None in (o, h, l, c):
            continue
        rows.append({
            "time": datetime.fromtimestamp(timestamps[i], tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
        })
    return pd.DataFrame(rows)


def to_heikin_ashi(df: pd.DataFrame) -> pd.DataFrame:
    ha = pd.DataFrame(index=df.index)
    ha_close = (df["open"] + df["high"] + df["low"] + df["close"]) / 4.0

    ha_open = np.zeros(len(df), dtype=float)
    ha_open[0] = (df["open"].iloc[0] + df["close"].iloc[0]) / 2.0
    for i in range(1, len(df)):
        ha_open[i] = (ha_open[i - 1] + ha_close.iloc[i - 1]) / 2.0

    ha["time"] = df["time"]
    ha["ha_open"] = ha_open
    ha["ha_close"] = ha_close.values
    ha["ha_high"] = np.maximum.reduce([df["high"].values, ha_open, ha_close.values])
    ha["ha_low"] = np.minimum.reduce([df["low"].values, ha_open, ha_close.values])
    return ha


def check_setups(ha: pd.DataFrame):
    if len(ha) < 2:
        return None

    is_doji = ha["ha_close"] == ha["ha_open"]
    is_buy_mom = (
        (~is_doji)
        & (ha["ha_close"] > ha["ha_open"])
        & (ha["ha_low"] == ha["ha_open"])
        & (ha["ha_high"] > ha["ha_close"])
    )
    is_sell_mom = (
        (~is_doji)
        & (ha["ha_close"] < ha["ha_open"])
        & (ha["ha_high"] == ha["ha_open"])
        & (ha["ha_low"] < ha["ha_close"])
    )

    idx = len(ha) - 1
    bar_time = ha["time"].iloc[idx]
    bar_low = ha["ha_low"].iloc[idx]

    if bool(is_buy_mom.iloc[idx - 1]) and bool(is_sell_mom.iloc[idx]):
        return ("Buy → Sell Momentum", bar_time, bar_low)

    if bool(is_sell_mom.iloc[idx - 1]) and bool(is_buy_mom.iloc[idx]):
        return ("Sell → Buy Momentum", bar_time, bar_low)

    return None


def main():
    for item in SYMBOLS:
        tv_name = item["tv"]
        try:
            if item["binance"]:
                df = fetch_binance_15m(item["binance"])
            elif item["yahoo"]:
                df = fetch_yahoo_15m(item["yahoo"])
            else:
                continue

            if df.empty or len(df) < 3:
                continue

            ha = to_heikin_ashi(df)
            res = check_setups(ha)
            if res:
                setup_label, bar_time, bar_low = res
                msg = (
                    f"🚨 <b>15m HA Momentum Alert</b>\n"
                    f"<b>Pair:</b> {tv_name}\n"
                    f"<b>Setup:</b> {setup_label}\n"
                    f"<b>Signal Low:</b> {bar_low}\n"
                    f"<b>Time (UTC):</b> {bar_time}"
                )
                send_telegram(msg)
                print(f"Alert sent for {tv_name}: {setup_label}")
        except Exception as e:
            print(f"Error on {tv_name}: {e}")


if __name__ == "__main__":
    main()
