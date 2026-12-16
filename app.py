import json
import os
from datetime import datetime
import ccxt
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="跨市場即時交易與實戰紀錄儀表板", layout="wide")

st.markdown(
    """
    <style>
    .stApp {
        background-color: #0b0f17;
        color: #e6edf3;
    }
    [data-testid="stSidebar"] {
        background-color: #111827;
    }
    div[data-testid="metric-container"] {
        background-color: #131c2e;
        border: 1px solid #24324d;
        padding: 12px 14px;
        border-radius: 10px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

LOG_FILE = "trades_log.json"

SYMBOLS_DB = {
    "加密貨幣 (4H 威科夫)": {
        "SOL/USDT (勝率 69.2%)": {"yf": None, "ccxt": "SOL/USDT:USDT", "strategy": "威科夫原版 4H"},
        "BTC/USDT (勝率 66.7%)": {"yf": None, "ccxt": "BTC/USDT:USDT", "strategy": "威科夫原版 4H"},
        "ETH/USDT (勝率 66.7%)": {"yf": None, "ccxt": "ETH/USDT:USDT", "strategy": "威科夫原版 4H"},
        "XAUT/USDT (勝率 50.0%)": {"yf": None, "ccxt": "XAUT/USDT:USDT", "strategy": "威科夫原版 4H"},
    },
    "美股 (1D 維加斯 A+B)": {
        "QQQ (勝率 62.5%)": {"yf": "QQQ", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "MSTR (勝率 40.0%)": {"yf": "MSTR", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "NVDA (勝率 50.0%)": {"yf": "NVDA", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "MU (勝率 14.3%・觀察)": {"yf": "MU", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
        "TSLA": {"yf": "TSLA", "ccxt": None, "strategy": "維加斯 A+B 優化版"},
    },
    "台股 (1D 60/200MA)": {
        "0050.TW 元大台灣50 (勝率 75.0%)": {"yf": "0050.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "^TWII 加權指數 (勝率 58.3%)": {"yf": "^TWII", "ccxt": None, "strategy": "台股 60/200MA"},
        "2330.TW 台積電 (勝率 50.0%)": {"yf": "2330.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "3481.TW 群創": {"yf": "3481.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "8069.TW 元太": {"yf": "8069.TW", "ccxt": None, "strategy": "台股 60/200MA"},
        "2367.TW 燿華": {"yf": "2367.TW", "ccxt": None, "strategy": "台股 60/200MA"},
    },
}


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


def fetch_read_only_positions(ex_name: str, api_key: str, api_secret: str):
    if not api_key or not api_secret:
        return [], "尚未填入唯讀 API Key／Secret（僅顯示本地紀錄與行情）"
    ex_map = {
        "bingx": ccxt.bingx,
        "bybit": ccxt.bybit,
        "binance": ccxt.binance,
    }
    cls = ex_map.get(ex_name.lower(), ccxt.bingx)
    try:
        ex = cls({
            "apiKey": api_key.strip(),
            "secret": api_secret.strip(),
            "enableRateLimit": True,
            "timeout": 12000,
            "options": {"defaultType": "swap"},
        })
        raw_pos = ex.fetch_positions()
        active = []
        for p in raw_pos:
            contracts = float(p.get("contracts") or p.get("positionAmt") or 0)
            if abs(contracts) > 0:
                side = p.get("side") or ("long" if contracts > 0 else "short")
                entry_p = float(p.get("entryPrice") or 0)
                mark_p = float(p.get("markPrice") or p.get("lastPrice") or entry_p)
                upnl = float(p.get("unrealizedPnl") or 0)
                liq_p = p.get("liquidationPrice")
                lev = p.get("leverage") or "-"
                active.append({
                    "標的": p.get("symbol"),
                    "方向": "多" if str(side).lower() in ("long", "buy") else "空",
                    "數量/張數": abs(contracts),
                    "槓桿": lev,
                    "進場價": round(entry_p, 4),
                    "標記價": round(mark_p, 4),
                    "未實現損益(U)": round(upnl, 2),
                    "強平價": round(float(liq_p), 4) if liq_p else "-",
                })
        return active, f"已連線 {ex.id.upper()} 唯讀帳戶（目前持倉 {len(active)} 筆）"
    except Exception as e:
        return [], f"唯讀 API 查詢失敗：{e}"


def fetch_crypto_4h_with_fallback(symbol):
    exchanges = [
        ccxt.bingx({"enableRateLimit": True, "timeout": 12000, "options": {"defaultType": "swap"}}),
        ccxt.bybit({"enableRateLimit": True, "timeout": 12000, "options": {"defaultType": "swap"}}),
        ccxt.binance({"enableRateLimit": True, "timeout": 12000, "options": {"defaultType": "swap"}}),
    ]
    last_err = None
    for ex in exchanges:
        try:
            ohlcv = ex.fetch_ohlcv(symbol, timeframe="4h", limit=260)
            if ohlcv and len(ohlcv) > 30:
                df = pd.DataFrame(ohlcv, columns=["ts", "open", "high", "low", "close", "volume"])
                return df, ex.id
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"加密行情暫時受限：{last_err}")


@st.cache_data(ttl=300)
def fetch_live_analysis(market, label):
    info = SYMBOLS_DB[market][label]
    try:
        source_name = "Yahoo Finance"
        if info["ccxt"]:
            df, ex_id = fetch_crypto_4h_with_fallback(info["ccxt"])
            source_name = ex_id.upper()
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
        else:
            ma60 = float(df["close"].rolling(60).mean().iloc[-1])
            ma200 = float(df["close"].rolling(200).mean().iloc[-1])
            prev_ma60 = float(df["close"].rolling(60).mean().iloc[-2])
            if float(prev["close"]) <= prev_ma60 and price > ma60 and price > float(last["open"]) and ma60 > ma200:
                signal = "站上 60MA 多頭順勢訊號"
            suggested_sl = max(min(ma60, price - atr_v * 2.2), price - atr_v * 3.5)

        return {
            "ok": True,
            "source": source_name,
            "price": round(price, 4),
            "atr": round(atr_v, 4),
            "signal": signal,
            "direction": direction,
            "suggested_sl": round(suggested_sl, 4),
            "time": datetime.now().strftime("%H:%M:%S"),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


# === ① 側邊欄：資金設定、半倉減碼與唯讀 API ===
st.sidebar.header("① 總資金與止損虧損設定")
total_capital_u = st.sidebar.number_input("總資金（USDT / U）", min_value=10.0, value=300.0, step=50.0)
max_loss_u = st.sidebar.number_input("單筆最多止損虧損（U）", min_value=0.5, max_value=total_capital_u, value=10.0, step=1.0)
usd_twd = st.sidebar.number_input("美金兌台幣匯率（USD/TWD）", min_value=20.0, max_value=45.0, value=32.5, step=0.1)

st.sidebar.caption(
    f"總資金折合台幣：約 **NT$ {total_capital_u * usd_twd:,.0f}**\n"
    f"單筆最多虧損：約 **NT$ {max_loss_u * usd_twd:,.0f}**（佔總資金 **{(max_loss_u / total_capital_u * 100):.2f}%**）"
)

tp1_mode = st.sidebar.radio("過 TP1 (1.2R) 防守移動方式", ["鎖 0.5R 利潤", "真保本 (±0.15%)"])
half_close_tp1 = st.sidebar.checkbox("TP1 半倉減碼（平 50%，剩 50% 走 TP2~TP5）", value=True)

st.sidebar.divider()
st.sidebar.header("🔐 交易所唯讀 API（僅查詢持倉）")
EXCHANGE_ID = st.sidebar.selectbox("EXCHANGE_ID", ["bingx", "bybit", "binance"])
ro_api_key = st.sidebar.text_input("Read-Only API Key", value=os.environ.get("API_KEY", ""), type="password")
ro_api_secret = st.sidebar.text_input("Read-Only API Secret", value=os.environ.get("API_SECRET", ""), type="password")

if st.sidebar.button("🔄 重新抓取最新即時行情"):
    st.cache_data.clear()
    st.rerun()

# === 主畫面 ===
st.title("📊 跨市場即時交易計算與實戰紀錄儀表板")

st.subheader("📡 交易所即時持倉（唯讀 API 自動同步）")
api_positions, api_status = fetch_read_only_positions(EXCHANGE_ID, ro_api_key, ro_api_secret)
st.caption(api_status)
if api_positions:
    st.dataframe(pd.DataFrame(api_positions), use_container_width=True, hide_index=True)

st.divider()
st.subheader("② 即時行情掃描、止損/強平試算與 5 層階梯止盈")

col_m, col_s, col_d = st.columns([1.2, 1.4, 0.7])
with col_m:
    market = st.selectbox("選擇市場與策略", list(SYMBOLS_DB.keys()))
with col_s:
    symbol_label = st.selectbox("選擇標的代號（含回測淨勝率）", list(SYMBOLS_DB[market].keys()))

live = fetch_live_analysis(market, symbol_label)

if live["ok"]:
    st.info(f"📡 **[{live['source']}] {symbol_label}** 最新報價：**{live['price']}** ｜ 14ATR：**{live['atr']}** ｜ 策略狀態：**{live['signal']}**（{live['time']}）")
    default_entry = live["price"]
    default_sl = live["suggested_sl"]
    default_dir = 0 if live["direction"] == "多" else 1
else:
    st.warning(f"即時行情暫時無法連線（{live.get('error')}），可直接手動輸入價格試算。")
    default_entry = 100.0
    default_sl = 95.0
    default_dir = 0

with col_d:
    direction = st.selectbox("交易方向", ["多", "空"], index=default_dir)

c1, c2, c3 = st.columns(3)
with c1:
    entry_price = st.number_input("進場價格", min_value=0.0001, value=float(default_entry), format="%.4f")
with c2:
    sl_price = st.number_input("止損價格（SL）", min_value=0.0001, value=float(default_sl), format="%.4f")
with c3:
    leverage = st.number_input("合約槓桿倍數（現貨填 1）", min_value=1, max_value=125, value=1 if "加密" not in market else 5)

r_dist = abs(entry_price - sl_price)
sl_pct = (r_dist / entry_price * 100) if entry_price > 0 else 0.0

if r_dist > 0 and entry_price > 0:
    order_u = max_loss_u / (r_dist / entry_price)
    order_twd = order_u * usd_twd
    margin_u = order_u / leverage
    loss_pct_of_capital = (max_loss_u / total_capital_u) * 100

    mmr = 0.005
    if leverage <= 1:
        liq_text = "無強平（1x / 現貨）"
        liq_sub = "現貨或無槓桿部位"
    else:
        if direction == "多":
            liq_p = entry_price * (1.0 - (1.0 / leverage) + mmr)
        else:
            liq_p = entry_price * (1.0 + (1.0 / leverage) - mmr)
        liq_p = max(liq_p, 0.0)
        liq_text = f"{liq_p:,.4f}"
        liq_sub = f"估算維持保證金 {mmr*100:.1f}% ({leverage}x)"

    sign = 1.0 if direction == "多" else -1.0
    tp1_def = (entry_price + sign * r_dist * 0.5) if "0.5R" in tp1_mode else (entry_price * (1 + sign * 0.0015))

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("建議下單總金額", f"{order_u:,.1f} U", f"NT$ {order_twd:,.0f}（保證金 {margin_u:,.1f} U）")
    m2.metric("止損價（SL）", f"{sl_price:,.4f}", f"止損幅 {sl_pct:.2f}%")
    m3.metric("估算強平價（Liq）", liq_text, liq_sub)
    m4.metric(
        "打止損最多虧損",
        f"-{max_loss_u:,.1f} U（{loss_pct_of_capital:.2f}%）",
        f"-NT$ {max_loss_u*usd_twd:,.0f}（佔總資金 {loss_pct_of_capital:.2f}%）"
    )

    st.markdown("#### 🎯 5 層階梯止盈目標（含 TP1 半倉減碼試算）")
    tp_levels = [
        ("TP1（平 50% 倉位・移防守）", 1.2, 0.5 if half_close_tp1 else 1.0),
        ("TP2（剩餘倉位目標）", 2.0, 0.5 if half_close_tp1 else 1.0),
        ("TP3（剩餘倉位目標）", 3.0, 0.5 if half_close_tp1 else 1.0),
        ("TP4（剩餘倉位目標）", 4.5, 0.5 if half_close_tp1 else 1.0),
        ("TP5（尾盤延伸目標 6.0R）", 6.0, 0.5 if half_close_tp1 else 1.0),
    ]
    tp_rows = []
    for label_tp, mult, ratio in tp_levels:
        tp_price = entry_price + sign * r_dist * mult
        gain_pct = (abs(tp_price - entry_price) / entry_price) * 100
        est_profit_u = (order_u * ratio) * (gain_pct / 100.0)
        est_profit_twd = est_profit_u * usd_twd
        tp_rows.append({
            "止盈層級": label_tp,
            "盈虧比 (R:R)": f"1 : {mult:.1f}",
            "預計平倉價": round(tp_price, 4),
            "漲跌幅": f"+{gain_pct:.2f}%",
            "計算倉位比例": f"{ratio*100:.0f}%",
            "預計獲利 (U)": f"+{est_profit_u:,.1f} U",
            "預計獲利 (台幣)": f"+NT$ {est_profit_twd:,.0f}",
        })
    st.dataframe(pd.DataFrame(tp_rows), use_container_width=True, hide_index=True)

    if st.button("➕ 建立這筆「進行中的持倉」開始追蹤"):
        new_pos = {
            "id": datetime.now().strftime("%Y%m%d%H%M%S"),
            "symbol": symbol_label,
            "strategy": SYMBOLS_DB[market][symbol_label]["strategy"],
            "direction": direction,
            "leverage": leverage,
            "entry": entry_price,
            "sl": sl_price,
            "liq": liq_text,
            "current_def": sl_price,
            "def_stage": "初始止損",
            "order_u": round(order_u, 2),
            "order_twd": round(order_twd, 0),
            "tp1": tp_rows[0]["預計平倉價"],
            "tp2": tp_rows[1]["預計平倉價"],
            "tp3": tp_rows[2]["預計平倉價"],
            "tp4": tp_rows[3]["預計平倉價"],
            "tp5": tp_rows[4]["預計平倉價"],
            "tp1_def": round(tp1_def, 4),
            "open_time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        st.session_state.logs["open"].append(new_pos)
        save_logs(st.session_state.logs)
        st.success(f"已加入進行中的持倉：{symbol_label}（{direction}）")
        st.rerun()

st.divider()

# === ③ 進行中的持倉 ===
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
            r1.metric("進場價 / 強平價", f"{pos['entry']} / {pos.get('liq', '-')}")
            r2.metric("下單金額", f"{pos['order_u']:,.1f} U", f"NT$ {pos['order_twd']:,.0f}")
            r3.metric("止損價 / 目前防守線", f"{pos['sl']} / {pos['current_def']}", pos["def_stage"])
            r4.metric("階梯止盈 (TP1~TP5)", f"{pos['tp1']} / {pos['tp2']} / {pos['tp3']}", f"TP4 {pos['tp4']} / TP5 {pos.get('tp5', '-')}")

            act1, act2, act3, act4 = st.columns([1.4, 1.2, 0.8, 0.8])
            with act1:
                st.selectbox(
                    "更新防守階段",
                    ["初始止損", f"過TP1防守 ({pos['tp1_def']})", f"過TP2鎖1.2R ({pos['tp1']})", f"過TP3鎖2.0R ({pos['tp2']})"],
                    key=f"stage_{pos['id']}"
                )
            with act2:
                exit_price = st.number_input("輸入實際平倉價", min_value=0.0001, value=float(pos["entry"]), format="%.4f", key=f"exit_{pos['id']}")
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

# === ④ 實戰績效與損益 ===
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
    fig.update_layout(
        height=280,
        margin=dict(l=10, r=10, t=20, b=10),
        paper_bgcolor="#0b0f17",
        plot_bgcolor="#131c2e",
        font=dict(color="#e6edf3"),
        xaxis_title="交易筆數",
        yaxis_title="帳戶資金 (U)",
    )
    st.plotly_chart(fig, use_container_width=True)

    st.dataframe(cdf[["symbol", "direction", "entry", "exit", "order_u", "pnl_u", "pnl_twd", "pnl_pct", "close_time"]], use_container_width=True)
    csv_data = cdf.to_csv(index=False).encode("utf-8-sig")
    st.download_button("⬇️ 下載實戰紀錄 CSV 備份", data=csv_data, file_name="my_real_trades.csv", mime="text/csv")
