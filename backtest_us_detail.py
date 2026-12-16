import pandas as pd
import yfinance as yf

# 想測的美股個股清單（可自行增減代號）
US_SYMBOLS = [
    {"ticker": "QQQ", "name": "QQQ"},
    {"ticker": "NVDA", "name": "NVDA"},
    {"ticker": "MU", "name": "MU"},
    {"ticker": "MSTR", "name": "MSTR"},
    {"ticker": "TSLA", "name": "TSLA"},
]

PERIOD = "6y"
ATR_LEN = 14
SL_MULT = 2.2
MAX_MULT = 3.5
CH_BUF = 0.005       # 新增：突破/跌破通道需超出 0.5% 緩衝帶
BODY_RATIO = 0.45    # 新增：K 棒實體需佔總振幅 45% 以上
FEE_RATE = 0.0005    # 單邊手續費估算 0.05%


def fetch_yf_daily(ticker, period="6y"):
    df = yf.download(ticker, period=period, interval="1d", progress=False, auto_adjust=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna(subset=["Open", "High", "Low", "Close"]).rename(
        columns={"Open": "open", "High": "high", "Low": "low", "Close": "close"}
    )
    return df


def classify_sl_exit(stage):
    if stage == 1:
        return "TRAIL_0.5R"  # 過 TP1 鎖 0.5R 後出場
    if stage == 2:
        return "TRAIL_1.2R"  # 過 TP2 鎖 1.2R 後出場
    if stage == 3:
        return "TRAIL_2.0R"  # 過 TP3 鎖 2.0R 後出場
    return "SL"              # 未過 TP1 直接打硬止損


def sim_detailed_trade(direction, entry_p, sl, r_dist, future_df, start_idx):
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

        if pos == 1:
            if l <= sl:
                reason = classify_sl_exit(stage)
                pnl_pct = (sl - entry_p) / entry_p - FEE_RATE * 2
                return {"reason": reason, "pnl": pnl_pct, "tp1": stage >= 1}, j
            if h >= tp4 and stage < 4:
                pnl_pct = (tp4 - entry_p) / entry_p - FEE_RATE * 2
                return {"reason": "TP4", "pnl": pnl_pct, "tp1": True}, j
            if h >= tp3 and stage < 3:
                sl = max(sl, entry_p + r_dist * 2.0)
                stage = 3
            if h >= tp2 and stage < 2:
                sl = max(sl, entry_p + r_dist * 1.2)
                stage = 2
            if h >= tp1 and stage < 1:
                sl = max(sl, entry_p + r_dist * 0.5)
                stage = 1
        else:
            if h >= sl:
                reason = classify_sl_exit(stage)
                pnl_pct = (entry_p - sl) / entry_p - FEE_RATE * 2
                return {"reason": reason, "pnl": pnl_pct, "tp1": stage >= 1}, j
            if l <= tp4 and stage < 4:
                pnl_pct = (entry_p - tp4) / entry_p - FEE_RATE * 2
                return {"reason": "TP4", "pnl": pnl_pct, "tp1": True}, j
            if l <= tp3 and stage < 3:
                sl = min(sl, entry_p - r_dist * 2.0)
                stage = 3
            if l <= tp2 and stage < 2:
                sl = min(sl, entry_p - r_dist * 1.2)
                stage = 2
            if l <= tp1 and stage < 1:
                sl = min(sl, entry_p - r_dist * 0.5)
                stage = 1

    last_c = float(future_df.iloc[-1]["close"])
    sign = 1.0 if pos == 1 else -1.0
    return {"reason": "OPEN_END", "pnl": sign * (last_c - entry_p) / entry_p - FEE_RATE * 2, "tp1": stage >= 1}, len(future_df) - 1


def summarize_us(name, trades):
    if not trades:
        print(f"【{name} 1D】區間內無觸發交易")
        print("-" * 55)
        return
    res = pd.DataFrame(trades)
    win_rate = (res["pnl"] > 0).mean() * 100
    tp1_rate = res["tp1"].mean() * 100
    cum_pnl = (1 + res["pnl"]).cumprod()
    total_ret = (cum_pnl.iloc[-1] - 1) * 100
    mdd = ((cum_pnl / cum_pnl.cummax()) - 1).min() * 100

    print(f"【{name} 1D】交易筆數: {len(res)}")
    print(f"  淨勝率: {win_rate:.1f}% | TP1 達成率: {tp1_rate:.1f}%")
    print(f"  累計報酬率: {total_ret:.1f}% | 最大回撤: {mdd:.1f}%")
    print(f"  精準出場分布: {res['reason'].value_counts().to_dict()}")
    print("-" * 55)


def run_us_detail():
    print("\n================ 美股 1D 維加斯通道（A+B 優化版） ================")
    for item in US_SYMBOLS:
        ticker, name = item["ticker"], item["name"]
        try:
            df = fetch_yf_daily(ticker, period=PERIOD)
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
                o, c, h, l = float(row["open"]), float(row["close"]), float(row["high"]), float(row["low"])
                atr_v = float(row["atr"])
                candle_range = max(h - l, 1e-9)
                strong_body = abs(c - o) / candle_range >= BODY_RATIO

                v_top = max(float(row["ema144"]), float(row["ema169"]))
                v_bot = min(float(row["ema144"]), float(row["ema169"]))
                f_top = max(float(row["ema576"]), float(row["ema676"]))
                f_bot = min(float(row["ema576"]), float(row["ema676"]))
                prev_v_top = max(float(prev["ema144"]), float(prev["ema169"]))
                prev_v_bot = min(float(prev["ema144"]), float(prev["ema169"]))

                v_long = (
                    (float(prev["close"]) <= prev_v_top * (1.0 + CH_BUF))
                    and (c > v_top * (1.0 + CH_BUF))
                    and (c > o)
                    and strong_body
                    and (v_bot > f_top)
                )
                v_short = (
                    (float(prev["close"]) >= prev_v_bot * (1.0 - CH_BUF))
                    and (c < v_bot * (1.0 - CH_BUF))
                    and (c < o)
                    and strong_body
                    and (v_top < f_bot)
                )

                if v_long:
                    sl = max(min(v_bot, c - atr_v * SL_MULT), c - atr_v * MAX_MULT)
                    r_dist = max(c - sl, atr_v * 0.5)
                    trade, end_idx = sim_detailed_trade(1, c, sl, r_dist, df, i)
                    trades.append(trade)
                    i = end_idx
                elif v_short:
                    sl = min(max(v_top, c + atr_v * SL_MULT), c + atr_v * MAX_MULT)
                    r_dist = max(sl - c, atr_v * 0.5)
                    trade, end_idx = sim_detailed_trade(-1, c, sl, r_dist, df, i)
                    trades.append(trade)
                    i = end_idx
                i += 1
            summarize_us(name, trades)
        except Exception as e:
            print(f"【{name}】回測錯誤: {e}")


if __name__ == "__main__":
    run_us_detail()
