import ccxt
import pandas as pd

SYMBOL = "ETH/USDT:USDT"
TIMEFRAME = "4h"
LIMIT = 1000

ATR_LEN = 14
SL_MULT = 1.8
MAX_MULT = 3.0
LB_LEN = 20
FEE_BUF = 0.0015
EMA200_LEN = 200
EMA_BUF_PCT = 0.005
FEE_RATE = 0.0005  # 單邊手續費估算 0.05%，可依實際調整


def run_backtest():
    exchange = ccxt.bingx({"enableRateLimit": True, "options": {"defaultType": "swap"}})
    ohlcv = exchange.fetch_ohlcv(SYMBOL, timeframe=TIMEFRAME, limit=LIMIT)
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

    pos = 0
    entry_p = 0.0
    sl = 0.0
    r_dist = 0.0
    stage = 0
    trades = []

    for i in range(max(EMA200_LEN, LB_LEN) + 2, len(df)):
        prev = df.iloc[i - 1]
        row = df.iloc[i]
        h, l, c, o = float(row["high"]), float(row["low"]), float(row["close"]), float(row["open"])
        atr_v = float(row["atr"])
        box_top, box_bot = float(row["box_top"]), float(row["box_bot"])
        ema200 = float(row["ema200"])

        if pos == 1:
            tp1 = entry_p + r_dist * 1.2
            tp2 = entry_p + r_dist * 2.0
            tp3 = entry_p + r_dist * 3.0
            tp4 = entry_p + r_dist * 4.5
            be_p = entry_p * (1.0 + FEE_BUF)

            if l <= sl:
                pnl_pct = (sl - entry_p) / entry_p - FEE_RATE * 2
                trades.append({"dir": "LONG", "reason": "BE/TRAIL" if stage >= 1 else "SL", "pnl": pnl_pct, "tp1": stage >= 1})
                pos, stage = 0, 0
            elif h >= tp4 and stage < 4:
                pnl_pct = (tp4 - entry_p) / entry_p - FEE_RATE * 2
                trades.append({"dir": "LONG", "reason": "TP4", "pnl": pnl_pct, "tp1": True})
                pos, stage = 0, 0
            else:
                if h >= tp3 and stage < 3:
                    sl = max(sl, entry_p + r_dist * 2.0)
                    stage = 3
                if h >= tp2 and stage < 2:
                    sl = max(sl, entry_p + r_dist * 1.2)
                    stage = 2
                if h >= tp1 and stage < 1:
                    sl = max(sl, be_p)
                    stage = 1

        elif pos == -1:
            tp1 = entry_p - r_dist * 1.2
            tp2 = entry_p - r_dist * 2.0
            tp3 = entry_p - r_dist * 3.0
            tp4 = entry_p - r_dist * 4.5
            be_p = entry_p * (1.0 - FEE_BUF)

            if h >= sl:
                pnl_pct = (entry_p - sl) / entry_p - FEE_RATE * 2
                trades.append({"dir": "SHORT", "reason": "BE/TRAIL" if stage >= 1 else "SL", "pnl": pnl_pct, "tp1": stage >= 1})
                pos, stage = 0, 0
            elif l <= tp4 and stage < 4:
                pnl_pct = (entry_p - tp4) / entry_p - FEE_RATE * 2
                trades.append({"dir": "SHORT", "reason": "TP4", "pnl": pnl_pct, "tp1": True})
                pos, stage = 0, 0
            else:
                if l <= tp3 and stage < 3:
                    sl = min(sl, entry_p - r_dist * 2.0)
                    stage = 3
                if l <= tp2 and stage < 2:
                    sl = min(sl, entry_p - r_dist * 1.2)
                    stage = 2
                if l <= tp1 and stage < 1:
                    sl = min(sl, be_p)
                    stage = 1

        if pos == 0:
            long_ok = c > ema200 * (1.0 + EMA_BUF_PCT)
            short_ok = c < ema200 * (1.0 - EMA_BUF_PCT)
            sos = (float(prev["close"]) <= float(prev["box_top"])) and (c > box_top) and (c > o) and long_ok
            sow = (float(prev["close"]) >= float(prev["box_bot"])) and (c < box_bot) and (c < o) and short_ok

            if sos:
                entry_p = c
                sl = max(min(box_bot, entry_p - atr_v * SL_MULT), entry_p - atr_v * MAX_MULT)
                r_dist = max(entry_p - sl, atr_v * 0.5)
                pos, stage = 1, 0
            elif sow:
                entry_p = c
                sl = min(max(box_top, entry_p + atr_v * SL_MULT), entry_p + atr_v * MAX_MULT)
                r_dist = max(sl - entry_p, atr_v * 0.5)
                pos, stage = -1, 0

    if not trades:
        print("這段區間沒有觸發交易")
        return

    res = pd.DataFrame(trades)
    win_rate = (res["pnl"] > 0).mean() * 100
    tp1_rate = res["tp1"].mean() * 100
    cum_pnl = (1 + res["pnl"]).cumprod()
    total_ret = (cum_pnl.iloc[-1] - 1) * 100
    mdd = ((cum_pnl / cum_pnl.cummax()) - 1).min() * 100

    print(f"標的: {SYMBOL} ({TIMEFRAME}) | 交易筆數: {len(res)}")
    print(f"淨勝率: {win_rate:.1f}% | TP1 達成率: {tp1_rate:.1f}%")
    print(f"累計報酬率: {total_ret:.1f}% | 最大回撤: {mdd:.1f}%")
    print("出場原因分布:\n", res["reason"].value_counts())


if __name__ == "__main__":
    run_backtest()
