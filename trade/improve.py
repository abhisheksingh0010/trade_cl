"""The fresh analysis: look for better rules, and let them replace the old ones only after an honest exam."""
import random

import numpy as np

from . import backtest, rules

EXAM_DAYS = 500  # about two years, which the search never sees


def worth(year, fall):
    """One figure for a set of rules. A deep fall costs more than a good year earns."""
    return year - 0.7 * fall


def slices(m, settings, edges):
    """Return a year and deepest fall between the edges, from one run."""
    curve = backtest.run(m, settings, edges[0], edges[-1], keep_trades=False)["curve"]
    return [backtest.measure(curve[a - edges[0]:b - edges[0]]) for a, b in zip(edges, edges[1:])]


def neighbour(settings, chance, changes):
    """The same rules with a few settings changed."""
    out = dict(settings)
    for name in chance.sample(sorted(out), changes):
        out[name] = chance.choice(rules.SETTINGS[name][1])
    return rules.checked(out)


def score(parts):
    """The usual year counts, and the worst one too, so that one lucky year cannot win."""
    values = [worth(p["year"], p["fall"]) for p in parts]
    return float(0.5 * np.mean(values) + 0.5 * np.min(values))


def search(m, current, ideas=(), tries=320, seed=1, tell=lambda done, total: None):
    """Compare many sets of rules on the older years, then examine the best one on the recent years."""
    chance, total = random.Random(seed), len(m.panel.days)
    last = total - EXAM_DAYS
    edges = [*range(last, 251, -248)][::-1]
    if len(edges) < 4:
        raise ValueError("Too few years of prices to look for better rules.")
    edges.append(total)
    sets, seen = [], set()
    for settings in [current, rules.START, *ideas]:
        sets.append(rules.checked(settings))
    while len(sets) < tries:
        sets.append(neighbour(chance.choice(sets[:3]), chance, chance.choice((2, 3, 4, 14))))
    rows = []
    for count, settings in enumerate(sets):
        key = tuple(sorted(settings.items()))
        if key not in seen:
            seen.add(key)
            rows.append((settings, slices(m, settings, edges)))
        if count % 8 == 0:
            tell(count, len(sets))
    now, older = rows[0], sorted(rows, key=lambda r: -score(r[1][:-1]))
    # The best single set is often luck. Take the one whose look-alikes are good as well.
    top = older[:max(5, len(older) // 20)]
    alike = lambda a, b: sum(a[k] == b[k] for k in a)
    best = max(top, key=lambda r: score(r[1][:-1]) + 0.3 * np.mean([alike(r[0], o[0]) for o in top]))
    return {"best": best[0], "best_old": score(best[1][:-1]), "now_old": score(now[1][:-1]),
            "best_exam": best[1][-1], "now_exam": now[1][-1], "tried": len(rows), "exam_start": int(last),
            "honest": walk(rows)}


def walk(rows):
    """Would this way of choosing have worked? Choose on the past of each year, then look at that year."""
    years = len(rows[0][1])
    got, plain = [], []
    for year in range(2, years):
        pick = max(rows, key=lambda r: score(r[1][:year]))
        got.append(pick[1][year]["year"])
        plain.append(float(np.median([r[1][year]["year"] for r in rows])))
    return {"chosen": float(np.mean(got)), "typical": float(np.mean(plain)), "years": len(got)}


def better(found, exams_before):
    """(is the new set good enough, why). Each exam on the same years makes luck more likely, so the bar rises."""
    new, old = found["best_exam"], found["now_exam"]
    need = 1 + 0.5 * exams_before
    gain = worth(new["year"], new["fall"]) - worth(old["year"], old["fall"])
    if found["best_old"] <= found["now_old"]:
        return False, "No other rules did better in the older years."
    if new["fall"] > old["fall"] + 2:
        return False, f"The new rules had a deeper fall in the exam ({new['fall']:.1f}% against {old['fall']:.1f}%)."
    if gain < need:
        return False, "The new rules did better in the older years, but not enough in the exam."
    return True, (f"In the exam the new rules made {new['year']:.1f}% a year with a fall of {new['fall']:.1f}%, against "
                  f"{old['year']:.1f}% and {old['fall']:.1f}% for the old ones.")
