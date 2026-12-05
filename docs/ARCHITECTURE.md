# Architecture

How NIFTY Desk is built, and how data moves through it. All diagrams are [Mermaid](https://mermaid.js.org/) and render on GitHub, in VS Code (with a Mermaid extension) and in most Markdown viewers.

**Contents**

1. [System context](#1-system-context)
2. [Package layout](#2-package-layout)
3. [Runtime components](#3-runtime-components)
4. [One analysis cycle](#4-one-analysis-cycle)
5. [Editing a setting](#5-editing-a-setting)
6. [Candle timeframes](#6-candle-timeframes)
7. [Signal decision logic](#7-signal-decision-logic)
8. [Market lifecycle](#8-market-lifecycle)
9. [Data model](#9-data-model)
10. [Adding a data provider](#10-adding-a-data-provider)
11. [Launcher flow](#11-launcher-flow)
12. [Design decisions](#12-design-decisions)

---

## 1. System context

Everything runs on your own computer. The only outside dependencies are Yahoo Finance (prices) and Google Fonts (the typeface).

```mermaid
flowchart LR
    user(["Trader<br/>(browser)"])
    subgraph pc["Your computer"]
        direction TB
        app["NIFTY Desk<br/>FastAPI server + engine<br/>127.0.0.1:8000"]
        store[("data/settings.json")]
    end
    yahoo[["Yahoo Finance<br/>delayed prices"]]
    fonts[["Google Fonts<br/>Google Sans"]]
    broker[["Broker API<br/>(not connected)"]]

    user -->|"HTTP: pages + JSON"| app
    app -->|"read / write"| store
    app -->|"HTTPS: bars, quotes"| yahoo
    user -->|"HTTPS: font files"| fonts
    app -. "future provider" .-> broker
```

---

## 2. Package layout

Code lives in `src/fno_desk/`, grouped by responsibility. Arrows show allowed imports: a package may import only the ones it points to, so `analysis` never touches the network and `core` depends on nothing.

```mermaid
flowchart TD
    run["run.py<br/>entry point"] --> app
    subgraph pkg["src/fno_desk"]
        app["app.py<br/>builds the FastAPI app"]
        api["api/<br/>HTTP routes"]
        engine["engine/<br/>runner + registry"]
        analysis["analysis/<br/>levels, indicators, signal,<br/>sizing, forecast"]
        data["data/<br/>providers + feed"]
        core["core/<br/>config, settings, clock, paths"]
        web["web/<br/>index.html, settings.html"]
    end
    app --> api
    api --> engine
    api --> data
    api --> core
    api -. "serves" .-> web
    engine --> analysis
    engine --> data
    engine --> core
    analysis --> core
    data --> core
    tools["tools/backtest.py"] --> analysis
    tools --> data
```

| Folder | Responsibility | Touches network or disk? |
|---|---|---|
| `core/` | Built-in markets and defaults, user settings and validation, IST clock, file paths | Disk only (`data/settings.json`) |
| `data/` | Provider classes (Yahoo today) and the feed that assembles a cycle's data | Network |
| `analysis/` | Pivots, RSI/ATR, signal scoring, option sizing, forecast model | No |
| `engine/` | One `Runner` per market (threads, snapshot, candles) and the registry that holds them | Through `data/` |
| `api/` | HTTP routes only; no business logic | No |
| `web/` | The two pages, plain HTML/CSS/JS, no build step | n/a |
| `tools/` | Offline helpers such as the backtest | Through `data/` |

---

## 3. Runtime components

What is running while the dashboard is open. Each started market gets two threads of its own.

```mermaid
flowchart TB
    subgraph browser["Browser"]
        dash["Dashboard page<br/>polls /api/state every 10 s<br/>polls /api/candles by timeframe"]
        sett["Settings page"]
    end

    subgraph server["Server process"]
        routes["api/routes.py"]
        reg["engine/registry.py<br/>market key to Runner"]
        subgraph runner["Runner per market"]
            loop["Analysis thread<br/>fetch, analyse, publish"]
            tick["Tick thread<br/>samples live price"]
            snap[("Snapshot<br/>latest result")]
            ticks[("Tick buffer<br/>30 000 samples")]
            model[("Forecast model<br/>retrained every 30 min")]
        end
        feed["data/feed.py"]
        prov["Active provider"]
        cfg["core/settings.py"]
    end

    yahoo[["Yahoo Finance"]]

    dash --> routes
    sett --> routes
    routes --> reg
    routes --> cfg
    reg --> runner
    loop --> feed
    tick --> prov
    feed --> prov
    prov --> yahoo
    loop --> snap
    loop --> model
    tick --> ticks
    routes -->|"read"| snap
    routes -->|"read"| ticks
    loop -->|"reads settings each cycle"| cfg
```

Two locks keep this safe:

| Lock | Protects | Why it exists |
|---|---|---|
| `lock` | The published snapshot | The page can read while a new one is being swapped in |
| `build_lock` | The analysis run itself | A settings edit and a scheduled cycle never rebuild at the same moment |

---

## 4. One analysis cycle

The loop in `engine/runner.py`. It repeats every 30 seconds while the market is open and every 5 minutes while closed (both editable on the Settings page).

```mermaid
sequenceDiagram
    autonumber
    participant L as Analysis thread
    participant F as data/feed
    participant P as Provider (Yahoo)
    participant A as analysis/*
    participant S as Snapshot

    loop every poll interval
        L->>F: fetch_all(symbol, confirm, VIX)
        F->>P: history 5m (market, confirmation, VIX)
        F->>P: history 1d, then rebuild recent days from 5m
        P-->>F: bars (cached 20 s, daily cached 15 min)
        F-->>L: main, confirm, vix, daily
        L->>A: pivots(daily)
        L->>A: train_model or refresh probability
        A-->>L: forecast (P up, cone, ranges)
        L->>A: build_signal(bars, levels, P up)
        A-->>L: score, lean, state, plan
        L->>A: size_trade(price, VIX, stop, your inputs)
        A-->>L: premiums, cost, loss, max lots
        L->>S: publish snapshot
    end
    Note over L,P: On failure the loop keeps the last good data<br/>and retries after 30 s, 60 s, 120 s, up to 5 min
```

---

## 5. Editing a setting

Changing capital, risk, lots or stop does **not** re-download anything. The server re-runs the analysis on the data it already holds.

```mermaid
sequenceDiagram
    autonumber
    actor U as You
    participant UI as Dashboard page
    participant API as POST /api/settings
    participant S as core/settings
    participant R as Runners (all started)

    U->>UI: type a new value
    UI->>UI: validate in the browser
    Note right of UI: invalid values are outlined red<br/>and never sent
    UI->>UI: wait 450 ms after the last keystroke
    UI->>API: patch (changed fields)
    API->>S: update(patch)
    S->>S: validate every field, enforce limits
    alt valid
        S->>S: write data/settings.json
        API->>R: recompute() on each started market
        R->>R: rebuild snapshot from cached data
        API-->>UI: 200 new settings
        UI->>UI: show Saved, refresh the page data
    else invalid
        S-->>API: ValueError
        API-->>UI: 422 with a plain message
    end
```

---

## 6. Candle timeframes

Minute candles come straight from the data source. The three sub-minute timeframes cannot, because Yahoo does not publish them, so the engine builds them from its own price samples.

```mermaid
flowchart TD
    req["GET /api/candles?tf=..."] --> q{"Timeframe?"}
    q -->|"1m"| m1["1-minute bars from the provider"]
    q -->|"2m, 3m, 5m"| agg["Resample 1-minute bars<br/>anchored at 09:15"]
    q -->|"5s, 15s, 30s"| sub{"Market open and<br/>samples collected?"}
    sub -->|"yes"| build["Group tick samples<br/>into open, high, low, close"]
    sub -->|"no"| empty["Empty result with an explanation"]
    m1 --> out["JSON candles"]
    agg --> out
    build --> out
    empty --> out
    out --> chart["Chart: green if close is above open,<br/>red if below"]
```

| Timeframe | Source | Refresh in the page | Notes |
|---|---|---|---|
| 5s, 15s, 30s | Price samples taken every few seconds (default 3 s) | 3 s, 5 s, 8 s | Only exist while the market is open and the market is started. Yahoo updates about once a minute, so some candles are flat |
| 1m, 2m, 3m | 1-minute bars, resampled | 15 s, 20 s, 20 s | Today's session |
| 5m | 1-minute bars, resampled | 30 s | Also shows the 60-minute forecast cone |

---

## 7. Signal decision logic

The signal is a score first, then a trigger. Reading the score tells you *which way to lean*; the trigger tells you *when*.

```mermaid
flowchart TD
    start(["New data"]) --> votes["Each indicator votes +1, 0 or -1<br/>trend, price vs EMA, pivot, day move,<br/>confirmation index, RSI, opening range, forecast"]
    votes --> score["score = sum of votes"]
    score --> lean{"Score"}
    lean -->|"3 or more"| bull["Lean bullish<br/>direction = CE"]
    lean -->|"-3 or less"| bear["Lean bearish<br/>direction = PE"]
    lean -->|"between"| wait(["WAIT<br/>no clear direction"])

    bull --> trig
    bear --> trig
    trig{"Has a 5-minute candle closed<br/>beyond the trigger level?<br/>R1 or opening-range high (CE)<br/>S1 or opening-range low (PE)"}
    trig -->|"no"| w1(["WATCH<br/>shows the exact level to wait for"])
    trig -->|"yes"| ext{"Move already extended?<br/>more than 1.5 stops past the level"}
    ext -->|"yes"| w2(["WATCH<br/>wait for a retest"])
    ext -->|"no"| gates{"Market open,<br/>09:30 to 15:15,<br/>confirmation index not against?"}
    gates -->|"any fails"| w3(["WATCH<br/>shows which gate failed"])
    gates -->|"all pass"| enter(["ENTER: Buy PE or Buy CE<br/>with entry, stop, T1, T2, T3"])
```

| State | Shown as | Meaning |
|---|---|---|
| `PE`, `CE` | **Buy PE**, **Buy CE** | Every condition is met right now |
| `WATCH_PE`, `WATCH_CE` | **Watch PE**, **Watch CE** | A clear lean, but a named condition is still missing. The card says which one |
| `WAIT` | **Wait** | Indicators disagree. No direction |

The rules are in [`analysis/signal.py`](../src/fno_desk/analysis/signal.py). They are deliberately simple and visible; every vote is listed on the Signal card with its reason.

---

## 8. Market lifecycle

Each market is independent. Starting one never affects another.

```mermaid
stateDiagram-v2
    [*] --> Stopped
    Stopped --> Starting: switch on / POST start
    Starting --> Running: first fetch and model training done
    Starting --> Error: no data from the source
    Running --> Running: every poll interval
    Running --> Error: fetch fails
    Error --> Running: retry succeeds, keeps last good data meanwhile
    Running --> Stopped: switch off / POST stop
    Error --> Stopped: switch off
    Stopped --> [*]
```

---

## 9. Data model

What is stored and what the engine publishes.

```mermaid
erDiagram
    SETTINGS ||--o{ MARKET_SETTING : "per market"
    SETTINGS ||--o{ CUSTOM_MARKET : "you added"
    SETTINGS {
        string dashboard_name
        string provider
        number capital
        number risk_pct
        number daily_loss_pct
        int poll_open
        int poll_closed
        int tick_seconds
    }
    MARKET_SETTING {
        string market_key
        int lot_size
        int lots
        number stop_pts
    }
    CUSTOM_MARKET {
        string key
        string name
        string symbol
        int lot
        number step
        string confirm
    }
    SNAPSHOT ||--|| SIGNAL : contains
    SNAPSHOT ||--|| FORECAST : contains
    SNAPSHOT ||--o| SIZING : "if options exist"
    SNAPSHOT ||--|| LEVELS : contains
    SNAPSHOT {
        string market
        number price
        bool market_open
        number vix
    }
    SIGNAL {
        string side
        int score
        string lean
        list components
        object plan
    }
    FORECAST {
        number p_up
        string bias
        list cone
        object next_day
    }
    SIZING {
        list rows
        int best_max_lots
        bool tradable
    }
    LEVELS {
        number R2
        number R1
        number PIVOT
        number S1
        number S2
    }
```

`SETTINGS`, `MARKET_SETTING` and `CUSTOM_MARKET` live in `data/settings.json`. The `SNAPSHOT` family exists only in memory and is rebuilt every cycle.

---

## 10. Adding a data provider

Providers are plain classes. The rest of the app only calls the members below, so a new source needs no changes elsewhere.

```mermaid
classDiagram
    class Provider {
        <<contract>>
        +id str
        +name str
        +needs_key bool
        +capabilities list
        +history(symbol, period, interval, ttl) DataFrame
        +last_price(symbol) tuple
        +check(symbol) dict
    }
    class YahooProvider {
        +history()
        +last_price()
        +check()
        -cache
    }
    class GrowwProvider {
        <<planned>>
    }
    class KiteProvider {
        <<planned>>
    }
    Provider <|.. YahooProvider
    Provider <|.. GrowwProvider
    Provider <|.. KiteProvider
    class feed {
        +fetch_all()
        +minute_bars()
    }
    feed --> Provider : uses the active one
```

Steps:

1. Create a class with the members shown, in `src/fno_desk/data/providers.py` or a new file.
2. Add an instance to `PROVIDERS`.
3. It appears on the Settings page, where **Use this** switches to it.

`history()` must return a DataFrame indexed by IST timestamps with `Open`, `High`, `Low`, `Close`, `Volume` columns.

---

## 11. Launcher flow

What `start.bat` does when you double-click it.

```mermaid
flowchart TD
    dbl(["Double-click start.bat"]) --> run{"Already running<br/>on port 8000?"}
    run -->|"yes"| open1["Open the browser<br/>and exit"]
    run -->|"no"| py{"Python found?"}
    py -->|"no"| msg["Explain where to get Python<br/>and stop"]
    py -->|"yes"| deps{"Packages installed?"}
    deps -->|"no"| pip["pip install -r requirements.txt"]
    deps -->|"yes"| go
    pip --> go["Start python run.py"]
    go --> wait["Background: wait until the server answers"]
    wait --> open2["Open the browser"]
    go --> serve(["Server runs in this window<br/>close it to stop"])
```

---

## 12. Design decisions

| Decision | Why |
|---|---|
| **Everything local** | No account, no keys, no data leaves your machine except price requests |
| **Pure `analysis/` package** | No network or files inside it, so it is easy to test and the backtest reuses it unchanged |
| **Settings validated on the server** | The page checks too, but a hand-made request can never store a bad value |
| **Recompute from cache on edits** | Typing a new lot size feels instant and never triggers extra downloads |
| **One thread pair per market** | A slow or failing market cannot stall the others |
| **Stale data over no data** | If Yahoo fails, the last good bars keep the dashboard usable and the error is shown |
| **Median-based ATR** | Yahoo index data sometimes has a single spike bar (for example a closing-auction print) that would inflate a plain average and widen every stop |
| **Forecast shrunk toward 50%** | The model has a small edge at best. Showing its raw output would overstate it |
| **Plain HTML/JS front end** | No build step, nothing to install, one file per page |
| **Provider contract** | Moving from Yahoo to a broker feed should be one new class, not a rewrite |

### Known limits

| Limit | Effect |
|---|---|
| Yahoo is delayed (about a minute) | Sub-minute candles are sampled, not true ticks |
| No holiday calendar | Expiry dates use weekday rules; a holiday shows as closed only once the feed goes stale |
| Premiums are Black-Scholes estimates | Real premiums, spreads and skew differ. Check the Groww option chain |
| In-memory tick buffer | Sub-minute history is lost when the server restarts |
