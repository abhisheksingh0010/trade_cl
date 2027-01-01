"""Heavy buying and selling, and the range in which a price may end up. Ranges are checked against the past."""
import numpy as np

from . import indicators as ind

KINDS = {1: "heavy buying", -1: "heavy selling", 0: "normal"}
LEVELS = (10, 25, 50, 75, 90)


def rushes(m):
    """Days of unusual volume with a clear direction: 1 buying, -1 selling, 0 neither."""
    with np.errstate(all="ignore"):
        size = m.high - m.low
        place = np.where(size > 0, (m.close - m.low) / size, 0.5)
        move = m.change * 100 / ind.shift(m.move)
        busy = m.volume_ratio >= 1.8
        return np.where(busy & (move >= 0.7) & (place >= 0.6), 1, np.where(busy & (move <= -0.7) & (place <= 0.4), -1, 0))


def pressure(m, days=10):
    """Rush days of the last two weeks, buying less selling, as one sign for each day and share."""
    marks = np.cumsum(rushes(m), axis=0).astype(float)
    total = marks.copy()
    total[days:] -= marks[:-days]
    return np.sign(total).astype(int)


def name_of(kind, near, above):
    """What the selling or buying probably is, in words."""
    if kind > 0:
        return "Heavy buying near the high" if near >= 90 else "Heavy buying after a fall" if near < 75 else "Heavy buying"
    if kind < 0:
        return "Profit booking" if above and near >= 80 else "Loss booking" if not above else "Heavy selling"
    return "Normal"


class Ranges:
    """Where prices ended up after similar days, in usual daily moves. Learnt from the past of all shares."""

    def __init__(self, m, horizon=20, until=None):
        self.horizon = horizon
        until = len(m.close) if until is None else until
        state, above = pressure(m), m.close > m.ma200
        with np.errstate(all="ignore"):
            ahead = np.log(m.close[horizon:until] / m.close[:until - horizon]) * 100
            size = ahead / (m.move[:until - horizon] * np.sqrt(horizon))
        known = ~np.isnan(size) & ~np.isnan(m.ma200[:until - horizon])
        self.table, everything = {}, np.percentile(size[known], LEVELS)
        for kind in KINDS:
            for up in (True, False):
                some = size[known & (state[:until - horizon] == kind) & (above[:until - horizon] == up)]
                part = len(some) / (len(some) + 3000)  # few cases are weak evidence
                levels = part * (np.percentile(some, LEVELS) if len(some) else 0) + (1 - part) * everything
                # The middle is pulled towards "no change": direction is much harder to know than width.
                self.table[kind, up] = levels - 0.5 * levels[2]

    def of(self, price, move, kind, above):
        """Prices at the five levels, lowest first."""
        return [float(price * np.exp(z * move * np.sqrt(self.horizon) / 100)) for z in self.table[int(kind), bool(above)]]


def exam(m, horizon=20, recent=500):
    """Learn from the older days only, then see how often recent prices ended inside the range."""
    cut = len(m.close) - recent - horizon
    ranges, state, above = Ranges(m, horizon, cut), pressure(m), m.close > m.ma200
    inside = middle = right = total = 0
    for t in range(cut, len(m.close) - horizon, 5):
        use = ~np.isnan(m.ma200[t]) & ~np.isnan(m.move[t])
        for i in np.flatnonzero(use):
            low, a, mid, b, high = ranges.of(m.close[t, i], m.move[t, i], state[t, i], above[t, i])
            end = m.close[t + horizon, i]
            total += 1
            inside += low <= end <= high
            middle += a <= end <= b
            right += (end > m.close[t, i]) == (mid > m.close[t, i])
    return {"cases": int(total), "inside": 100 * inside / total, "middle": 100 * middle / total,
            "direction": 100 * right / total, "horizon": horizon}


def after_rushes(m, horizon=20):
    """What followed rush days, against all shares in the same weeks. Tells whether a rush means anything."""
    marks = rushes(m)
    out = {}
    with np.errstate(all="ignore"):
        ahead = m.close[horizon:] / m.close[:-horizon] - 1
        usual = np.nanmean(np.where(np.isnan(ahead).all(axis=1, keepdims=True), 0, ahead), axis=1, keepdims=True)
        extra = (ahead - usual) * 100
    for kind in (1, -1):
        some = extra[(marks[:-horizon] == kind) & ~np.isnan(extra)]
        out[KINDS[kind]] = {"cases": len(some), "better": float((some > 0).mean() * 100) if len(some) else 0.0,
                            "average": float(some.mean()) if len(some) else 0.0}
    return out
