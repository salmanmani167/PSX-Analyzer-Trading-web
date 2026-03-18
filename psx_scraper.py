"""
PSX Stock Analyzer
==================
- Search any PSX-listed stock
- Save/manage favorite stocks
- Get buy/sell/hold suggestions using technical analysis
- View latest company news & announcements
- Data sourced via Yahoo Finance (PSX stocks use .KA suffix)

Usage:
    python psx_scraper.py
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta

try:
    import yfinance as yf
    import pandas as pd
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.text import Text
    from rich.columns import Columns
    from rich import box
    import requests
except ImportError as e:
    print(f"Missing package: {e}\nRun: pip install yfinance pandas rich requests")
    sys.exit(1)

console = Console()
FAVORITES_FILE = "psx_favorites.json"

# ─────────────────────────────────────────────
# FAVORITES MANAGEMENT
# ─────────────────────────────────────────────

def load_favorites():
    if os.path.exists(FAVORITES_FILE):
        with open(FAVORITES_FILE, "r") as f:
            return json.load(f)
    return []

def save_favorites(favs):
    with open(FAVORITES_FILE, "w") as f:
        json.dump(favs, f, indent=2)

def add_favorite(symbol):
    favs = load_favorites()
    sym = symbol.upper()
    if sym not in favs:
        favs.append(sym)
        save_favorites(favs)
        console.print(f"[green]✓ {sym} added to favorites.[/green]")
    else:
        console.print(f"[yellow]{sym} is already in favorites.[/yellow]")

def remove_favorite(symbol):
    favs = load_favorites()
    sym = symbol.upper()
    if sym in favs:
        favs.remove(sym)
        save_favorites(favs)
        console.print(f"[red]✗ {sym} removed from favorites.[/red]")
    else:
        console.print(f"[yellow]{sym} not found in favorites.[/yellow]")

# ─────────────────────────────────────────────
# TICKER HELPER
# ─────────────────────────────────────────────

def to_yahoo_symbol(symbol: str) -> str:
    """Convert PSX ticker to Yahoo Finance format (e.g. ENGRO → ENGRO.KA)"""
    s = symbol.upper().strip()
    if not s.endswith(".KA"):
        s = s + ".KA"
    return s

# ─────────────────────────────────────────────
# TECHNICAL ANALYSIS
# ─────────────────────────────────────────────

def compute_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(window=period).mean()
    loss = (-delta.clip(upper=0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

def analyze_stock(symbol: str):
    """Fetch stock data and return analysis dict."""
    yahoo_sym = to_yahoo_symbol(symbol)
    ticker = yf.Ticker(yahoo_sym)

    try:
        hist = ticker.history(period="6mo")
        if hist.empty:
            return None, f"No data found for {yahoo_sym}. Check the ticker symbol."
    except Exception as e:
        return None, str(e)

    info = ticker.info

    close = hist["Close"]
    volume = hist["Volume"]

    # Moving averages
    ma20  = close.rolling(20).mean()
    ma50  = close.rolling(50).mean()
    ma200 = close.rolling(200).mean()

    # RSI
    rsi = compute_rsi(close)

    # Latest values
    current_price = close.iloc[-1]
    prev_close    = close.iloc[-2] if len(close) > 1 else current_price
    change_pct    = ((current_price - prev_close) / prev_close) * 100

    latest_rsi  = rsi.iloc[-1]
    latest_ma20 = ma20.iloc[-1]
    latest_ma50 = ma50.iloc[-1]
    latest_vol  = volume.iloc[-1]
    avg_vol     = volume.rolling(20).mean().iloc[-1]

    # 52-week high/low
    high_52w = close.rolling(252).max().iloc[-1] if len(close) >= 252 else close.max()
    low_52w  = close.rolling(252).min().iloc[-1] if len(close) >= 252 else close.min()

    # ── BUY / SELL / HOLD LOGIC ──────────────────
    signals = []
    score   = 0  # positive = buy, negative = sell

    if latest_rsi < 35:
        signals.append("RSI oversold — potential reversal ↑")
        score += 2
    elif latest_rsi > 70:
        signals.append("RSI overbought — caution advised ↓")
        score -= 2
    else:
        signals.append(f"RSI neutral ({latest_rsi:.1f})")

    if current_price > latest_ma20:
        signals.append("Price above 20-day MA — short-term bullish ↑")
        score += 1
    else:
        signals.append("Price below 20-day MA — short-term bearish ↓")
        score -= 1

    if current_price > latest_ma50:
        signals.append("Price above 50-day MA — medium-term bullish ↑")
        score += 1
    else:
        signals.append("Price below 50-day MA — medium-term bearish ↓")
        score -= 1

    if latest_vol > avg_vol * 1.5:
        signals.append("High volume — strong movement signal ↑")
        score += 1
    elif latest_vol < avg_vol * 0.5:
        signals.append("Low volume — weak conviction")
        score -= 0

    # Price near 52w low
    if current_price <= low_52w * 1.05:
        signals.append("Near 52-week low — possible value entry ↑")
        score += 1

    # Final verdict
    if score >= 3:
        verdict = "STRONG BUY ✅"
        verdict_color = "bold green"
    elif score >= 1:
        verdict = "BUY 🟢"
        verdict_color = "green"
    elif score == 0:
        verdict = "HOLD 🟡"
        verdict_color = "yellow"
    elif score >= -2:
        verdict = "WAIT / NEUTRAL 🟠"
        verdict_color = "yellow"
    else:
        verdict = "AVOID / SELL 🔴"
        verdict_color = "red"

    return {
        "symbol":        symbol.upper(),
        "yahoo_sym":     yahoo_sym,
        "name":          info.get("longName") or info.get("shortName", symbol.upper()),
        "sector":        info.get("sector", "N/A"),
        "current_price": current_price,
        "change_pct":    change_pct,
        "rsi":           latest_rsi,
        "ma20":          latest_ma20,
        "ma50":          latest_ma50,
        "high_52w":      high_52w,
        "low_52w":       low_52w,
        "volume":        latest_vol,
        "avg_volume":    avg_vol,
        "signals":       signals,
        "score":         score,
        "verdict":       verdict,
        "verdict_color": verdict_color,
        "news":          ticker.news[:5] if ticker.news else [],
    }, None

# ─────────────────────────────────────────────
# DISPLAY FUNCTIONS
# ─────────────────────────────────────────────

def display_analysis(data):
    sym   = data["symbol"]
    name  = data["name"]
    price = data["current_price"]
    chg   = data["change_pct"]
    chg_color = "green" if chg >= 0 else "red"
    chg_sign  = "+" if chg >= 0 else ""

    # ── Header panel ──
    header = Text()
    header.append(f"  {name}\n", style="bold white")
    header.append(f"  {sym}  |  PKR {price:.2f}  ", style="bold cyan")
    header.append(f"({chg_sign}{chg:.2f}%)\n", style=f"bold {chg_color}")
    header.append(f"  Sector: {data['sector']}", style="dim white")
    console.print(Panel(header, title="[bold yellow]📈 PSX Stock Analysis[/bold yellow]", border_style="yellow"))

    # ── Price stats table ──
    t = Table(box=box.SIMPLE_HEAVY, show_header=True, header_style="bold cyan")
    t.add_column("Metric", style="bold white", min_width=20)
    t.add_column("Value",  style="cyan")

    t.add_row("Current Price",  f"PKR {price:.2f}")
    t.add_row("RSI (14)",        f"{data['rsi']:.1f}")
    t.add_row("20-Day MA",       f"PKR {data['ma20']:.2f}")
    t.add_row("50-Day MA",       f"PKR {data['ma50']:.2f}")
    t.add_row("52-Week High",    f"PKR {data['high_52w']:.2f}")
    t.add_row("52-Week Low",     f"PKR {data['low_52w']:.2f}")
    t.add_row("Volume (Today)",  f"{int(data['volume']):,}")
    t.add_row("Avg Volume (20d)",f"{int(data['avg_volume']):,}")

    console.print(t)

    # ── Signals ──
    sig_text = "\n".join(f"  • {s}" for s in data["signals"])
    console.print(Panel(sig_text, title="[bold blue]📊 Signals[/bold blue]", border_style="blue"))

    # ── Verdict ──
    console.print(Panel(
        f"\n  [bold {data['verdict_color']}]{data['verdict']}[/bold {data['verdict_color']}]\n",
        title="[bold magenta]💡 Recommendation[/bold magenta]",
        border_style="magenta"
    ))

def display_news(news_list, symbol):
    if not news_list:
        console.print("[dim]No recent news found.[/dim]")
        return

    console.print(Panel("", title=f"[bold yellow]📰 Latest News — {symbol}[/bold yellow]", border_style="yellow"))
    for i, item in enumerate(news_list, 1):
        title     = item.get("title", "No title")
        publisher = item.get("publisher", "Unknown")
        link      = item.get("link", "")
        ts        = item.get("providerPublishTime", 0)
        date_str  = datetime.fromtimestamp(ts).strftime("%d %b %Y, %I:%M %p") if ts else "N/A"

        console.print(f"  [bold cyan]{i}.[/bold cyan] [white]{title}[/white]")
        console.print(f"     [dim]{publisher}  •  {date_str}[/dim]")
        if link:
            console.print(f"     [blue underline]{link}[/blue underline]")
        console.print()

def display_favorites_summary():
    favs = load_favorites()
    if not favs:
        console.print("[yellow]No favorites saved yet.[/yellow]")
        return

    console.print(Panel("", title="[bold green]⭐ Favorites Overview[/bold green]", border_style="green"))
    t = Table(box=box.ROUNDED, show_header=True, header_style="bold green")
    t.add_column("Symbol",    style="bold white",  min_width=10)
    t.add_column("Price",     style="cyan",         min_width=12)
    t.add_column("Change",    style="white",        min_width=10)
    t.add_column("RSI",       style="white",        min_width=8)
    t.add_column("Signal",    style="white",        min_width=18)
    t.add_column("Verdict",   style="bold",         min_width=20)

    for sym in favs:
        console.print(f"[dim]Fetching {sym}...[/dim]", end="\r")
        data, err = analyze_stock(sym)
        if err:
            t.add_row(sym, "Error", "-", "-", "-", f"[red]{err[:30]}[/red]")
            continue
        chg   = data["change_pct"]
        chg_c = "green" if chg >= 0 else "red"
        chg_s = "+" if chg >= 0 else ""
        t.add_row(
            data["symbol"],
            f"PKR {data['current_price']:.2f}",
            f"[{chg_c}]{chg_s}{chg:.2f}%[/{chg_c}]",
            f"{data['rsi']:.1f}",
            data["signals"][0][:30],
            f"[{data['verdict_color']}]{data['verdict']}[/{data['verdict_color']}]",
        )
        time.sleep(0.3)  # be polite to the API

    console.print(t)

# ─────────────────────────────────────────────
# MAIN MENU
# ─────────────────────────────────────────────

def print_menu():
    console.print("\n[bold yellow]─────────────── PSX STOCK ANALYZER ───────────────[/bold yellow]")
    console.print("  [cyan]1.[/cyan]  Analyze a stock")
    console.print("  [cyan]2.[/cyan]  View all favorites")
    console.print("  [cyan]3.[/cyan]  Add stock to favorites")
    console.print("  [cyan]4.[/cyan]  Remove stock from favorites")
    console.print("  [cyan]5.[/cyan]  View news for a stock")
    console.print("  [cyan]6.[/cyan]  Exit")
    console.print("[bold yellow]───────────────────────────────────────────────────[/bold yellow]")

def get_symbol_input(prompt="Enter PSX ticker (e.g. ENGRO, LUCK, HBL): "):
    sym = console.input(f"[bold green]{prompt}[/bold green]").strip().upper()
    return sym

def main():
    console.print(Panel(
        "[bold cyan]PSX Stock Analyzer[/bold cyan]\n[dim]Live data via Yahoo Finance • Technical signals • News alerts[/dim]",
        border_style="cyan"
    ))

    while True:
        print_menu()
        choice = console.input("[bold white]Choose option: [/bold white]").strip()

        if choice == "1":
            sym = get_symbol_input()
            if not sym:
                continue
            console.print(f"\n[dim]Fetching data for {sym}...[/dim]")
            data, err = analyze_stock(sym)
            if err:
                console.print(f"[red]Error: {err}[/red]")
            else:
                display_analysis(data)

        elif choice == "2":
            display_favorites_summary()

        elif choice == "3":
            sym = get_symbol_input("Enter ticker to add to favorites: ")
            if sym:
                add_favorite(sym)

        elif choice == "4":
            favs = load_favorites()
            if not favs:
                console.print("[yellow]No favorites to remove.[/yellow]")
            else:
                console.print(f"Current favorites: [cyan]{', '.join(favs)}[/cyan]")
                sym = get_symbol_input("Enter ticker to remove: ")
                if sym:
                    remove_favorite(sym)

        elif choice == "5":
            sym = get_symbol_input()
            if not sym:
                continue
            console.print(f"\n[dim]Fetching news for {sym}...[/dim]")
            data, err = analyze_stock(sym)
            if err:
                console.print(f"[red]Error: {err}[/red]")
            else:
                display_news(data["news"], sym)

        elif choice == "6":
            console.print("[bold cyan]Goodbye! Happy investing.[/bold cyan]")
            break

        else:
            console.print("[red]Invalid option. Please choose 1–6.[/red]")

if __name__ == "__main__":
    main()
