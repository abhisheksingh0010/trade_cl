"""The trading rules. They find trades and limit the risk; an AI can only turn a trade down."""
import warnings

import numpy as np

from . import indicators as ind

# Each setting: start value, the values that a fresh analysis may try, and what it means.
SETTINGS = {
    "rs_min": (85, (60, 70, 75, 80, 85, 90), "Relative strength: the share must beat this percentage of all shares"),
    "adx_min": (15, (0, 15, 20, 25), "ADX: how strong the trend must be"),
    "rsi_min": (45, (0, 40, 45, 50, 55), "RSI: lowest value to buy"),
    "rsi_max": (80, (70, 75, 80, 100), "RSI: highest value to buy, so as not to chase"),
    "near_high": (85, (70, 80, 85, 90, 95), "Price must be at least this percentage of its one-year high"),
    "stop_atr": (4.0, (2.5, 3.0, 4.0, 5.0, 6.0), "First stop-loss, in usual daily moves (ATR) below the price"),
    "trail_atr": (6.0, (4.0, 5.0, 6.0, 7.0, 8.0), "The stop-loss follows this many daily moves below the highest close"),
    "target_r": (0.0, (0.0, 3.0, 4.0, 6.0), "Target, in times the risk. 0 lets the winner run until the stop-loss"),
    "rs_keep": (40, (0, 30, 40, 50, 60), "Sell when relative strength falls below this, checked each week"),
    "max_days": (120, (60, 120, 250), "Sell after this many days if the trade has not earned its risk"),
    "max_vol": (4.5, (3.0, 3.5, 4.0, 4.5, 6.0), "Leave out shares whose usual daily move is above this percentage"),
    "w_flow": (1.0, (0.0, 0.5, 1.0, 2.0), "Weight of heavy buying in the ranking"),
    "w_calm": (0.5, (0.0, 0.5, 1.0, 2.0), "Weight of calm, steady shares in the ranking"),
    "w_season": (0.5, (0.0, 0.5, 1.0), "Weight of the time of year in the ranking"),
    "breadth": (30, (0, 30, 40, 50), "Buy only if this percentage of shares is above its 200-day average"),
}
START = {name: value[0] for name, value in SETTINGS.items()}

# Limits on risk. A fresh analysis and an AI can never loosen these.
RISK = {"risk_percent": 0.5, "most_trades": 15, "most_in_one": 10.0, "most_in_sector": 3, "gap_percent": 2.0}


def checked(settings):
    """Settings that are known and within their limits."""
    good = dict(START)
    for name, value in (settings or {}).items():
        if name in SETTINGS and isinstance(value, (int, float)) and not isinstance(value, bool):
            choices = SETTINGS[name][1]
            good[name] = type(START[name])(min(max(value, min(choices)), max(choices)))
    return good


class Measures:
    """Everything the rules look at, worked out once for a panel of prices."""

    def __init__(self, panel):
        self.panel = panel
        self.least_turnover = 5  # crore rupees a day
        self.basics = np.full(len(panel.symbols), np.nan)  # health of each company today, 0 to 100
        with warnings.catch_warnings(), np.errstate(all="ignore"):
            warnings.simplefilter("ignore", RuntimeWarning)
            self.work(panel)

    def work(self, panel):
        self.traded = ~np.isnan(panel.close)
        close = self.close = ind.fill(panel.close)
        pad = lambda table: np.where(np.isnan(table), close, table)
        self.open, self.high, self.low = pad(panel.open), pad(panel.high), pad(panel.low)
        volume = self.volume = np.where(np.isnan(close), np.nan, np.nan_to_num(panel.volume))
        self.ma20, self.ma50, self.ma200 = (ind.mean(close, n) for n in (20, 50, 200))
        self.rsi = ind.rsi(close)
        self.adx, self.up, self.down = ind.adx(self.high, self.low, close)
        self.atr = ind.wilder(ind.true_range(self.high, self.low, close), 14)
        self.move = 100 * self.atr / close
        # Relative strength: three, six and twelve months, the last weeks left out of the longest.
        gain = lambda days, skip=0: ind.shift(close, skip) / ind.shift(close, days) - 1
        parts = [ind.rank(gain(63)), ind.rank(gain(126)), ind.rank(gain(252, 21))]
        known = [np.where(np.isnan(p), parts[0], p) for p in parts]
        self.rs = ind.rank(0.4 * known[0] + 0.3 * known[1] + 0.3 * known[2])
        self.high_year = ind.highest(close, 252)
        self.near = 100 * close / self.high_year
        self.deepest = -ind.highest(-100 * close / ind.highest(close, 126), 126) - 100  # worst fall from a high, lately, in percent
        # Money flow: volume on rising days against falling days, and today's volume against the usual.
        change = close / ind.shift(close) - 1
        self.change = change
        # A jump of a quarter that no split explains: no new trade until it is three months old.
        jump = np.nan_to_num(abs(change)) > 0.25
        self.clean = ind.highest(jump.astype(float), 63) < 1
        usual = ind.mean(volume, 50)
        self.volume_ratio = volume / ind.shift(usual)
        side = np.sign(change) * volume
        self.flow = ind.mean(side, 20) / ind.mean(volume, 20)
        self.flow_rank, self.calm_rank = ind.rank(self.flow), 100 - ind.rank(self.move)
        self.season = ind.seasons(panel.days, close, panel.sectors)
        self.season_rank = ind.rank(np.where(np.isnan(close), np.nan, self.season))
        self.turnover = ind.mean(close * volume, 50) / 1e7  # crore rupees a day
        above = np.where(np.isnan(self.ma200), np.nan, close > self.ma200)
        self.breadth = np.nan_to_num(100 * np.nanmean(above, axis=1), nan=50)
        index = panel.index[:, None]
        self.index_ma200, self.index_ma50 = ind.mean(index, 200)[:, 0], ind.mean(index, 50)[:, 0]
        vix = panel.world.get("^INDIAVIX")
        self.vix = vix if vix is not None else np.full(len(index), np.nan)
        usual_fear = ind.shift(ind.mean(self.vix[:, None], 63))[:, 0]
        self.spike = (self.vix > 1.4 * usual_fear) & (self.vix > 18)


def mood(m, settings, t=None):
    """How much risk the market allows on each day: 1 full, 0.5 half, 0 no new trades."""
    with np.errstate(all="ignore"):
        rising = m.panel.index > m.index_ma200
        broad = m.breadth >= settings["breadth"]
        allowed = np.where(rising & broad, 1.0, np.where(rising | broad, 0.5, 0.0))
        allowed = np.where((np.nan_to_num(m.vix) > 28) | m.spike, np.minimum(allowed, 0.5), allowed)  # fear is high or jumps up
    return allowed if t is None else float(allowed[t])


def signals(m, settings):
    """(which shares may be bought after each day, how good each one is)."""
    s = settings
    with np.errstate(all="ignore"):
        fit = (m.traded & (m.close > m.ma50) & (m.ma50 > m.ma200) & (m.rs >= s["rs_min"]) & (m.adx >= s["adx_min"])
               & (m.up > m.down) & (m.rsi >= s["rsi_min"]) & (m.rsi <= s["rsi_max"]) & (m.near >= s["near_high"])
               & (m.move <= s["max_vol"]) & (m.turnover >= m.least_turnover) & (abs(m.change) < 0.12) & m.clean)
        weight = 2 + s["w_flow"] + s["w_calm"] + s["w_season"]
        score = (2 * m.rs + s["w_flow"] * np.nan_to_num(m.flow_rank) + s["w_calm"] * np.nan_to_num(m.calm_rank)
                 + s["w_season"] * np.nan_to_num(m.season_rank)) / weight
    return fit, score


def plan(close, atr, settings):
    """Stop-loss and target for a buy near this price. Target 0 means there is none."""
    stop = close - settings["stop_atr"] * atr
    return stop, close + settings["target_r"] * (close - stop) if settings["target_r"] else 0.0


def shares_to_buy(equity, cash, price, stop, risk_percent, most_in_one):
    """So many shares that hitting the stop-loss costs the chosen part of the money, and no more."""
    if not (price > stop > 0) or equity <= 0:
        return 0
    return max(0, int(min(equity * risk_percent / 100 / (price - stop), equity * most_in_one / 100 / price, cash / price)))


def next_stop(stop, highest_close, atr, settings):
    """The stop-loss only ever moves up."""
    return max(stop, highest_close - settings["trail_atr"] * atr)


def brake(equity, best):
    """Trade smaller after losses: half the risk when 8% down from the best of six months, a quarter when 15% down."""
    fall = 1 - equity / best if best > 0 else 0
    return 0.25 if fall >= 0.15 else 0.5 if fall >= 0.08 else 1.0


def brake_of(curve):
    """The brake for a list of daily worths, as the practice money keeps it."""
    return brake(curve[-1], max(curve[-125:])) if curve else 1.0


def weekly(day):
    """Is this the day of the week to look for lost strength? Day 0 was a Thursday."""
    return int(day) % 7 == 0


# ---- the report of good and bad shares ---------------------------------------------------------------------------

# The four parts of the score, and how much each counts.
WEIGHTS = {"trend": 0.30, "risk": 0.30, "volume": 0.20, "basics": 0.20}


def report(m, t=-1):
    """A score from 0 to 100 for each share, in four parts. A part that is not known (NaN) does not count."""
    clip = lambda x: np.clip(np.nan_to_num(x, nan=50.0), 0, 100)
    with np.errstate(all="ignore"):
        order = (40.0 * (m.close[t] > m.ma200[t]) + 30.0 * (m.close[t] > m.ma50[t]) + 30.0 * (m.ma50[t] > m.ma200[t]))
        push = np.where(m.up[t] > m.down[t], 50 + m.adx[t], 50 - m.adx[t])
        speed = 100 - 2.2 * abs(m.rsi[t] - 62)
        small_falls = ind.rank(m.deepest[t][None, :])[0]
    now = t in (-1, len(m.close) - 1)  # only the results of today are known, so they never enter a look at the past
    parts = {"trend": 0.5 * clip(m.rs[t]) + 0.25 * order + 0.1 * clip(push) + 0.15 * clip(speed),
             "risk": 0.5 * clip(m.calm_rank[t]) + 0.5 * clip(small_falls), "volume": clip(m.flow_rank[t]),
             "basics": m.basics if now else np.full(len(m.basics), np.nan)}
    total = sum(w * np.nan_to_num(parts[k]) for k, w in WEIGHTS.items())
    return total / sum(w * ~np.isnan(parts[k]) for k, w in WEIGHTS.items()), parts


def health(r, lender):
    """A company's results as 0 to 100, or NaN if too little is known. Debt and cash say nothing about a bank."""
    if not r:
        return np.nan
    clip, rows = lambda x: min(max(x, 0), 100), []
    add = lambda value, weight, points: rows.append((weight, clip(points(value)))) if value is not None else None
    add(r["return_on_equity"], 30, lambda v: 4 * v)
    add(r["year_profit_growth"], 15, lambda v: 40 + 1.5 * v)
    add(r["quarter_profit_growth"], 10, lambda v: 40 + 1.5 * v)
    add(r["year_sales_growth"], 15, lambda v: 30 + 2.5 * v)
    if not lender:
        add(r["debt_to_equity"], 15, lambda v: 100 - 45 * v)
        add(r["cash_backs_profit"], 15, lambda v: 90 if v else 20)
    weight = sum(w for w, _ in rows)
    return sum(w * p for w, p in rows) / weight if weight >= 45 else np.nan


def verdict(score, below_average):
    return "good" if score >= 65 and not below_average else "bad" if score < 38 else "watch"
