import ccxt
import pandas as pd
import yfinance as yf

# === 1. 加密貨幣設定（BingX 4H 威科夫｜區間拉長至 2500 根 4H） ===
CRYPTO_SYMBOLS = [
    "BTC/USDT:USDT",
    "ETH/USDT:USDT",
    "SOL/USDT:USDT",
    "XAUT/USDT:USDT",
]
CRYPTO_TIMEFRAME = "4h"
CRYPTO_LIMIT = 2500
EMA200_LEN = 200
EMA_BUF_PCT = 0.01       # 微調：200EMA 緩衝提高至 1.0%
LB_LEN = 20

# === 2. 美股設定（1D 維加斯通道｜區間拉長至 6y） ===
US_SYMBOLS = [
    {"ticker": "QQQ", "name": "QQQ"},
    {"ticker": "NVDA", "name": "NVDA"},
    {"ticker": "MU", "name": "MU"},
    {"ticker": "MSTR", "name": "MSTR"},
]
US_PERIOD = "6y"

# === 3. 台股設定（1D 60/200MA｜區間拉長至 5y） ===
TW_SYMBOLS = [
    {"ticker": "^TWII", "name": "^TWII (加權)"},
    {"ticker": "2330.TW", "name": "2330.TW (台積電)"},
    {"ticker": "0050.TW", "name": "0050.TW (0050)"},
]
TW_PERIOD = "5y"

# === 微調後的共用風險與 4 層止盈參數 ===
ATR_LEN = 14
SL_MULT = 2.2            # 微調：由 1.8 放寬至 2.2
MAX_MULT = 3.5           # 微調：由 3.0 放寬至 3.5
FEE_BUF = 0.0015
FEE_RATE = 0.0005


def summarize_trades(label, trades):
    if not trades:
        print(f"[{label}] 區間內無觸發交易")
        print("-" * 50)
        return
    res = pd.DataFrame(trades)
    win_rate = (res["pnl"] > 0).mean() * 100
    tp1_rate = res["tp1"].mean() * 100
    cum_pnl = (1 + res["pnl"]).cumprod()
    total_ret = (cum_pnl.iloc[-1] - 1) * 100
    mdd = ((cum_pnl / cum_pnl.cummax()) - 1).min() * 100

    print(f"【{label}】交易筆數: {len(res)}")
    print(f"  淨勝率: {win_rate:.1f}% | TP1 達成率: {tp1_rate:.1f}%")
    print(f"  累計報酬率: {total_ret:.1f}% | 最大回撤: {mdd:.1f}%")
    print(f"  出場分布: {res['reason'].value_counts().to_dict()}")
    print("-" * 50)


def sim_four_tp_trade(direction, entry_p, sl, r_dist, future_df, start_idx):
    pos = direction
    stage = 0
    for j in range(start_idx + 1, len(future_df)):
        row = future_df.iloc[j]
        h, l = float(row["high"]), float(row["low"])
        sign = 1.0 if pos == 1 else -1.0
        tp1 = entry_p + sign * r_dist * 1.2
        tp2 = entry_p + sign * r_dist * 2.0
        tp3 = entry_p + sign * r_dist * 3.0
        tp4 = entry_p + sign * r_dist * 4.5
        be_p = entry_p * (1.0 + sign * FEE_BUF)

        if pos == 1:
            if l <= sl:
                return {"reason": "BE/TRAIL" if stage >= 1 else "SL", "pnl": (sl - entry_p) / entry_p - FEE_RATE * 2, "tp1": stage >= 1}, j
            if h >= tp4 and stage < 4:
                return {"reason": "TP4", "pnl": (tp4 - entry_p) / entry_p - FEE_RATE * 2, "tp1": True}, j
            if h >= tp3 and stage < 3:
                sl = max(sl, entry_p + r_dist * 2.0)
                stage = 3
            if h >= tp2 and stage < 2:
                sl = max(sl, entry_p + r_dist * 1.2)
                stage = 2
            if h >= tp1 and stage < 1:
                sl = max(sl, be_p)
                stage = 1
        else:
            if h >= sl:
                return {"reason": "BE/TRAIL" if stage >= 1 else "SL", "pnl": (entry_p - sl) / entry_p - FEE_RATE * 2, "tp1": stage >= 1}, j
            if l <= tp4 and stage < 4:
                return {"reason": "TP4", "pnl": (entry_p - tp4) / entry_p - FEE_RATE * 2, "tp1": True}, j
            if l <= tp3 and stage < 3:
                sl = min(sl, entry_p - r_dist * 2.0)
                stage = 3
            if l <= tp2 and stage < 2:
                sl = min(sl, entry_p - r_dist * 1.2)
                stage = 2
            if l <= tp1 and stage < 1:
                sl = min(sl, be_p)
                stage = 1

    last_c = float(future_df.iloc[-1]["close"])
    sign = 1.0 if pos == 1 else -1.0
    return {"reason": "OPEN_END", "pnl": sign * (last_c - entry_p) / entry_p - FEE_RATE * 2, "tp1": stage >= 1}, len(future_df) - 1


def backtest_crypto():
    print("\n================ 加密貨幣（BingX 4H 威科夫） ================")
    exchange = ccxt.bingx({"enableRateLimit": True, "options": {"defaultType": "swap"}})
    for sym in CRYPTO_SYMBOLS:
        try:
            ohlcv = exchange.fetch_ohlcv(sym, timeframe=CRYPTO_TIMEFRAME, limit=CRYPTO_LIMIT)
            df = pd.DataFrame(ohlcv, columns=["ts", "open", "high", "low", "close", "volume"])
            df["box_top"] = df["high"].shift(1).rolling(LB_LEN).max()
            df["box_bot"] = df["low"].shift(1).rolling(LB_LEN).min()
            df["ema200"] = df["close"].ewm(span=EMA200_LEN, adjust=False).mean()
            tr = pd.concat([
                df["high"] - df["low"],
                (df["high"] - df["close"].shift(1)).abs(),
                (df["low"] - df["close"].shift(1)).abs()
            ], axis=1).max(axis=1)
            df["atr"] = tr.rolling(ATR_LEN).mean()

            trades = []
            i = max(EMA200_LEN, LB_LEN) + 2
            while i < len(df) - 1:
                prev, row = df.iloc[i - 1], df.iloc[i]
                o, c = float(row["open"]), float(row["close"])
                atr_v, box_top, box_bot, ema200 = float(row["atr"]), float(row["box_top"]), float(row["box_bot"]), float(row["ema200"])

                sos = (float(prev["close"]) <= float(prev["box_top"])) and (c > box_top) and (c > o) and (c > ema200 * (1 + EMA_BUF_PCT))
                sow = (float(prev["close"]) >= float(prev["box_bot"])) and (c < box_bot) and (c < o) and (c < ema200 * (1 - EMA_BUF_PCT))

                if sos:
                    sl = max(min(box_bot, c - atr_v * SL_MULT), c - atr_v * MAX_MULT)
                    r_dist = max(c - sl, atr_v * 0.5)
                    trade, end_idx = sim_four_tp_trade(1, c, sl, r_dist, df, i)
                    trades.append(trade)
                    i = end_idx
                elif sow:
                    sl = min(max(box_top, c + atr_v * SL_MULT), c + atr_v * MAX_MULT)
                    r_dist = max(sl - c, atr_v * 0.5)
                    trade, end_idx = sim_four_tp_trade(-1, c, sl, r_dist, df, i)
                    trades.append(trade)
                    i = end_idx
                i += 1
            summarize_trades(f"{sym} 4H", trades)
        except Exception as e:
            print(f"【{sym}】回測錯誤: {e}")


def fetch_yf_daily(ticker, period="5y"):
    df = yf.download(ticker, period=period, interval="1d", progress=False, auto_adjust=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna(subset=["Open", "High", "Low", "Close"]).rename(
        columns={"Open": "open", "High": "high", "Low": "low", "Close": "close"}
    )
    return df


def backtest_us():
    print("\n================ 美股（1D 維加斯通道） ================")
    for item in US_SYMBOLS:
        ticker, name = item["ticker"], item["name"]
        try:
            df = fetch_yf_daily(ticker, period=US_PERIOD)
            df["ema144"] = df["close"].ewm(span=144, adjust=False).mean()
            df["ema169"] = df["close"].ewm(span=169, adjust=False).mean()
            df["ema576"] = df["close"].ewm(span=576, adjust=False).mean()
            df["ema676"] = df["close"].ewm(span=676, adjust=False).mean()
            tr = pd.concat([
                df["high"] - df["low"],
                (df["high"] - df["close"].shift(1)).abs(),
                (df["low"] - df["close"].shift(1)).abs()
            ], axis=1).max(axis=1)
            df["atr"] = tr.rolling(ATR_LEN).mean()

            trades = []
            i = 680
            while i < len(df) - 1:
                prev, row = df.iloc[i - 1], df.iloc[i]
                o, c, atr_v = float(row["open"]), float(row["close"]), float(row["atr"])
                v_top = max(float(row["ema144"]), float(row["ema169"]))
                v_bot = min(float(row["ema144"]), float(row["ema169"]))
                f_top = max(float(row["ema576"]), float(row["ema676"]))
                f_bot = min(float(row["ema576"]), float(row["ema676"]))
                prev_v_top = max(float(prev["ema144"]), float(prev["ema169"]))
                prev_v_bot = min(float(prev["ema144"]), float(prev["ema169"]))

                v_long = (float(prev["close"]) <= prev_v_top) and (c > v_top) and (c > o) and (c > f_top)
                v_short = (float(prev["close"]) >= prev_v_bot) and (c < v_bot) and (c < o) and (c < f_bot)

                if v_long:
                    sl = max(min(v_bot, c - atr_v * SL_MULT), c - atr_v * MAX_MULT)
                    r_dist = max(c - sl, atr_v * 0.5)
                    trade, end_idx = sim_four_tp_trade(1, c, sl, r_dist, df, i)
                    trades.append(trade)
                    i = end_idx
                elif v_short:
                    sl = min(max(v_top, c + atr_v * SL_MULT), c + atr_v * MAX_MULT)
                    r_dist = max(sl - c, atr_v * 0.5)
                    trade, end_idx = sim_four_tp_trade(-1, c, sl, r_dist, df, i)
                    trades.append(trade)
                    i = end_idx
                i += 1
            summarize_trades(f"{name} 1D", trades)
        except Exception as e:
            print(f"【{name}】回測錯誤: {e}")


def backtest_tw():
    print("\n================ 台股（1D 60/200MA） ================")
    for item in TW_SYMBOLS:
        ticker, name = item["ticker"], item["name"]
        try:
            df = fetch_yf_daily(ticker, period=TW_PERIOD)
            df["ma60"] = df["close"].rolling(60).mean()
            df["ma200"] = df["close"].rolling(200).mean()
            tr = pd.concat([
                df["high"] - df["low"],
                (df["high"] - df["close"].shift(1)).abs(),
                (df["low"] - df["close"].shift(1)).abs()
            ], axis=1).max(axis=1)
            df["atr"] = tr.rolling(ATR_LEN).mean()

            trades = []
            i = 205
            while i < len(df) - 1:
                prev, row = df.iloc[i - 1], df.iloc[i]
                o, c, atr_v = float(row["open"]), float(row["close"]), float(row["atr"])
                ma60, ma200 = float(row["ma60"]), float(row["ma200"])
                prev_ma60 = float(prev["ma60"])

                tw_long = (float(prev["close"]) <= prev_ma60) and (c > ma60) and (c > o) and (ma60 > ma200)
                if tw_long:
                    sl = max(min(ma60, c - atr_v * SL_MULT), c - atr_v * MAX_MULT)
                    r_dist = max(c - sl, atr_v * 0.5)
                    trade, end_idx = sim_four_tp_trade(1, c, sl, r_dist, df, i)
                    trades.append(trade)
                    i = end_idx
                i += 1
            summarize_trades(f"{name} 1D", trades)
        except Exception as e:
            print(f"【{name}】回測錯誤: {e}")


if __name__ == "__main__":
    backtest_crypto()
    backtest_us()
    backtest_tw()
