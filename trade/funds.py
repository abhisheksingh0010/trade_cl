"""Mutual funds: official prices of AMFI for every month of ten years, and a score against funds of the same kind."""
import io
import json
import re
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import data

AMFI = "https://portal.amfiindia.com"
YEARS = 10
NOT_GROWTH = ("idcw", "dividend", "bonus", "payout", "reinvest", "segregated", "unclaimed", "income distribution")


# ---- loading -----------------------------------------------------------------------------------------------------

def direct_growth(name):
    """Only direct plans that keep their gains: the cheapest form of each fund, and its price shows the whole gain."""
    low = name.lower()
    return "direct" in low and ("growth" in low or "cumulative" in low) and not any(w in low for w in NOT_GROWTH)


def kind_of(header):
    """One name for a kind of fund, although AMFI changed its words over the years."""
    words = re.sub(r"\s+", " ", header.split("(", 1)[-1].rsplit(")", 1)[0]).strip().replace("’", "'")
    group, _, kind = words.partition(" - ")
    group, kind = group.strip().lower(), (kind or group).strip()
    low = kind.lower()
    if "etf" in low or "exchange traded" in group:
        return "ETF"
    if "index" in group or "index" in low:
        return "Index: debt" if "debt" in low else "Index: shares"
    for words, name in (("elss", "ELSS tax saver"), ("sectoral", "Sector or theme"), ("thematic", "Sector or theme"),
                        ("overseas", "Foreign funds"), ("fof", "Fund of funds"), ("fund of funds", "Fund of funds"),
                        ("balanced advantage", "Balanced advantage"), ("dynamic asset", "Balanced advantage"),
                        ("retirement", "Retirement"), ("children", "Children"), ("equity savings", "Equity savings"),
                        ("banking and psu", "Banking and PSU debt"), ("life cycle", "Life cycle")):
        if words in low:
            return "Debt: sector" if name == "Sector or theme" and "debt" in group else name
    kind = re.sub(r"\s*(fund|debt fund)$", "", kind, flags=re.I).strip()
    kind = {"Short Term": "Short Duration", "Ultra Short Term": "Ultra Short Duration", "Medium Term": "Medium Duration",
            "Long Term": "Long Duration", "Dynamic Term": "Dynamic Bond", "Ultra Short to Short Term": "Low Duration",
            "Medium to Long Term": "Medium to Long Duration"}.get(kind, kind)
    return kind[:1].upper() + kind[1:].lower()


def read_prices(text, names):
    """{code: (kind, name, price, day, isin, house)} from a file of AMFI. The newest price of each fund counts."""
    found, kind, columns, house = {}, "", {}, ""
    for line in text.splitlines():
        cells = [c.strip() for c in line.split(";")]
        if cells[0] == "Scheme Code":
            columns = {re.sub(r"[^a-z]", "", c.lower()): i for i, c in enumerate(cells)}
        elif len(cells) == 1 and re.match(r"(open|close|interval)", cells[0], re.I) and "(" in cells[0]:
            kind = kind_of(cells[0]) if cells[0].lower().startswith("open") else ""
        elif len(cells) == 1 and cells[0]:
            house = cells[0]
        elif len(cells) == len(columns) and cells[0].isdigit() and kind:
            code = int(cells[0])
            name = f"{cells[columns['schemename']]} {cells[columns.get('plan', 0)]} {cells[columns.get('option', 0)]}"
            try:
                price = float(cells[columns["netassetvalue"]].replace(",", ""))
                day = data.datetime.strptime(cells[columns["date"]], "%d-%b-%Y").date().isoformat()
            except ValueError:
                continue
            if price <= 0 or (kind != "ETF" and not (direct_growth(name) or direct_growth(names.get(code, "")))):
                continue
            if code not in found or day > found[code][3]:
                found[code] = (kind, cells[columns["schemename"]], price, day, cells[columns["isindivpayoutisingrowth"]], house)
    return found


def all_names():
    """Full names, also of funds that were closed. AMFI's old files leave the plan out."""
    path = data.HOME / "funds" / "names.json"
    if not path.exists() or data.time.time() - path.stat().st_mtime > 30 * 86400:
        try:
            rows = json.loads(data.fetch("https://api.mfapi.in/mf", 60))
            data.write(path, json.dumps({r["schemeCode"]: r["schemeName"] for r in rows if direct_growth(r["schemeName"])}).encode())
        except (data.DataProblem, KeyError, ValueError):
            if not path.exists():
                return {}
    return {int(k): v for k, v in json.loads(path.read_text()).items()}


def month_ends(today):
    """The last day of each finished month, oldest first."""
    first, out = today.replace(day=1), []
    for _ in range(YEARS * 12 + 1):
        last = first - data.timedelta(days=1)
        out.append(last)
        first = last.replace(day=1)
    return out[::-1]


def month_file(day):
    return data.HOME / "funds" / f"{day:%Y-%m}.npz"


def load_month(day, names):
    """Prices of the last working day of a month. On a holiday only few funds have one, so look a day earlier."""
    rows, at = {}, day
    while len(rows) < 750 and at > day - data.timedelta(days=8):
        if at.weekday() < 5:
            text = data.fetch(f"{AMFI}/DownloadNAVHistoryReport_Po.aspx?tp=1&frmdt={at:%d-%b-%Y}&todt={at:%d-%b-%Y}", 90)
            new = {c: r for c, r in read_prices(text.decode("utf-8", "replace"), names).items() if r[0] != "ETF"}
            rows = {**new, **rows}
        at -= data.timedelta(days=1)
    if len(rows) < 500:
        raise data.DataProblem(f"The fund prices of {day:%B %Y} are not complete.")
    out = io.BytesIO()
    np.savez_compressed(out, code=np.array(list(rows)), price=np.array([r[2] for r in rows.values()]),
                        kind=np.array([r[0] for r in rows.values()]), name=np.array([r[1] for r in rows.values()]))
    data.write(month_file(day), out.getvalue())


def update(tell=lambda done, total: None):
    """Load the months that are missing, and the prices of today. Returns what could not be had."""
    names, missing = all_names(), []
    todo, done, lock = [d for d in month_ends(data.now().date()) if not month_file(d).exists()], [0], threading.Lock()

    def one(day):
        try:
            load_month(day, names)
        except data.DataProblem as problem:
            missing.append(str(problem))
        with lock:
            done[0] += 1
            tell(done[0], len(todo))

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(one, todo))
    try:
        rows = read_prices(data.fetch(f"{AMFI}/spages/NAVAll.txt", 60).decode("utf-8", "replace"), names)
        if len(rows) > 500:
            data.write(data.HOME / "funds" / "latest.json", json.dumps(rows).encode())
    except data.DataProblem:
        missing.append("The newest fund prices could not be loaded.")
    return missing[:3]


def plain_name(name):
    """A name without plan, option and small differences, to find the same fund in two lists."""
    low = re.sub(r"\(.*?\)", " ", name.lower().replace("&", " and "))
    low = re.sub(r"\b(direct|regular|plan|option|growth|cumulative|fund|scheme|the|an open ended.*)\b", " ", low)
    return re.sub(r"[^a-z0-9]", "", low)


def costs_of(house):
    """Yearly cost of the direct plans of one fund house, in percent: {plain name: cost}. Loaded only when needed."""
    path = data.HOME / "funds" / f"costs-{re.sub(r'[^a-z0-9]', '', house.lower())}.json"
    if path.exists() and data.time.time() - path.stat().st_mtime < 30 * 86400:
        return json.loads(path.read_text())
    site = "https://www.amfiindia.com/api"
    try:
        houses = {plain_name(h["mfName"]): h["mfId"] for h in json.loads(data.fetch(f"{site}/populate-mf"))}
        number = houses[plain_name(house)]
        day, found = data.now().date(), {}
        for month in (day, day.replace(day=1) - data.timedelta(days=1)):  # early in a month the list is empty
            url = f"{site}/populate-te-rdata-revised?MF_ID={number}&Month={month:%m-%Y}&strCat=-1&strType=1&pageSize=100&page="
            first = json.loads(data.fetch(url + "1", 40))
            pages = range(2, min(int(first["meta"]["pageCount"]), 80) + 1)
            with ThreadPoolExecutor(3) as pool:
                rest = list(pool.map(lambda page: json.loads(data.fetch(f"{url}{page}", 40)), pages))
            for r in (r for part in (first, *rest) for r in part["data"]):
                if float(r.get("D_TER") or 0) > 0:
                    found[plain_name(r["Scheme_Name"])] = float(r["D_TER"])
            if found:
                break
    except (data.DataProblem, KeyError, ValueError, TypeError):
        return {}
    data.write(path, json.dumps(found).encode())
    return found


def latest():
    path = data.HOME / "funds" / "latest.json"
    return {int(k): v for k, v in json.loads(path.read_text()).items()} if path.exists() else {}


# ---- measures ----------------------------------------------------------------------------------------------------

# Each weight: start value, the values that a fresh analysis may try, and what it means.
WEIGHTS = {
    "year1": (1.0, (0.0, 0.5, 1.0, 2.0), "Gain of the last year"),
    "year3": (2.0, (0.0, 1.0, 2.0, 3.0), "Gain of the last three years"),
    "year5": (1.0, (0.0, 1.0, 2.0), "Gain of the last five years"),
    "steady": (2.0, (0.0, 1.0, 2.0, 3.0), "How often it beat the middle fund of its kind"),
    "fall": (1.0, (0.0, 1.0, 2.0), "Small falls"),
    "calm": (0.0, (0.0, 1.0, 2.0), "Calm price"),
}
START = {name: value[0] for name, value in WEIGHTS.items()}
MIXED = ("Sector or theme", "Fund of funds", "Foreign funds", "Retirement", "Children", "Life cycle", "Solution")


def index_of(name):
    """The index that an index fund follows, so that only funds of the same index are compared."""
    low = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " "))
    low = re.sub(r"\b(nifty|bse)(?=\d)", r"\1 ", low).split(" formerly ")[0].replace("large midcap", "largemidcap")
    found = re.search(r"\b(nifty|bse|s p bse|sensex|crisil|msci|nasdaq|s p 500)\b.*", low)
    words = re.sub(r"\b(index|fund|direct|plan|growth|option|s p|the)\b", " ", found[0] if found else low)
    return re.sub(r"\s+", " ", words).strip()


class Table:
    """Prices of all funds at the end of each month: one row a month, one column a fund."""

    def __init__(self, months, codes, names, kinds, price):
        """kinds: for each month and fund, the kind it had at that time, or an empty text."""
        self.months, self.codes, self.names, self.kinds = list(months), list(codes), list(names), kinds
        self.price = mend(price)
        self.place = {c: i for i, c in enumerate(self.codes)}
        self.peers = np.array([[f"{k}: {index_of(n)}" if k.startswith("Index") else k for k, n in zip(row, self.names)]
                               for row in kinds]) if len(self.codes) else kinds

    def upto(self, end):
        return Table(self.months[:end], self.codes, self.names, self.kinds[:end], self.price[:end])


def mend(price):
    """A new face value makes a price ten or a hundred times bigger in one month. Bring the older prices in line."""
    price = price.copy()
    for i in range(price.shape[1]):
        known = np.flatnonzero(~np.isnan(price[:, i]))
        for a, b in zip(known, known[1:]):
            ratio = price[b, i] / price[a, i]
            if not 0.3 < ratio < 3 and b - a < 6:
                price[:b, i] *= ratio
    return price


def load_table():
    """Everything that is loaded, with the prices of today as the last row."""
    months, rows = [], []
    for day in month_ends(data.now().date()):
        if month_file(day).exists():
            with np.load(month_file(day)) as file:
                rows.append(dict(zip(file["code"].tolist(), zip(file["kind"].tolist(), file["name"].tolist(), file["price"].tolist()))))
            months.append(f"{day:%Y-%m}")
        elif months:  # an empty row, so that twelve rows are always twelve months
            rows.append({})
            months.append(f"{day:%Y-%m}")
    now = {c: r for c, r in latest().items() if r[0] != "ETF"}
    if not rows:
        raise data.DataProblem("No fund prices are loaded yet.")
    if now:
        newest = max(r[3] for r in now.values())
        if newest[:7] == months[-1] and not rows[-1]:
            rows[-1] = {c: r[:3] for c, r in now.items()}
        elif newest[:7] > months[-1]:
            rows.append({c: r[:3] for c, r in now.items()})
            months.append(newest[:7])
    codes = sorted(set().union(*rows))
    place = {c: i for i, c in enumerate(codes)}
    price, kinds, names = np.full((len(rows), len(codes)), np.nan), np.full((len(rows), len(codes)), "", dtype="U40"), {}
    for t, row in enumerate(rows):
        for c, r in row.items():
            price[t, place[c]], kinds[t, place[c]] = r[2], r[0]
            names[c] = r[1]
    return Table(months, codes, [names[c] for c in codes], kinds, price)


def middle_gain(table):
    """Gain over twelve months of the middle fund of each kind, for each month and fund."""
    year = np.full_like(table.price, np.nan)
    year[12:] = table.price[12:] / table.price[:-12] - 1
    middle = np.full_like(year, np.nan)
    for t in range(12, len(year)):
        for kind in set(table.peers[t]) - {""}:
            use = table.peers[t] == kind
            if (~np.isnan(year[t, use])).sum() >= 3:
                middle[t, use] = np.nanmedian(year[t, use])
    return year, middle


def measures(table, t, year=None, middle=None):
    """What is known about each fund after month t."""
    if year is None:
        year, middle = middle_gain(table)
    price, out = table.price, {}
    with np.errstate(all="ignore"):
        for name, months in (("year1", 12), ("year3", 36), ("year5", 60)):
            out[name] = (price[t] / price[t - months]) ** (12 / months) - 1 if t >= months else np.full(price.shape[1], np.nan)
        part = year[max(0, t - 35):t + 1] - middle[max(0, t - 35):t + 1]
        known = (~np.isnan(part)).sum(axis=0)
        out["steady"] = np.where(known >= 18, (part > 0).sum(axis=0) / np.maximum(known, 1), np.nan)
        recent = price[max(0, t - 36):t + 1]
        high = np.fmax.accumulate(recent, axis=0)
        out["fall"] = np.nanmin(np.vstack([recent / high - 1, np.zeros(price.shape[1])]), axis=0)
        moves = np.log(recent[1:] / recent[:-1])
        out["wild"] = np.sqrt(np.maximum(np.nanmean(np.vstack([moves ** 2, np.zeros((1, price.shape[1]))]), axis=0)
                                         - np.nanmean(np.vstack([moves, np.zeros((1, price.shape[1]))]), axis=0) ** 2, 0)) * 12 ** .5
        out["calm"] = -out["wild"]
    return out


def places(values, peers):
    """Place from 0 to 100 among the funds of the same kind."""
    out = np.full(len(values), np.nan)
    for kind in set(peers) - {""}:
        use = np.flatnonzero((peers == kind) & ~np.isnan(values))
        if len(use) >= 2:
            order = values[use]
            below = (order[:, None] > order[None, :]).sum(axis=1) + 0.5 * ((order[:, None] == order[None, :]).sum(axis=1) - 1)
            out[use] = 100 * below / (len(use) - 1)
    return out


def part_places(table, t, year=None, middle=None):
    found = measures(table, t, year, middle)
    # Only funds with three years of prices are judged, and only against others that are judged.
    old = np.where(np.isnan(found["year3"]), "", table.peers[t])
    return {name: places(found[name], old) for name in WEIGHTS}


def scores(parts, weights):
    """Average place from 0 to 100. What is not known does not count."""
    total, count = 0, 0
    for name, weight in weights.items():
        table = parts[name]
        known = ~np.isnan(table)
        total = total + weight * np.where(known, table, 0)
        count = count + weight * known
    with np.errstate(all="ignore"):
        average = np.where(np.isnan(parts["year3"]) | (count == 0), np.nan, total / count)
    return average


def checked(weights):
    good = dict(START)
    for name, value in (weights or {}).items():
        if name in WEIGHTS and isinstance(value, (int, float)) and not isinstance(value, bool):
            good[name] = float(min(max(value, 0), max(WEIGHTS[name][1])))
    return good if sum(good.values()) else dict(START)


# ---- does the score help? ----------------------------------------------------------------------------------------

class Past:
    """What the score could know in each month, and what came after. Closed funds are included."""

    def __init__(self, table, ahead=12):
        self.table, self.ahead = table, ahead
        year, middle = middle_gain(table)
        self.rows = []
        for t in range(36, len(table.months) - ahead, 3):
            with np.errstate(all="ignore"):
                later = table.price[t + ahead] / table.price[t] - 1
            # A fund that was closed or joined with another counts up to its last known price.
            part = table.price[t:t + ahead + 1]
            for i in np.flatnonzero(np.isnan(later) & ~np.isnan(part[0])):
                later[i] = part[~np.isnan(part[:, i]), i][-1] / part[0, i] - 1
            usual = np.full(len(later), np.nan)
            for kind in set(table.peers[t]) - {""}:
                use = table.peers[t] == kind
                if (~np.isnan(later[use])).sum() >= 5:
                    usual[use] = np.nanmedian(later[use])
            self.rows.append((t, part_places(table, t, year, middle), (later - usual) * 100))

    def exam(self, weights, start=0, end=None):
        """How funds of each verdict did in the next months, against the middle fund of their kind, in percent."""
        good, bad, by_time = [], [], []
        for _, parts, extra in self.rows[start:end]:
            score = scores(parts, weights)
            place = places(score, np.where(np.isnan(extra), "", self.table.peers[_]))
            a, b = extra[place >= 70], extra[place <= 30]
            good.append(a[~np.isnan(a)])
            bad.append(b[~np.isnan(b)])
            if len(good[-1]) and len(bad[-1]):
                by_time.append(float(good[-1].mean() - bad[-1].mean()))
        a, b = np.concatenate(good), np.concatenate(bad)
        return {"good": float(a.mean()), "bad": float(b.mean()), "good_won": float((a > 0).mean() * 100),
                "bad_won": float((b > 0).mean() * 100), "gap": float(np.mean(by_time)), "times": len(by_time),
                "gap_held": float(np.mean(np.array(by_time) > 0) * 100), "cases": len(a) + len(b)}


# ---- the report and one fund --------------------------------------------------------------------------------------

def percent(value, digits=1):
    return None if value != value else round(float(value) * 100, digits)


def report(table, weights):
    """Every fund of today with its figures and its place among funds of the same kind, best first."""
    t, now = len(table.months) - 1, latest()
    parts, found = part_places(table, t), measures(table, t)
    score = scores(parts, weights)
    place, rows = places(score, np.where(np.isnan(score), "", table.peers[t])), []
    for i, code in enumerate(table.codes):
        if code not in now or not table.kinds[t, i]:
            continue
        kind, name, price, day, _, house = now[code]
        others = int(((table.peers[t] == table.peers[t, i]) & ~np.isnan(score)).sum())
        judged = not np.isnan(place[i]) and others >= 5
        rows.append({"code": code, "name": name, "house": house, "kind": kind, "peers": others, "price": price, "day": day,
                     **{k: percent(found[k][i]) for k in ("year1", "year3", "year5", "fall", "wild")},
                     "steady": percent(found["steady"][i], 0), "score": round(float(place[i])) if judged else None,
                     "verdict": ("good" if place[i] >= 70 else "bad" if place[i] <= 30 else "watch") if judged else "new",
                     "mixed": kind in MIXED, "index": index_of(name) if kind.startswith("Index") else ""})
    return sorted(rows, key=lambda r: (r["score"] is None, -(r["score"] or 0), r["name"]))


def past_of_kind(table, peers):
    """What happened to money that stayed one, three or five years in this kind of fund, from every month on."""
    out = []
    for years in (1, 3, 5):
        gains = []
        for t in range(12 * years, len(table.months)):
            use = table.peers[t] == peers
            with np.errstate(all="ignore"):
                gains.append((table.price[t, use] / table.price[t - 12 * years, use]) ** (1 / years) - 1)
        gains = np.concatenate(gains) if gains else np.array([])
        gains = gains[~np.isnan(gains)]
        if len(gains) >= 30:
            out.append({"years": years, "levels": [percent(v) for v in np.percentile(gains, (10, 25, 50, 75, 90))],
                        "worst": percent(gains.min()), "lost": round(float((gains < 0).mean() * 100)), "cases": len(gains)})
    return out


def one(table, code):
    """The line of a fund next to the middle fund of its kind, what a monthly saving became, and the past of its kind."""
    i, t = table.place[code], len(table.months) - 1
    own, peers = table.price[:, i], table.peers[t, i]
    start = max(int(np.flatnonzero(~np.isnan(own))[0]), t - 84)
    line, a, b = [], 100.0, 100.0
    for k in range(start, t + 1):
        if k > start:
            with np.errstate(all="ignore"):
                moves = table.price[k] / table.price[k - 1] - 1
            group = moves[(table.peers[k] == peers) & ~np.isnan(moves)]
            b *= 1 + (float(np.median(group)) if len(group) else 0)
            a *= 1 + (float(moves[i]) if moves[i] == moves[i] else 0)
        line.append([f"{table.months[k]}-28", round(a, 1), round(b, 1)])
    saving = []
    for years in (3, 5):
        prices = own[t - 12 * years:t] if t >= 12 * years else np.array([np.nan])
        if not np.isnan(prices).any():
            saving.append({"years": years, "paid": 120000 * years, "worth": round(float((10000 / prices).sum() * own[t]))})
    return {"line": line, "saving": saving, "past": past_of_kind(table, peers)}


# ---- the fresh analysis ------------------------------------------------------------------------------------------

EXAMS = 8  # the last eight quarters, which the search never sees


def search(table, current, seed=1, tries=90):
    """Look for weights that told good funds from bad ones in the older years, and examine the best on the newer ones."""
    past, chance = Past(table), np.random.default_rng(seed)
    cut = len(past.rows) - EXAMS - 4  # a year between them, so that no result is known too early
    if cut < 6:
        raise data.DataProblem("Too few years of fund prices to look for a better score.")
    sets = [checked(current), dict(START)] + [
        checked({k: float(chance.choice(v[1])) for k, v in WEIGHTS.items()}) for _ in range(tries)]
    worth = lambda e: e["gap"] + 0.05 * (e["good_won"] - e["bad_won"])
    old = [past.exam(w, 0, cut) for w in sets]
    best = max(range(len(sets)), key=lambda k: worth(old[k]))
    now, new = past.exam(sets[0], -EXAMS), past.exam(sets[best], -EXAMS)
    good = best != 0 and sets[best] != sets[0] and worth(new) > worth(now) + 0.5 and new["good_won"] >= now["good_won"] - 1 and new["gap_held"] >= now["gap_held"]
    return {"better": bool(good), "old_weights": sets[0], "new_weights": sets[best], "now": now, "best": new, "tried": len(sets)}
