import json
import os
from datetime import datetime
import ccxt
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="跨市場即時交易與實戰紀錄儀表板", layout="wide")

LOG_FILE = "trades_log.json"

# === 標的清單（可自由增減） ===
SYMBOLS_DB = {
    "加密貨幣 (4H 威科夫)": {
        "BTC/USDT": {"yf": None, "ccxt": "BTC/USDT:USDT", "strategy": "威科夫原版 4H"},
        "ETH/USDT": {"yf": None, "ccxt": "ETH/USDT:USDT", "strategy": "威科夫原版 4H"},
        "SOL/USDT": {"yf": None, "ccxt": "SOL/USDT:USDT", "strategy": "威科夫原版 4H"},
        "XAUT/USDT": {"yf": None, "ccxt": "XAUT/USDT:USDT", "strategy": "威科夫原版 4H"},
    },
    "美股 (1D 維加斯 A+B)": {
        "QQQ": {"yf": "QQQ", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "NVDA": {"yf": "NVDA", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "MU": {"yf": "MU", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "MSTR": {"yf": "MSTR", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "TSLA": {"yf": "TSLA", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
    },
    "台股 (1D 60/200MA)": {
        "2330.TW (台積電)": {"yf": "2330.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "0050.TW (元大台灣50)": {"yf": "0050.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "^TWII (加權指數)": {"yf": "^TWII", "ccxt": None, "strategy": "台股 60/200MA"},
        "3481.TW (群創)": {"yf": "3481.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "8069.TW (元太)": {"yf": "8069.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "2367.TW (燿華)": {"yf": "2367.TW", "ccxt": None, "strategy": "台股 60/200MA"},
    },
}


# === 實戰紀錄讀寫 ===
def load_logs():
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"open": [], "closed": []}


def save_logs(data):
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


if "logs" not in st.session_state:
    st.session_state.logs = load_logs()


# === 即時行情與指標抓取 ===
@st.cache_data(ttl=60)
def fetch_live_analysis(market, label):
    info = SYMBOLS_DB[market][label]
    try:
        if info["ccxt"]:
            ex = ccxt.bingx({"enableRateLimit": True, "options": {"defaultType": "swap"}})
            ohlcv = ex.fetch_ohlcv(info["ccxt"], timeframe="4h", limit=260)
            df = pd.DataFrame(ohlcv, columns=["ts", "open", "high", "low", "close", "volume"])
        else:
            df = yf.download(info["yf"], period="4y", interval="1d", progress=False, auto_adjust=False)
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            df = df.dropna(subset=["Open", "High", "Low", "Close"]).rename(
                columns={"Open": "open", "High": "high", "Low": "low", "Close": "close"}
            )

        tr = pd.concat([
            df["high"] - df["low"],
            (df["high"] - df["close"].shift(1)).abs(),
            (df["low"] - df["close"].shift(1)).abs()
        ], axis=1).max(axis=1)
        df["atr"] = tr.rolling(14).mean()

        last = df.iloc[-1]
        prev = df.iloc[-2]
        price = float(last["close"])
        atr_v = float(last["atr"])
        signal = "觀望（無新突破訊號）"
        suggested_sl = round(price - atr_v * 1.8, 4)
        direction = "多"

        if "加密貨幣" in market:
            box_top = float(df["high"].shift(1).rolling(20).max().iloc[-1])
            box_bot = float(df["low"].shift(1).rolling(20).min().iloc[-1])
            ema200 = float(df["close"].ewm(span=200, adjust=False).mean().iloc[-1])
            if price > box_top and price > float(last["open"]) and price > ema200 * 1.005:
                signal = "SOS 突破做多訊號"
                direction = "多"
                suggested_sl = max(min(box_bot, price - atr_v * 1.8), price - atr_v * 3.0)
            elif price < box_bot and price < float(last["open"]) and price < ema200 * 0.995:
                signal = "SOW 跌破做空訊號"
                direction = "空"
                suggested_sl = min(max(box_top, price + atr_v * 1.8), price + atr_v * 3.0)
            else:
                suggested_sl = max(min(box_bot, price - atr_v * 1.8), price - atr_v * 3.0)

        elif "美股" in market:
            ema144 = df["close"].ewm(span=144, adjust=False).mean()
            ema169 = df["close"].ewm(span=169, adjust=False).mean()
            ema576 = df["close"].ewm(span=576, adjust=False).mean()
            ema676 = df["close"].ewm(span=676, adjust=False).mean()
            v_top = max(float(ema144.iloc[-1]), float(ema169.iloc[-1]))
            v_bot = min(float(ema144.iloc[-1]), float(ema169.iloc[-1]))
            f_top = max(float(ema576.iloc[-1]), float(ema676.iloc[-1]))
            f_bot = min(float(ema576.iloc[-1]), float(ema676.iloc[-1]))
            body_ratio = abs(price - float(last["open"])) / max(float(last["high"]) - float(last["low"]), 1e-9)

            if price > v_top * 1.005 and price > float(last["open"]) and body_ratio >= 0.45 and v_bot > f_top:
                signal = "維加斯 A+B 做多訊號"
                direction = "多"
            elif price < v_bot * 0.995 and price < float(last["open"]) and body_ratio >= 0.45 and v_top < f_bot:
                signal = "維加斯 A+B 做空訊號"
                direction = "空"
            suggested_sl = max(min(v_bot, price - atr_v * 2.2), price - atr_v * 3.5) if direction == "多" else min(max(v_top, price + atr_v * 2.2), price + atr_v * 3.5)

        else:  # 台股 60/200MA
            ma60 = float(df["close"].rolling(60).mean().iloc[-1])
            ma200 = float(df["close"].rolling(200).mean().iloc[-1])
            prev_ma60 = float(df["close"].rolling(60).mean().iloc[-2])
            if float(prev["close"]) <= prev_ma60 and price > ma60 and price > float(last["open"]) and ma60 > ma200:
                signal = "站上 60MA 多頭順勢訊號"
            suggested_sl = max(min(ma60, price - atr_v * 2.2), price - atr_v * 3.5)

        return {
            "ok": True,
            "price": round(price, 4),
            "atr": round(atr_v, 4),
            "signal": signal,
            "direction": direction,
            "suggested_sl": round(suggested_sl, 4),
            "time": datetime.now().strftime("%H:%M:%S"),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# === 側邊欄：總資金與風控參數設定 ===
st.sidebar.header("① 總資金與風控設定")
total_capital_u = st.sidebar.number_input("總資金（USDT / U）", min_value=100.0, value=10000.0, step=500.0)
usd_twd = st.sidebar.number_input("美金兌台幣匯率（USD/TWD）", min_value=20.0, max_value=45.0, value=32.5, step=0.1)
st.sidebar.caption(f"總資金折合台幣：約 **{total_capital_u * usd_twd:,.0f} 元**")

risk_pct = st.sidebar.slider("單筆最大虧損（總資金 %）", min_value=0.2, max_value=10.0, value=1.5, step=0.1)
max_pos_pct = st.sidebar.slider("單筆倉位上限（總資金 %）", min_value=5.0, max_value=100.0, value=35.0, step=5.0)
tp1_mode = st.sidebar.radio("過 TP1 (1.2R) 防守移動方式", ["鎖 0.5R 利潤", "真保本 (±0.15%)"])

if st.sidebar.button("🔄 重新抓取最新即時行情"):
    st.cache_data.clear()
    st.rerun()

# === 主畫面 ===
st.title("📊 跨市場即時交易計算與實戰紀錄儀表板")

# 區塊 ②：即時報價與動態倉位計算機
st.subheader("② 即時行情掃描與下單金額試算（直接顯示 U 與台幣）")

col_m, col_s, col_d = st.columns([1.2, 1.3, 0.8])
with col_m:
    market = st.selectbox("選擇市場與策略", list(SYMBOLS_DB.keys()))
with col_s:
    symbol_label = st.selectbox("選擇標的代號", list(SYMBOLS_DB[market].keys()))

live = fetch_live_analysis(market, symbol_label)

if live["ok"]:
    st.info(f"📡 **{symbol_label}** 最新報價：**{live['price']}** ｜ 14ATR：**{live['atr']}** ｜ 策略狀態：**{live['signal']}**（更新時間 {live['time']}）")
    default_entry = live["price"]
    default_sl = live["suggested_sl"]
    default_dir = 0 if live["direction"] == "多" else 1
else:
    st.warning(f"即時行情暫時無法連線（{live.get('error')}），可先手動輸入價格試算。")
    default_entry = 100.0
    default_sl = 95.0
    default_dir = 0

with col_d:
    direction = st.selectbox("交易方向", ["多", "空"], index=default_dir)

c1, c2, c3 = st.columns(3)
with c1:
    entry_price = st.number_input("進場價格（預設帶入即時現價）", min_value=0.0001, value=float(default_entry), format="%.4f")
with c2:
    sl_price = st.number_input("初始止損價格（SL）", min_value=0.0001, value=float(default_sl), format="%.4f")
with c3:
    leverage = st.number_input("合約槓桿倍數（現貨填 1）", min_value=1, max_value=125, value=1 if "加密" not in market else 5)

# 動態倉位與金額計算
r_dist = abs(entry_price - sl_price)
sl_pct = (r_dist / entry_price * 100) if entry_price > 0 else 0.0
max_loss_u = total_capital_u * (risk_pct / 100.0)
max_loss_twd = max_loss_u * usd_twd

if r_dist > 0 and entry_price > 0:
    raw_notional_u = max_loss_u / (r_dist / entry_price)
    cap_limit_u = total_capital_u * (max_pos_pct / 100.0)
    capped = raw_notional_u > cap_limit_u
    order_u = min(raw_notional_u, cap_limit_u)
    order_twd = order_u * usd_twd
    margin_u = order_u / leverage
    actual_loss_u = order_u * (r_dist / entry_price)
    actual_loss_pct = (actual_loss_u / total_capital_u) * 100

    sign = 1.0 if direction == "多" else -1.0
    tp1 = entry_price + sign * r_dist * 1.2
    tp2 = entry_price + sign * r_dist * 2.0
    tp3 = entry_price + sign * r_dist * 3.0
    tp4 = entry_price + sign * r_dist * 4.5
    tp1_def = (entry_price + sign * r_dist * 0.5) if "0.5R" in tp1_mode else (entry_price * (1 + sign * 0.0015))

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("建議下單總金額（U）", f"{order_u:,.1f} U", f"需保證金 {margin_u:,.1f} U ({leverage}x)")
    m2.metric("建議下單總金額（台幣）", f"NT$ {order_twd:,.0f}", "受倉位上限保護" if capped else "依虧損比例計算")
    m3.metric("打止損實際虧損", f"-{actual_loss_u:,.1f} U / -NT${actual_loss_u*usd_twd:,.0f}", f"佔總資金 -{actual_loss_pct:.2f}% (止損幅 {sl_pct:.2f}%)")
    m4.metric("4 層階梯止盈（1.2R / 2R / 3R / 4.5R）", f"{tp1:.2f} / {tp2:.2f}", f"TP3: {tp3:.2f} ｜ TP4: {tp4:.2f}")

    if st.button("➕ 建立這筆「進行中的持倉」開始追蹤"):
        new_pos = {
            "id": datetime.now().strftime("%Y%m%d%H%M%S"),
            "symbol": symbol_label,
            "strategy": SYMBOLS_DB[market][symbol_label]["strategy"],
            "direction": direction,
            "leverage": leverage,
            "entry": entry_price,
            "sl": sl_price,
            "current_def": sl_price,
            "def_stage": "初始止損",
            "order_u": round(order_u, 2),
            "order_twd": round(order_twd, 0),
            "tp1": round(tp1, 4),
            "tp2": round(tp2, 4),
            "tp3": round(tp3, 4),
            "tp4": round(tp4, 4),
            "tp1_def": round(tp1_def, 4),
            "open_time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        st.session_state.logs["open"].append(new_pos)
        save_logs(st.session_state.logs)
        st.success(f"已加入進行中的持倉：{symbol_label}（{direction}）")
        st.rerun()

st.divider()

# 區塊 ③：進行中的持倉（對照你的截圖介面）
st.subheader("③ 進行中的持倉（實戰追蹤與一鍵平倉）")

if not st.session_state.logs["open"]:
    st.caption("目前尚無進行中的持倉，上方計算完按「建立這筆進行中的持倉」即可開始追蹤。")
else:
    for idx, pos in enumerate(st.session_state.logs["open"]):
        with st.container(border=True):
            top_c1, top_c2 = st.columns([3, 1])
            dir_badge = "🟢 多" if pos["direction"] == "多" else "🔴 空"
            top_c1.markdown(f"### {pos['symbol']}  {dir_badge} `{pos['strategy']}` `{pos['leverage']}x`")
            top_c2.caption(f"開倉時間：{pos['open_time']}")

            r1, r2, r3, r4 = st.columns(4)
            r1.metric("進場價", f"{pos['entry']}")
            r2.metric("下單金額", f"{pos['order_u']:,.1f} U", f"NT$ {pos['order_twd']:,.0f}")
            r3.metric("初始止損 / 目前防守線", f"{pos['sl']} / {pos['current_def']}", pos["def_stage"])
            r4.metric("階梯止盈 (TP1~TP4)", f"{pos['tp1']} / {pos['tp2']}", f"{pos['tp3']} / {pos['tp4']}")

            act1, act2, act3, act4 = st.columns([1.4, 1.2, 0.8, 0.8])
            with act1:
                stage_choice = st.selectbox(
                    "更新防守階段",
                    ["初始止損", f"過TP1防守 ({pos['tp1_def']})", f"過TP2鎖1.2R ({pos['tp1']})", f"過TP3鎖2.0R ({pos['tp2']})"],
                    key=f"stage_{pos['id']}"
                )
            with act2:
                exit_price = st.number_input("輸入實際平倉/現價", min_value=0.0001, value=float(pos["entry"]), format="%.4f", key=f"exit_{pos['id']}")
            with act3:
                st.write("")
                st.write("")
                if st.button("平倉結算", key=f"close_{pos['id']}", type="primary"):
                    s = 1.0 if pos["direction"] == "多" else -1.0
                    pnl_pct = s * (exit_price - pos["entry"]) / pos["entry"]
                    pnl_u = pos["order_u"] * pnl_pct
                    pnl_twd = pnl_u * usd_twd
                    closed_record = {
                        "symbol": pos["symbol"],
                        "strategy": pos["strategy"],
                        "direction": pos["direction"],
                        "entry": pos["entry"],
                        "exit": exit_price,
                        "order_u": pos["order_u"],
                        "pnl_u": round(pnl_u, 2),
                        "pnl_twd": round(pnl_twd, 0),
                        "pnl_pct": round(pnl_pct * 100, 2),
                        "open_time": pos["open_time"],
                        "close_time": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    }
                    st.session_state.logs["closed"].append(closed_record)
                    st.session_state.logs["open"].pop(idx)
                    save_logs(st.session_state.logs)
                    st.rerun()
            with act4:
                st.write("")
                st.write("")
                if st.button("刪除", key=f"del_{pos['id']}"):
                    st.session_state.logs["open"].pop(idx)
                    save_logs(st.session_state.logs)
                    st.rerun()

st.divider()

# 區塊 ④：實戰績效與損益（含手動補登歷史實戰紀錄）
st.subheader("④ 實戰績效與損益紀錄")

with st.expander("✍️ 手動補登一筆已完成的實戰交易（直接填入標的、進場價、出場價）"):
    mc1, mc2, mc3, mc4, mc5 = st.columns(5)
    m_sym = mc1.text_input("標的代號", value="BTC/USDT")
    m_dir = mc2.selectbox("方向", ["多", "空"], key="manual_dir")
    m_ent = mc3.number_input("實際進場價", min_value=0.0001, value=65000.0, format="%.4f")
    m_ext = mc4.number_input("實際出場價", min_value=0.0001, value=67500.0, format="%.4f")
    m_ord = mc5.number_input("下單金額 (U)", min_value=1.0, value=1000.0)
    if st.button("加入已平倉紀錄"):
        s = 1.0 if m_dir == "多" else -1.0
        p_pct = s * (m_ext - m_ent) / m_ent
        p_u = m_ord * p_pct
        st.session_state.logs["closed"].append({
            "symbol": m_sym,
            "strategy": "手動補登",
            "direction": m_dir,
            "entry": m_ent,
            "exit": m_ext,
            "order_u": m_ord,
            "pnl_u": round(p_u, 2),
            "pnl_twd": round(p_u * usd_twd, 0),
            "pnl_pct": round(p_pct * 100, 2),
            "open_time": "-",
            "close_time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        })
        save_logs(st.session_state.logs)
        st.rerun()

closed_list = st.session_state.logs["closed"]
if not closed_list:
    st.caption("平倉後，這裡會顯示實戰勝率、總損益（U 與台幣）、權益曲線與最大回撤。")
else:
    cdf = pd.DataFrame(closed_list)
    win_rate = (cdf["pnl_u"] > 0).mean() * 100
    total_pnl_u = cdf["pnl_u"].sum()
    total_pnl_twd = total_pnl_u * usd_twd
    cdf["equity"] = total_capital_u + cdf["pnl_u"].cumsum()
    mdd_pct = ((cdf["equity"] / cdf["equity"].cummax()) - 1).min() * 100

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("實戰總交易筆數", f"{len(cdf)} 筆")
    k2.metric("實戰淨勝率", f"{win_rate:.1f}%")
    k3.metric("實戰累計損益", f"{total_pnl_u:+,.1f} U", f"NT$ {total_pnl_twd:+,.0f}")
    k4.metric("實戰最大回撤", f"{mdd_pct:.2f}%")

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=list(range(1, len(cdf) + 1)),
        y=cdf["equity"],
        mode="lines+markers",
        name="帳戶總資金曲線 (U)",
        line=dict(color="#38bdf8", width=3)
    ))
    fig.update_layout(height=280, margin=dict(l=10, r=10, t=20, b=10), template="plotly_dark", xaxis_title="交易筆數", yaxis_title="帳戶資金 (U)")
    st.plotly_chart(fig, use_container_width=True)

    st.dataframe(cdf[["symbol", "direction", "entry", "exit", "order_u", "pnl_u", "pnl_twd", "pnl_pct", "close_time"]], use_container_width=True)
    csv_data = cdf.to_csv(index=False).encode("utf-8-sig")
    st.download_button("⬇️ 下載實戰紀錄 CSV 備份", data=csv_data, file_name="my_real_trades.csv", mime="text/csv")
