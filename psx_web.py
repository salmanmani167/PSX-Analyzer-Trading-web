"""
PSX Stock Analyzer — Web UI
============================
Run: python3 psx_web.py
Open: http://localhost:5000
"""

import json
import math
import os
import re
import requests
from datetime import datetime, timedelta

try:
    from flask import Flask, jsonify, render_template, request
    import yfinance as yf
    import pandas as pd
except ImportError as e:
    print(f"Missing package: {e}\nRun: pip3 install flask yfinance pandas")
    raise

# ── Geopolitical Risk Config ──────────────────────────────
# Set to "HIGH", "MEDIUM", or "LOW". Update as global situation changes.
GEOPOLITICAL_RISK = "HIGH"
GEOPOLITICAL_NOTE = (
    "Active conflict between US/Israel and Iran is creating global market uncertainty. "
    "Oil, energy, and emerging markets like Pakistan are particularly exposed. "
    "Exercise caution on all buy signals."
)

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False
# Replace NaN/Inf with null in all JSON responses
import json as _json
class _SafeEncoder(_json.JSONEncoder):
    def iterencode(self, o, _one_shot=False):
        # walk the object and replace nan/inf with None before encoding
        return super().iterencode(self._sanitize(o), _one_shot)
    def _sanitize(self, obj):
        if isinstance(obj, float):
            return None if (math.isnan(obj) or math.isinf(obj)) else obj
        if isinstance(obj, dict):
            return {k: self._sanitize(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._sanitize(v) for v in obj]
        return obj
app.json_encoder = _SafeEncoder
FAVORITES_FILE = os.path.join(os.path.dirname(__file__), "psx_favorites.json")


# ── Helpers ──────────────────────────────────────────────

TICKER_ALIASES = {
    "HUBCO": "HUBC",
    "FFBL":  "FFL",
}

def to_yahoo(symbol: str) -> str:
    s = symbol.upper().strip()
    if s.endswith(".KA"):
        return s
    s = TICKER_ALIASES.get(s, s)
    return s + ".KA"


def compute_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(window=period).mean()
    loss = (-delta.clip(upper=0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


def clean(val):
    """NaN / Inf → None for JSON safety."""
    try:
        return None if (val is None or math.isnan(val) or math.isinf(val)) else val
    except (TypeError, ValueError):
        return val


def clean_list(lst):
    return [clean(v) for v in lst]


# ── Period mappings ───────────────────────────────────────

# Maps UI period key → (yfinance period, yfinance interval)
YFINANCE_PERIOD_MAP = {
    "1d":  ("5d",  "1h"),   # .KA stocks don't support 5m intraday; 1h for 5 days gives latest bars
    "1wk": ("1mo", "1d"),
    "1mo": ("3mo", "1d"),
    "1y":  ("1y",  "1d"),
    "5y":  ("5y",  "1wk"),
}
# Maps UI period key → days cutoff for PSX EOD fallback
PSX_FALLBACK_DAYS = {
    "1d":  5,    # last 3-5 trading days (handles weekends)
    "1wk": 10,
    "1mo": 95,
    "1y":  370,
    "5y":  1830,
}

# ── PSX direct fallback ───────────────────────────────────

def fetch_psx_history(symbol: str, period: str = "1mo"):
    """Fetch OHLCV from dps.psx.com.pk when Yahoo Finance has no data."""
    try:
        url = f"https://dps.psx.com.pk/timeseries/eod/{symbol.upper()}"
        resp = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") != 1 or not payload.get("data"):
            return None
        records = payload["data"]  # [[ts_sec, open, volume, close], ...]
        cutoff = datetime.now() - timedelta(days=PSX_FALLBACK_DAYS.get(period, 35))
        rows = []
        for r in records:
            ts, o, v, c = r[0], r[1], r[2], r[3]
            dt = datetime.fromtimestamp(ts)
            if dt < cutoff:
                continue
            rows.append({"Date": dt, "Open": o, "High": max(o, c),
                         "Low": min(o, c), "Close": c, "Volume": v})
        if not rows:
            return None
        df = pd.DataFrame(rows).sort_values("Date").set_index("Date")
        return df
    except Exception:
        return None


# ── PSX live quote (today's intraday data) ────────────────

def fetch_psx_live_quote(symbol: str):
    """Scrape today's live OHLV + current price from dps.psx.com.pk/company/{symbol}."""
    try:
        url = f"https://dps.psx.com.pk/company/{symbol.upper()}"
        resp = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        html = resp.text

        # Current price: <div class="quote__close">Rs.356.53</div>
        price_m = re.search(r'quote__close[^>]*>Rs\.([\d,\.]+)<', html)
        current = float(price_m.group(1).replace(',', '')) if price_m else None

        # Change value
        change_m = re.search(r'change__value[^>]*>([\d,\.]+)<', html)
        change_val = float(change_m.group(1).replace(',', '')) if change_m else 0

        # Direction (pos/neg)
        is_neg = 'change__text--neg' in html[:html.find('change__value') + 200] if change_m else False

        # stats_label/stats_value pairs — first block is the regular market
        pairs = re.findall(
            r'stats_label">([^<]+)</div><div class="stats_value">([^<]+)</div>', html
        )
        stats: dict = {}
        for k, v in pairs[:12]:
            key = k.strip()
            if key not in stats:   # only first occurrence (regular market)
                stats[key] = v.replace(',', '').strip()

        def _f(key):
            try: return float(stats[key])
            except: return None

        o, h, l, vol = _f("Open"), _f("High"), _f("Low"), _f("Volume")
        ldcp = _f("LDCP")
        if not all([o, h, l]):
            return None

        return {
            "price":    current or ldcp,
            "open":     o,
            "high":     h,
            "low":      l,
            "volume":   int(vol) if vol else 0,
            "ldcp":     ldcp,
            "change":   -change_val if is_neg else change_val,
        }
    except Exception:
        return None


# ── Symbols cache ─────────────────────────────────────────

import time as _time
_symbols_cache: dict = {"data": None, "ts": 0}

def get_all_symbols():
    now = _time.time()
    if _symbols_cache["data"] is None or now - _symbols_cache["ts"] > 3600:
        try:
            resp = requests.get(
                "https://dps.psx.com.pk/symbols",
                timeout=10, headers={"User-Agent": "Mozilla/5.0"}
            )
            all_syms = resp.json()
            equities = [
                {"symbol": s["symbol"], "name": s.get("name", ""), "sector": s.get("sectorName", "")}
                for s in all_syms
                if not s.get("isDebt") and not s.get("isETF")
            ]
            equities.sort(key=lambda x: x["symbol"])
            _symbols_cache["data"] = equities
            _symbols_cache["ts"] = now
        except Exception:
            return _symbols_cache["data"] or []
    return _symbols_cache["data"]


# ── Core analysis ─────────────────────────────────────────

def get_stock_data(symbol: str, period: str = "1mo"):
    yahoo_sym = to_yahoo(symbol)
    ticker = yf.Ticker(yahoo_sym)
    psx_fallback = False

    yf_period, yf_interval = YFINANCE_PERIOD_MAP.get(period, ("1mo", "1d"))

    try:
        hist = ticker.history(period=yf_period, interval=yf_interval)
    except Exception:
        hist = pd.DataFrame()

    if hist.empty:
        hist = fetch_psx_history(symbol, period)
        if hist is None or hist.empty:
            return None, f"No data found for {symbol}. Not available on Yahoo Finance or PSX data feed."
        psx_fallback = True

    # ── Inject today's live data if not already present ──
    live_quote = fetch_psx_live_quote(symbol)
    today = datetime.now().date()
    hist_dates = [d.date() if hasattr(d, 'date') else d for d in hist.index]
    if live_quote and today not in hist_dates:
        live_row = pd.DataFrame([{
            "Open":   live_quote["open"],
            "High":   live_quote["high"],
            "Low":    live_quote["low"],
            "Close":  live_quote["price"],
            "Volume": live_quote["volume"],
        }], index=[pd.Timestamp(today)])
        hist = pd.concat([hist, live_row])

    info = {}
    if not psx_fallback:
        try:
            info = ticker.info or {}
        except Exception:
            pass

    # Override current price with live quote if available
    if live_quote and live_quote.get("price"):
        _live_price = live_quote["price"]
        _live_ldcp  = live_quote.get("ldcp")
    else:
        _live_price = None
        _live_ldcp  = None

    close  = hist["Close"]
    high_s = hist["High"]
    low_s  = hist["Low"]
    open_s = hist["Open"]
    volume = hist["Volume"]

    ma20 = close.rolling(20).mean()
    ma50 = close.rolling(50).mean()
    rsi  = compute_rsi(close)

    current_price = _live_price if _live_price else float(close.iloc[-1])
    prev_close    = _live_ldcp if _live_ldcp else (float(close.iloc[-2]) if len(close) > 1 else current_price)
    change_pct    = ((current_price - prev_close) / prev_close) * 100

    latest_rsi  = float(rsi.iloc[-1])
    latest_ma20 = float(ma20.iloc[-1])
    latest_ma50 = float(ma50.iloc[-1])
    latest_vol  = float(volume.iloc[-1])
    _avg_vol_raw = volume.rolling(min(20, len(volume))).mean().iloc[-1]
    avg_vol      = float(_avg_vol_raw) if not math.isnan(_avg_vol_raw) else latest_vol

    high_52w = float(close.rolling(252).max().iloc[-1] if len(close) >= 252 else close.max())
    low_52w  = float(close.rolling(252).min().iloc[-1] if len(close) >= 252 else close.min())

    # ── Signals ──
    signals = []
    score   = 0

    if latest_rsi < 35:
        signals.append({"text": "RSI oversold — potential reversal", "type": "bullish"})
        score += 2
    elif latest_rsi > 70:
        signals.append({"text": "RSI overbought — caution advised", "type": "bearish"})
        score -= 2
    else:
        signals.append({"text": f"RSI neutral ({latest_rsi:.1f})", "type": "neutral"})

    if current_price > latest_ma20:
        signals.append({"text": "Price above 20-day MA — short-term bullish", "type": "bullish"})
        score += 1
    else:
        signals.append({"text": "Price below 20-day MA — short-term bearish", "type": "bearish"})
        score -= 1

    if current_price > latest_ma50:
        signals.append({"text": "Price above 50-day MA — medium-term bullish", "type": "bullish"})
        score += 1
    else:
        signals.append({"text": "Price below 50-day MA — medium-term bearish", "type": "bearish"})
        score -= 1

    if latest_vol > avg_vol * 1.5:
        signals.append({"text": "High volume — strong movement signal", "type": "bullish"})
        score += 1
    elif latest_vol < avg_vol * 0.5:
        signals.append({"text": "Low volume — weak conviction", "type": "neutral"})

    if current_price <= low_52w * 1.05:
        signals.append({"text": "Near 52-week low — possible value entry", "type": "bullish"})
        score += 1

    # ── Geopolitical risk ──
    if GEOPOLITICAL_RISK == "HIGH":
        signals.append({"text": f"⚠️ High geopolitical risk: {GEOPOLITICAL_NOTE}", "type": "bearish"})
        score -= 2
    elif GEOPOLITICAL_RISK == "MEDIUM":
        signals.append({"text": f"⚠️ Elevated geopolitical risk — trade cautiously", "type": "neutral"})
        score -= 1

    if score >= 3:
        verdict, verdict_class = "STRONG BUY",  "strong-buy"
    elif score >= 1:
        verdict, verdict_class = "BUY",          "buy"
    elif score == 0:
        verdict, verdict_class = "HOLD",         "hold"
    elif score >= -2:
        verdict, verdict_class = "NEUTRAL",      "neutral"
    else:
        verdict, verdict_class = "SELL",         "sell"

    # ── News ──
    news_items = []
    try:
        for item in (ticker.news or [])[:6]:
            content   = item.get("content", item) if isinstance(item, dict) else {}
            title     = content.get("title",    item.get("title", ""))     if isinstance(content, dict) else item.get("title", "")
            link_obj  = content.get("canonicalUrl", {}) if isinstance(content, dict) else {}
            link      = link_obj.get("url", "") if isinstance(link_obj, dict) else item.get("link", "")
            provider  = content.get("provider", {}) if isinstance(content, dict) else {}
            publisher = provider.get("displayName", item.get("publisher", "")) if isinstance(provider, dict) else item.get("publisher", "Unknown")
            ts        = item.get("providerPublishTime", 0)
            date_str  = datetime.fromtimestamp(ts).strftime("%d %b %Y") if ts else "N/A"
            if title:
                news_items.append({"title": title, "publisher": publisher, "link": link, "date": date_str})
    except Exception:
        pass

    # ── Volume colors ──
    vol_colors = []
    for i in range(len(close)):
        vol_colors.append("#26a69a" if i == 0 or close.iloc[i] >= close.iloc[i - 1] else "#ef5350")

    base_fmt = "%b %d %H:%M" if yf_interval in ("5m", "1h", "90m") and not psx_fallback else "%b %d"
    dates = []
    for d in hist.index:
        label = d.strftime(base_fmt)
        # Clean up midnight label from injected live row
        if label.endswith(" 00:00"):
            label = label[:-6]
        dates.append(label)

    return {
        "symbol":        symbol.upper(),
        "yahoo_sym":     yahoo_sym,
        "psx_fallback":  psx_fallback,
        "geo_risk":      GEOPOLITICAL_RISK,
        "name":          info.get("longName") or info.get("shortName", symbol.upper()),
        "sector":        info.get("sector", "N/A"),
        "market_cap":    info.get("marketCap"),
        "pe_ratio":      info.get("trailingPE"),
        "current_price": clean(round(current_price, 2)),
        "change_pct":    clean(round(change_pct, 2)),
        "rsi":           clean(round(latest_rsi, 1)),
        "ma20":          clean(round(latest_ma20, 2)),
        "ma50":          clean(round(latest_ma50, 2)),
        "high_52w":      clean(round(high_52w, 2)),
        "low_52w":       clean(round(low_52w, 2)),
        "volume":        int(latest_vol),
        "avg_volume":    int(avg_vol),
        "signals":       signals,
        "score":         score,
        "verdict":       verdict,
        "verdict_class": verdict_class,
        "news":          news_items,
        "chart": {
            "dates":      dates,
            "open":       clean_list(open_s.round(2).tolist()),
            "high":       clean_list(high_s.round(2).tolist()),
            "low":        clean_list(low_s.round(2).tolist()),
            "close":      clean_list(close.round(2).tolist()),
            "volume":     [int(v) for v in volume.tolist()],
            "vol_colors": vol_colors,
            "ma20":       clean_list(ma20.round(2).tolist()),
            "ma50":       clean_list(ma50.round(2).tolist()),
            "rsi":        clean_list(rsi.round(1).tolist()),
        },
    }, None


# ── Favorites helpers ─────────────────────────────────────

def load_favs():
    if os.path.exists(FAVORITES_FILE):
        with open(FAVORITES_FILE) as f:
            return json.load(f)
    return []


def save_favs(favs):
    with open(FAVORITES_FILE, "w") as f:
        json.dump(favs, f, indent=2)


# ── Routes ────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/symbols")
def symbols():
    data = get_all_symbols()
    return jsonify(data)


@app.route("/api/analyze/<symbol>")
def analyze(symbol):
    period = request.args.get("period", "6mo")
    data, err = get_stock_data(symbol.upper(), period)
    if err:
        return jsonify({"error": err}), 400
    return jsonify(data)


@app.route("/api/favorites", methods=["GET"])
def get_favorites():
    return jsonify(load_favs())


@app.route("/api/favorites", methods=["POST"])
def add_favorite():
    sym = (request.json or {}).get("symbol", "").upper().strip()
    if not sym:
        return jsonify({"error": "No symbol"}), 400
    favs = load_favs()
    if sym not in favs:
        favs.append(sym)
        save_favs(favs)
    return jsonify({"ok": True, "favorites": favs})


@app.route("/api/favorites/<symbol>", methods=["DELETE"])
def remove_favorite(symbol):
    favs = load_favs()
    sym = symbol.upper()
    if sym in favs:
        favs.remove(sym)
        save_favs(favs)
    return jsonify({"ok": True, "favorites": favs})


if __name__ == "__main__":
    print("\n  PSX Analyzer  →  http://localhost:5000\n")
    app.run(debug=False, port=5000)
