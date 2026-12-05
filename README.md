# NIFTY Desk

A local, always-on dashboard for Indian index options (F&O). It reads delayed market data, scores the setup, suggests a plan (entry, stop, targets), sizes the trade to your capital and risk limit, and forecasts the next hour and the next session.

It is a **decision aid, not a broker**. It never places orders, and nothing leaves your computer except price requests.

![Dashboard, light theme](assets/dashboard-light.png)

> **Not financial advice.** Data is delayed, option premiums are estimates, and the forecast has a small edge at best. See [Limitations](#limitations).

---

## Contents

1. [What it does](#what-it-does)
2. [Quick start](#quick-start)
3. [Using the dashboard](#using-the-dashboard)
4. [Chart timeframes](#chart-timeframes)
5. [How the signal works](#how-the-signal-works)
6. [Position sizing](#position-sizing)
7. [Forecast](#forecast)
8. [Settings page](#settings-page)
9. [Project layout](#project-layout)
10. [API](#api)
11. [Configuration](#configuration)
12. [Backtest tool](#backtest-tool)
13. [Troubleshooting](#troubleshooting)
14. [Limitations](#limitations)

Architecture diagrams are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## What it does

| Capability | Detail |
|---|---|
| **Many markets** | NIFTY 50, Bank NIFTY, SENSEX, FINNIFTY, MIDCPNIFTY, NIFTY IT, plus up to 12 markets you add. Each has its own on/off switch |
| **Continuous running** | One analysis thread and one price-sampling thread per started market. Refreshes every 30 s while open, every 5 min while closed |
| **Candlestick chart** | Timeframes 5s, 15s, 30s, 1m, 2m, 3m, 5m. Green candles close up, red close down. Shows pivot levels and the forecast cone |
| **Signal** | Up to eight indicator votes become a score. Output is **Buy**, **Watch** or **Wait**, with the exact level that triggers an entry and the reason when it does not |
| **Trade plan** | Entry, stop, three targets, rounded to the strike step |
| **Position sizing** | Estimated option premiums at nearby strikes, cost, loss at stop, and the largest lot count that fits both capital and risk |
| **Forecast** | Probability of an up move over the next hour, volatility cone, and next-session ranges |
| **Editable inputs** | Capital, risk %, lot size, lots and stop are edited on the page; everything recalculates immediately |
| **Settings page** | Dashboard name, data source, add or remove markets, refresh rates |
| **Signal history** | A log of every change of signal state |
| **One-click launch** | `start.bat` installs what is missing and opens the browser |

### Who it is for

| Use | How the dashboard helps |
|---|---|
| Small-capital option buyers | Shows when a trade is *not* affordable at your risk limit, instead of letting you size it blindly |
| Rule-based intraday traders | Makes the entry rule explicit: a named level and a closing candle, not a feeling |
| Watching several indices | Start NIFTY and SENSEX together; switch between them in one tab |
| Learning | Every vote and every blocker is written out in plain language |

---

## Quick start

**Requirements:** Windows (macOS and Linux also work using the manual steps), Python 3.10 or newer, and an internet connection.

### Windows: double-click

1. Double-click **`start.bat`**.
2. On first run it installs the packages, which takes about a minute.
3. Your browser opens at <http://127.0.0.1:8000>.
4. Leave the black window open. Close it, or run **`stop.bat`**, to stop.

### Manual

```powershell
pip install -r requirements.txt
python run.py
```

Then open <http://127.0.0.1:8000>.

### What happens on launch

| Step | Detail |
|---|---|
| 1 | NIFTY 50 starts automatically |
| 2 | The first load downloads about 60 days of 5-minute bars and trains the forecast model (a few seconds) |
| 3 | Other markets start only when you switch them on |
| 4 | Your settings are read from `data/settings.json` |

Set `NO_BROWSER=1` before running `start.bat` to skip opening the browser.

---

## Using the dashboard

The page has these areas, top to bottom.

| Area | What it shows |
|---|---|
| **Top bar** | Dashboard name, Settings link, light/dark toggle, clock |
| **Market tabs** | One tab per market with a switch to start or stop analysing it |
| **Price header** | Last price, day change, and stat tiles for VIX, range and the confirmation index |
| **Trade inputs** | Capital, risk %, lot size, lots and optional stop. Edit any field; invalid values turn red and are not saved |
| **Intraday chart** | Full width. Pick a timeframe from the bar above it |
| **Signal** and **Forecast** | Side by side. The signal card shows the score bar, trigger, and every vote |
| **Position sizing** | Full width table of strikes and what each costs and risks |
| **Signal history** | Recent changes of state |

### Starting and stopping a market

Use the switch on a market's tab. A stopped market uses no network and no CPU. Markets are independent: stopping SENSEX does not affect NIFTY.

### Editing capital, lots and risk

| Field | Meaning | Range |
|---|---|---|
| Capital | Money you can use for the trade | ₹1,000 to ₹10 crore |
| Risk per trade | Percent of capital you accept losing if the stop is hit | 0.1% to 100% |
| Daily loss limit | Percent of capital at which you stop for the day | 0.1% to 100% |
| Lot size | Contract size for this market | 0 to 100,000 |
| Lots | How many lots you plan to trade | 1 to 1,000 |
| Stop override | Your own stop distance in points. `0` means automatic | 0 to 5,000 |

Edits save about half a second after you stop typing and are stored in `data/settings.json`, so they survive restarts. No data is re-downloaded; the numbers are recomputed from what the server already holds.

> Exchange lot sizes change from time to time. The defaults are in `core/config.py`; confirm the current value with your broker and edit it on the page.

![Dark theme](assets/dashboard-dark.png)

---

## Chart timeframes

| Timeframe | Source | Notes |
|---|---|---|
| **5s, 15s, 30s** | Price samples the server takes every few seconds | Exist only while the market is open **and** that market is started. Yahoo updates about once a minute, so some candles are flat. Lost on restart |
| **1m** | Real 1-minute bars | Today's session |
| **2m, 3m, 5m** | 1-minute bars combined, anchored at 09:15 | The 5m chart also draws the forecast cone |

Candles are **green** when the close is above the open and **red** when below. When the market is closed the sub-minute views show an explanation instead of an empty chart.

---

## How the signal works

The signal answers two separate questions: *which way do conditions lean* and *has the entry actually triggered*.

### 1. The score

Up to eight votes, each +1, 0 or −1, are added.

| Vote | Bullish (+1) when | Bearish (−1) when | Neutral (0) |
|---|---|---|---|
| Trend | EMA 9 is above EMA 21 | Below | never |
| Price vs EMA 21 | Price above EMA 21 | Below | never |
| Pivot | Price above the day's pivot | Below | never |
| Day move | Up 0.1% or more from today's open | Down 0.1% or more | Between |
| Confirmation index | The partner index is up 0.1% or more today | Down 0.1% or more | Between |
| Momentum | RSI(14) at 55 or above | 45 or below | 46 to 54 |
| Opening range | Price above the first-15-minute high | Below its low | Inside it |
| Forecast | 55% or more chance of a higher price in 60 min | 45% or less | Between |

Opening range appears once the first 15 minutes have traded, and Forecast once the model is trained, so the maximum score is 6 to 8.

### 2. The state

| Score | Meaning |
|---|---|
| +3 or more | Leans bullish (calls, **CE**) |
| −3 or less | Leans bearish (puts, **PE**) |
| Between | **Wait**: indicators disagree |

| State shown | What it means | What to do |
|---|---|---|
| **Buy PE / Buy CE** | Lean is clear **and** every entry condition is met now | The card shows entry, stop and targets |
| **Watch PE / Watch CE** | Lean is clear but a condition is missing | The card names it, for example "wait for a 5-minute close below 25,535" |
| **Wait** | No direction | Do nothing |

### Entry conditions

A Buy needs all of these:

| Condition | Why |
|---|---|
| A 5-minute candle has **closed** beyond the trigger level (S1 or the opening-range low for PE; R1 or the opening-range high for CE) | A wick through a level is not a break |
| The move is not already stretched (less than 1.5 stops past the level) | Late entries have poor reward for the risk |
| The market is open, between 09:30 and 15:15 | Avoids the noisy open and the closing squeeze |
| The confirmation index is not moving against you | Two indices disagreeing is a warning |

### Stop and targets

| Item | Rule |
|---|---|
| Stop distance | The larger of 2 × the typical 5-minute range (a median-based ATR) and 0.2% of price, rounded to the strike step. Your override replaces it |
| T1, T2, T3 | 1R, 2R and 3R from entry, where R is the stop distance |

The full rules are in [`src/fno_desk/analysis/signal.py`](src/fno_desk/analysis/signal.py). A flowchart is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#7-signal-decision-logic).

---

## Position sizing

The sizing card works out what a trade would cost and risk, using your inputs.

| Column | Meaning |
|---|---|
| Strike | Nearby strikes, at the money and a few either side |
| Premium | **Estimated** price from Black-Scholes, using India VIX as volatility and the next weekly expiry |
| Cost per lot | Premium × lot size |
| Loss at stop | Estimated option loss if the underlying reaches your stop |
| Max lots | The smaller of *what capital allows* and *what your risk budget allows* |
| Verdict | Whether at least one lot fits both limits |

With the default ₹10,000 capital and 1% risk, the risk budget is ₹100. If one lot would lose more than that at the stop, the card says **skip the trade**; it does not suggest a smaller stop to make it fit.

> Premiums are model estimates, not live quotes. Real prices differ because of spreads, skew and demand. Check the option chain on your broker before placing anything.

---

## Forecast

| Output | How it is made |
|---|---|
| **Probability up (next hour)** | A gradient-boosted classifier trained on recent bars (features built from recent returns, momentum and volatility). Trained on the older 75% of the data and checked on the newest 25% |
| **Shrinkage** | The probability is pulled toward 50% unless the model shows an edge on the held-out data |
| **Volatility cone** | A range for the next 60 minutes from recent volatility |
| **Next session** | ±1σ and ±2σ ranges for the next trading day |

The model retrains every 30 minutes. Its held-out accuracy is typically 55–57%, a small edge. Treat it as one vote among eight, not a prediction.

---

## Settings page

Open it from the top bar, or go to <http://127.0.0.1:8000/settings>.

![Settings](assets/settings.png)

| Section | What you can do |
|---|---|
| **Dashboard name** | Rename the dashboard; the name appears in the top bar and the browser tab title |
| **Data source** | See available providers. **Yahoo Finance** is the default and the only one connected. Others are listed as *Not connected*. **Test connection** checks that prices arrive |
| **Markets** | See every market with its symbol and lot size. Remove ones you added |
| **Add market** | Enter a name, a Yahoo symbol (for example `RELIANCE.NS` or `^NSEI`), a lot size and a strike step. The symbol is checked live before it is saved |
| **Refresh rates** | Seconds between updates while open and closed, and between price samples |

### Providers

| Provider | Status | Notes |
|---|---|---|
| Yahoo Finance | **Connected (default)** | Free, delayed by about a minute, no key |
| Groww, Zerodha Kite, Upstox, Angel One, Dhan | Not connected | Listed so the interface is ready. Adding one means writing a class; see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#10-adding-a-data-provider) |

### Adding a market

| Rule | Detail |
|---|---|
| Limit | Up to 12 added markets |
| Symbol | Letters, digits and `^ . & _ = -`, up to 25 characters |
| Check | The symbol must return data before it is saved |
| Options | Added markets get charts, signal and forecast. Option sizing needs a lot size above 0 |

---

## Project layout

```
Stock/
├── run.py                  entry point (python run.py)
├── start.bat / stop.bat    Windows launcher and stopper
├── requirements.txt
├── data/settings.json      your saved settings (created on first edit)
├── assets/                 screenshots used in this README
├── docs/ARCHITECTURE.md    Mermaid diagrams
├── tools/backtest.py       offline replay of the signal rules
└── src/fno_desk/
    ├── app.py              builds the FastAPI app
    ├── core/               config, settings, clock, paths
    ├── data/               providers (Yahoo) and the feed
    ├── analysis/           levels, indicators, signal, sizing, forecast
    ├── engine/             Runner per market, and the registry
    ├── api/                HTTP routes
    └── web/                index.html, settings.html
```

| Folder | Rule |
|---|---|
| `analysis/` | Pure calculations. No network, no files |
| `data/` | The only place that talks to a price source |
| `engine/` | Threads and state |
| `api/` | Thin routes, no logic |
| `core/` | Depends on nothing else in the package |

---

## API

The pages use these JSON endpoints; you can call them too.

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Dashboard page |
| GET | `/settings` | Settings page |
| GET | `/api/markets` | All markets with running state |
| POST | `/api/markets/{key}/start` | Start analysing a market |
| POST | `/api/markets/{key}/stop` | Stop it |
| GET | `/api/state?key=nifty` | Latest snapshot: price, levels, signal, forecast, sizing |
| GET | `/api/candles?key=nifty&tf=5m` | Candles for a timeframe |
| GET | `/api/settings` | Current settings |
| POST | `/api/settings` | Change settings (partial update); returns 422 with a message if invalid |
| POST | `/api/instruments` | Add a market |
| DELETE | `/api/instruments/{key}` | Remove an added market |
| POST | `/api/providers/{pid}/check` | Test a data source |

Interactive docs are at <http://127.0.0.1:8000/docs>.

---

## Configuration

Two layers: built-in defaults in code, and your edits in a file.

| Where | What | When to change |
|---|---|---|
| `src/fno_desk/core/config.py` | Default capital (₹10,000), risk (1%), daily loss (2%), built-in markets with lot size and strike step, auto-start list, host and port | Rarely; to change a default for everyone |
| `data/settings.json` | Everything you edit on the page | Normally through the page. Delete the file to reset to defaults |

To use another port, change `PORT` in `config.py`, and the URL in `start.bat`.

---

## Backtest tool

Replays the signal rules over recent history.

```powershell
python tools/backtest.py nifty 40
```

The arguments are the market key and the number of days. It enters at the next bar's open after a Buy, exits at the stop, a 2R target or 15:20, and reports win rate, average win and loss, expectancy and total in R.

> It ignores brokerage, taxes, slippage and option pricing, and it covers only the days Yahoo provides (about 60 for 5-minute data). It checks that the rules behave sensibly; it does not forecast profit.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Browser shows "can't connect" | The server is not running. Run `start.bat` again |
| `Python was not found` | Install Python 3.10+ from python.org and tick **Add python.exe to PATH** |
| Port 8000 already in use | Run `stop.bat`, or change `PORT` in `config.py` |
| Chart says no data | The source returned nothing. Check your connection; the dashboard retries on its own |
| 5s / 15s / 30s chart is empty | Market is closed, or the market was started recently. Wait a minute or two while open |
| Always "Wait" | Indicators genuinely disagree. Open the Signal card to see each vote |
| "Watch" but never "Buy" | The trigger level has not been closed beyond. The card names it |
| Prices look a minute old | Yahoo is delayed. A broker feed would fix this; see Settings |
| A saved value was rejected | The message under the field gives the allowed range |
| Reset everything | Stop the server, delete `data/settings.json`, start again |

---

## Limitations

| Limit | Effect |
|---|---|
| Data is delayed (about a minute) | Not suitable for scalping. Sub-minute candles are sampled, not real ticks |
| Option premiums are estimated | Real prices differ. Use your broker's option chain |
| No order placement | By design |
| No holiday calendar | Expiry dates follow weekday rules |
| Forecast edge is small | Held-out accuracy around 55–57% |
| Backtest ignores costs | Real results will be lower |
| Local only | The server listens on this computer only |

Options trading can lose money quickly. Size every trade so that the loss at the stop is an amount you can accept.
