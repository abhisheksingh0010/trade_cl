"""ETFs of NSE: one for each index or metal, the one that is traded most."""
import json

import numpy as np

from . import backtest, data, funds, rules

LEAST = 0.5  # crore rupees a day: below this an ETF is hard to sell at a fair price


def listed(refresh=False):
    """All ETFs: {symbol: {"name", "sector": what it follows, "isin", "sort"}}."""
    path = data.HOME / "etfs.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    try:
        rows = data.rows_of(data.fetch(f"{data.NSE}/content/equities/eq_etfseclist.csv").decode("utf-8-sig", "replace"))
        names = {r[4]: r[1] for r in funds.latest().values()}
        found = {r["Symbol"]: {"name": names.get(r["ISINNumber"]) or r["Underlying Asset"], "isin": r["ISINNumber"],
                               "sector": tidy(r["Underlying Key"]), "sort": r["ETF Underlying"].upper()} for r in rows}
        if len(found) < 100:
            raise data.DataProblem("NSE's list of ETFs is not complete.")
    except (data.DataProblem, KeyError):
        if path.exists():
            return json.loads(path.read_text())
        raise
    data.write(path, json.dumps(found).encode())
    return found


def tidy(words):
    words = " ".join(words.split())
    for old, new in (("NIFTY ", "Nifty "), ("GOLD", "Gold"), ("SILVER", "Silver"), ("GLOBAL INDICES", "Foreign shares"),
                     ("GSECS/GILT", "Government bonds"), ("Overnight ETFs and Liquid ETF", "Overnight money")):
        words = words.replace(old, new)
    return words


def chosen():
    path = data.HOME / "etf-chosen.json"
    return json.loads(path.read_text()) if path.exists() else []


def update(also=()):
    """New prices. Once a week all ETFs are compared, to find the most traded one of each kind."""
    path = data.HOME / "etf-chosen.json"
    everything = not path.exists() or data.time.time() - path.stat().st_mtime > 7 * 86400
    known = listed(everything)
    data.update_all([s for s in known if everything or s in chosen() or s in also])
    if everything:
        panel = data.load_panel({s: v for s, v in known.items() if data.price_file(s).exists()})
        best = {}
        for symbol, i in panel.place.items():
            close, volume = panel.close[-50:, i], panel.volume[-50:, i]
            traded = float(np.nansum(close * volume)) / 50 / 1e7
            days, kind = int((~np.isnan(panel.close[:, i])).sum()), known[symbol]["sector"]
            if traded >= LEAST and days >= 250 and kind != "Overnight money" and traded > best.get(kind.upper(), (0,))[0]:
                best[kind.upper()] = (traded, symbol)
        data.write(path, json.dumps(sorted(s for _, s in best.values())).encode())


def measures(also=()):
    known = listed()
    m = rules.Measures(data.load_panel({s: known[s] for s in [*chosen(), *also] if s in known and data.price_file(s).exists()}))
    m.least_turnover = LEAST
    return m


def premiums(m):
    """How much more, in percent, the market asked than the parts of each ETF were worth, on the same day."""
    worth = {r[4]: (r[2], r[3]) for r in funds.latest().values() if r[0] == "ETF"}
    days, known, out = {data.day_text(d): k for k, d in enumerate(m.panel.days[-10:])}, listed(), {}
    for symbol, i in m.panel.place.items():
        value, day = worth.get(known[symbol]["isin"], (0, ""))
        if value and day in days:
            price = float(m.panel.close[-10:][days[day], i])
            if 0.5 < price / value < 2:
                out[symbol] = round((price / value - 1) * 100, 2)
    return out


def proof(m, settings, limits, capital):
    """The same buying rules on ETFs, on old prices."""
    total, out = len(m.panel.days), []
    for words, start in (("All years", 252), ("Last two years", total - 500)):
        out.append({"name": words, "from": data.day_text(m.panel.days[start]),
                    "rules": backtest.summary(backtest.run(m, settings, start, total, limits, capital)),
                    "nifty": backtest.measure(m.panel.index[start:total]), "same": backtest.measure(backtest.same_shares(m, start, total))})
    return out


