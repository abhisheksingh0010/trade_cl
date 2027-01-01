"""A made-up market, so that the tests need no internet."""
import numpy as np

from trade import data


def panel(days=900, shares=24, seed=4):
    chance = np.random.default_rng(seed)
    first = (data.date(2022, 1, 3) - data.date(1970, 1, 1)).days
    dates = np.array([d for d in range(first, first + days * 2) if (d + 3) % 7 < 5][:days])
    whole = chance.normal(0.0004, 0.008, days)
    trend = np.repeat(chance.normal(0.0004, 0.0016, (days // 60 + 1, shares)), 60, axis=0)[:days]
    close = 300 * np.exp(np.cumsum(whole[:, None] + trend + chance.normal(0, 0.013, (days, shares)), axis=0))
    opened = np.vstack([close[:1], close[:-1]]) * np.exp(chance.normal(0, 0.004, (days, shares)))
    high = np.maximum(opened, close) * (1 + abs(chance.normal(0, 0.006, (days, shares))))
    low = np.minimum(opened, close) * (1 - abs(chance.normal(0, 0.006, (days, shares))))
    fields = {"open": opened, "high": high, "low": low, "close": close, "volume": np.exp(chance.normal(14.5, 0.5, (days, shares)))}
    index = 20000 * np.exp(np.cumsum(whole + 0.0002))
    return data.Panel(dates, [f"S{i}" for i in range(shares)], fields, [f"Sector {i % 6}" for i in range(shares)], index,
                      {"^INDIAVIX": np.full(days, 14.0)})
