"""Measures of price and volume. Every table has one row a day and one column a share, and looks only backwards."""
import numpy as np


def quiet(function):
    def inner(*args, **kw):
        with np.errstate(all="ignore"):
            return function(*args, **kw)
    inner.__doc__ = function.__doc__
    return inner


def fill(table):
    """Carry the last price over days without trading. Before the first price it stays empty."""
    rows = np.where(np.isnan(table), 0, np.arange(len(table))[:, None])
    np.maximum.accumulate(rows, axis=0, out=rows)
    return np.take_along_axis(table, rows, axis=0)


def shift(table, days=1):
    out = np.full_like(table, np.nan, dtype=float)
    if days < len(table):
        out[days:] = table[:-days] if days else table
    return out


@quiet
def mean(table, days):
    """Moving average. Empty until there are enough days."""
    bad = np.isnan(table)
    total = np.cumsum(np.where(bad, 0, table), axis=0)
    gaps = np.cumsum(bad, axis=0)
    total[days:], gaps[days:] = total[days:] - total[:-days], gaps[days:] - gaps[:-days]
    out = total / days
    out[gaps > 0] = np.nan
    out[:days - 1] = np.nan
    return out


def spread(table, days):
    """Standard deviation over the last days."""
    with np.errstate(all="ignore"):
        return np.sqrt(np.maximum(mean(table ** 2, days) - mean(table, days) ** 2, 0))


def highest(table, days):
    """Highest value of the last days, today included."""
    out = np.full_like(table, np.nan)
    if len(table) >= days:
        view = np.lib.stride_tricks.sliding_window_view(table, days, axis=0)
        out[days - 1:] = view.max(axis=-1)
    return out


def wilder(table, days):
    """Wilder's smoothing, which RSI, ADX and ATR use."""
    out = np.full_like(table, np.nan)
    start = mean(table, days)
    for t in range(days - 1, len(table)):
        going = (out[t - 1] * (days - 1) + table[t]) / days if t else start[t]
        out[t] = np.where(np.isnan(going), start[t], going)
    return out


@quiet
def rsi(close, days=14):
    change = close - shift(close)
    up, down = wilder(np.maximum(change, 0), days), wilder(np.maximum(-change, 0), days)
    return np.where(up + down > 0, 100 * up / (up + down), np.where(np.isnan(up), np.nan, 50))


@quiet
def true_range(high, low, close):
    before = shift(close)
    return np.maximum(high - low, np.maximum(abs(high - before), abs(low - before)))


@quiet
def adx(high, low, close, days=14):
    """How strong the trend is (ADX), and its upward and downward parts."""
    up, down = high - shift(high), shift(low) - low
    plus = np.where(np.isnan(up), np.nan, np.where((up > down) & (up > 0), up, 0))
    minus = np.where(np.isnan(down), np.nan, np.where((down > up) & (down > 0), down, 0))
    size = wilder(true_range(high, low, close), days)
    plus, minus = 100 * wilder(plus, days) / size, 100 * wilder(minus, days) / size
    gap = np.where(plus + minus > 0, 100 * abs(plus - minus) / (plus + minus), np.where(np.isnan(plus), np.nan, 0))
    return wilder(gap, days), plus, minus


def rank(table):
    """Place among all shares on each day, from 0 (lowest) to 100 (highest)."""
    out = np.full(table.shape, np.nan)
    order = np.argsort(np.where(np.isnan(table), np.inf, table), axis=1, kind="stable")
    count = (~np.isnan(table)).sum(axis=1, keepdims=True)
    places = np.broadcast_to(np.arange(table.shape[1], dtype=float), table.shape)
    with np.errstate(all="ignore"):
        np.put_along_axis(out, order, 100 * places / np.maximum(count - 1, 1), axis=1)
    out[np.isnan(table)] = np.nan
    return out


@quiet
def seasons(days, close, sectors):
    """How a share's sector usually did, against all shares, in the month ahead. Uses finished earlier years only.

    Few years are weak evidence, so the figure is pulled towards zero."""
    stamps = np.array(days, dtype="datetime64[D]")
    month = stamps.astype("datetime64[M]").astype(int)
    ends = np.flatnonzero(np.append(month[1:] != month[:-1], True))
    closes = close[ends]
    moves = np.vstack([np.full((1, close.shape[1]), np.nan), closes[1:] / closes[:-1] - 1])
    moves -= np.nanmean(np.where(np.isnan(moves).all(axis=1, keepdims=True), 0, moves), axis=1, keepdims=True)
    groups = {s: np.array([x == s for x in sectors]) for s in set(sectors)}
    out = np.zeros_like(close)
    first = {m: int(np.searchsorted(month, m)) for m in np.unique(month)}
    for m, start in first.items():
        stop = int(np.searchsorted(month, m, side="right"))
        # On the 16th or later, the month that matters is the next one.
        for part, ahead in ((stamps[start:stop].astype(object), m),):
            late = np.array([d.day > 15 for d in part])
            for rows, target in ((start + np.flatnonzero(~late), ahead), (start + np.flatnonzero(late), ahead + 1)):
                if not len(rows):
                    continue
                past = moves[(month[ends] % 12 == target % 12) & (month[ends] < m)]
                for where in groups.values():
                    block = past[:, where]
                    years = np.nanmean(block, axis=1) if block.size else np.array([])
                    years = years[~np.isnan(years)]
                    if len(years) >= 3:
                        out[np.ix_(rows, np.flatnonzero(where))] = years.sum() / (len(years) + 6)
    return out
