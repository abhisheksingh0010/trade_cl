"""Free market data: NSE's public files and Yahoo's price charts. Everything is kept in the data folder."""
import csv
import gzip
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import numpy as np

IST = timezone(timedelta(hours=5, minutes=30))
HOME = Path(os.environ.get("TRADE_DATA") or Path(__file__).resolve().parent.parent / "data")
NSE = "https://nsearchives.nseindia.com"
YAHOO = "https://query2.finance.yahoo.com"
INDEXES = {"^NSEI": "Nifty 50", "^CNX200": "Nifty 200", "^INDIAVIX": "India VIX", "^GSPC": "US S&P 500",
           "BZ=F": "Crude oil", "INR=X": "Rupees for a dollar"}
FIELDS = ("open", "high", "low", "close", "volume")


class DataProblem(Exception):
    """The data could not be had. The words are for the user."""


def now():
    return datetime.now(IST)


def fetch(url, timeout=25, tries=3, headers=None, body=None):
    """Read a public address. Waits and tries again when a server is busy."""
    request = urllib.request.Request(url, data=body, headers={
        "User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip", **(headers or {})})
    for turn in range(tries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                found = answer.read(30_000_000)
                if answer.headers.get("Content-Encoding") == "gzip":
                    found = gzip.GzipFile(fileobj=io.BytesIO(found)).read(60_000_000)
                return found
        except urllib.error.HTTPError as error:
            if error.code in (400, 401, 403, 404) or turn == tries - 1:
                raise DataProblem(f"{urllib.parse.urlsplit(url).hostname} answered {error.code}.") from None
        except (OSError, EOFError) as error:
            if turn == tries - 1:
                raise DataProblem(f"{urllib.parse.urlsplit(url).hostname} cannot be reached ({error}).") from None
        time.sleep(1.5 * (turn + 1))


def write(path, data):
    """Save a file whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    spare = path.with_name(f"{path.name}.{threading.get_ident()}.part")
    spare.write_bytes(data)
    spare.replace(path)


def rows_of(text):
    """A CSV file of NSE as dictionaries, without the spaces that NSE adds."""
    reader = csv.reader(io.StringIO(text))
    names = [n.strip() for n in next(reader, [])]
    return [dict(zip(names, (c.strip() for c in row))) for row in reader if len(row) >= len(names)]


# ---- shares ------------------------------------------------------------------------------------------------------

def universe(refresh=False):
    """The Nifty 200 shares: {symbol: {"name", "sector"}}."""
    path = HOME / "universe.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    try:
        rows = rows_of(fetch(f"{NSE}/content/indices/ind_nifty200list.csv").decode("utf-8-sig"))
        found = {r["Symbol"]: {"name": r["Company Name"], "sector": r["Industry"]} for r in rows if r.get("Symbol")
                 and not r["Symbol"].startswith("DUMMY")}
        if len(found) < 150:
            raise DataProblem("NSE's list of shares is not complete.")
    except (DataProblem, KeyError) as problem:
        if path.exists():
            return json.loads(path.read_text())
        raise DataProblem(f"The list of shares could not be loaded. {problem}") from None
    write(path, json.dumps(found, indent=1).encode())
    return found


def yahoo_name(symbol):
    return symbol if symbol in INDEXES else f"{symbol}.NS"


def chart(symbol, span="10y", step="1d", more=""):
    url = f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(yahoo_name(symbol))}?range={span}&interval={step}{more}"
    try:
        return json.loads(fetch(url))["chart"]["result"][0]
    except (KeyError, TypeError, IndexError, ValueError):
        raise DataProblem(f"No prices for {symbol}.") from None


def daily(symbol, span="10y"):
    """Daily prices, adjusted for splits: {"day": days since 1970, "open": ..., ...}."""
    found = chart(symbol, span)
    quote, stamps = found["indicators"]["quote"][0], found.get("timestamp") or []
    offset = found["meta"].get("gmtoffset", 0)
    days = np.array([(t + offset) // 86400 for t in stamps], dtype=np.int64)
    columns = {f: np.array([np.nan if v is None else v for v in quote.get(f) or []], dtype=float) for f in FIELDS}
    if not len(days) or any(len(c) != len(days) for c in columns.values()):
        raise DataProblem(f"No prices for {symbol}.")
    good = np.all([columns[f] > 0 for f in FIELDS[:4]], axis=0)
    _, last = np.unique(days[good][::-1], return_index=True)  # the newest row of a day counts
    keep = np.flatnonzero(good)[::-1][last]
    return {"day": days[keep], **{f: c[keep] for f, c in columns.items()}}


def price_file(symbol):
    return HOME / "prices" / f"{re.sub(r'[^A-Za-z0-9&^=-]', '_', symbol)}.npz"


def update_prices(symbol):
    """Load what is new. A share whose past was adjusted, as after a split, is loaded afresh."""
    path, old = price_file(symbol), None
    if path.exists():
        with np.load(path) as saved:
            old = {k: saved[k] for k in saved.files}
    if old is not None and len(old["day"]) > 5 and today_number() - old["day"][-1] < 75:
        new = daily(symbol, "3mo")
        both, a, b = np.intersect1d(old["day"][:-1], new["day"], return_indices=True)
        if len(both) and np.allclose(old["close"][:-1][a], new["close"][b], rtol=0.004):
            cut = old["day"] < new["day"][0]
            new = {k: np.concatenate([old[k][cut], new[k]]) for k in old}
        else:
            new = daily(symbol)
    else:
        new = daily(symbol)
    out = io.BytesIO()
    np.savez(out, **new)
    write(path, out.getvalue())


def today_number():
    return (now().date() - date(1970, 1, 1)).days


def day_text(number):
    return (date(1970, 1, 1) + timedelta(days=int(number))).isoformat()


def update_all(symbols, tell=lambda done, total: None):
    """Load every share. Returns the ones that failed."""
    failed, done, lock, todo = [], 0, threading.Lock(), [*INDEXES, *symbols]

    def one(symbol):
        nonlocal done
        try:
            update_prices(symbol)
        except DataProblem:
            failed.append(symbol)
        with lock:
            done += 1
            tell(done, len(todo))

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(one, todo))
    if len(failed) > len(todo) / 4:
        raise DataProblem(f"Prices of {len(failed)} of {len(todo)} shares could not be loaded. Try again in an hour.")
    return failed


class Panel:
    """All shares side by side: each field is a table of days by shares. Missing prices are NaN."""

    def __init__(self, days, symbols, fields, sectors, index, world=None):
        self.days, self.symbols, self.sectors, self.index = days, list(symbols), list(sectors), index
        self.open, self.high, self.low, self.close, self.volume = (fields[f] for f in FIELDS)
        self.world = world or {}
        self.place = {s: i for i, s in enumerate(self.symbols)}
        self.repairs = []  # what was wrong in the free prices and is put right: [symbol, day, kind, ratio]

    def upto(self, end):
        """The same table as it was known after an earlier day. Used to check that no rule looks ahead."""
        cut = {f: getattr(self, f)[:end] for f in FIELDS}
        return Panel(self.days[:end], self.symbols, cut, self.sectors, self.index[:end],
                     {k: v[:end] for k, v in self.world.items()})


def saved(symbol):
    with np.load(price_file(symbol)) as file:
        return {k: file[k] for k in file.files}


JUMP = 0.25  # a move of this size in one day is looked at


def mend(fields, index):
    """Put faults of the free prices right. Returns them as [day row, share column, kind, ratio].

    One wrong day: the price leaves and is back the next day. That day is taken out.
    A gap between two days: a split or a demerger that the source did not adjust. The older prices are brought in line.
    A real crash of this size on a calm day happens during trading, not between two days, so it stays.
    """
    opened, close, found = fields["open"], fields["close"], []
    with np.errstate(all="ignore"):
        out, back, calm = close[1:-1] / close[:-2], close[1:-1] / close[2:], index[2:] / index[:-2]
        same = (abs(close[2:] / close[:-2] - 1) < 0.08) & (abs(calm - 1) < 0.05)[:, None]
        wrong = same & ((out > 1 + JUMP) & (back > 1 + JUMP) | (out < 1 - JUMP) & (back < 1 - JUMP))
        for t, i in zip(*np.nonzero(wrong)):
            found.append((int(t) + 1, int(i), "wrong day", float(out[t, i])))
        for t, i, *_ in found:
            for table in fields.values():
                table[t, i] = np.nan
        night, day = opened[1:] / close[:-1], close[1:] / close[:-1]
        calm = (index[1:] / index[:-1] > 0.95)[:, None]
        for t, i in zip(*np.nonzero(((night < 0.75) & (day < 0.78) | (night > 1.3) & (day > 1.25)) & calm)):
            for f in ("open", "high", "low", "close"):
                fields[f][:t + 1, i] *= night[t, i]
            fields["volume"][:t + 1, i] /= night[t, i]
            found.append((int(t) + 1, int(i), "gap", float(night[t, i])))
    return found


def load_panel(shares, whole_days=True):
    """Put the saved prices together, on the days when the Nifty 50 traded."""
    try:
        index = saved("^NSEI")
    except OSError:
        raise DataProblem("No prices are loaded yet.") from None
    days = index["day"]
    if whole_days and days[-1] == today_number() and now().hour * 60 + now().minute < 15 * 60 + 45:
        days = days[:-1]  # today is not finished
    names = [s for s in shares if price_file(s).exists()]
    fields = {f: np.full((len(days), len(names)), np.nan) for f in FIELDS}
    for column, name in enumerate(names):
        one = saved(name)
        _, a, b = np.intersect1d(days, one["day"], return_indices=True)
        for f in FIELDS:
            fields[f][a, column] = one[f][b]
    repairs = mend(fields, index["close"][:len(days)])
    world = {}
    for name in INDEXES:
        if price_file(name).exists():
            one = saved(name)
            at = np.searchsorted(one["day"], days, side="right") - 1
            if name in ("^GSPC", "BZ=F", "INR=X"):  # these close after India does
                at = np.searchsorted(one["day"], days, side="left") - 1
            world[name] = np.where(at >= 0, one["close"][np.maximum(at, 0)], np.nan)
    panel = Panel(days, names, fields, [shares[s]["sector"] for s in names], index["close"][:len(days)], world)
    panel.repairs = [[names[i], day_text(days[t]), kind, round(ratio, 3)] for t, i, kind, ratio in repairs]
    return panel


def splits(symbols):
    """Splits and bonus shares that are known for these shares: {symbol: [[day, factor for the older prices], ...]}."""
    path = HOME / "splits.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    fresh = lambda s: s in known and time.time() - known[s]["at"] < 30 * 86400

    def one(symbol):
        try:
            events = chart(symbol, "10y", "3mo", "&events=split").get("events", {}).get("splits", {}).values()
            known[symbol] = {"at": time.time(), "rows": [[day_text(e["date"] // 86400), e["denominator"] / e["numerator"]] for e in events]}
        except (DataProblem, KeyError, TypeError, ZeroDivisionError):
            pass

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, [s for s in symbols if not fresh(s)]))
    write(path, json.dumps(known).encode())
    return {s: known[s]["rows"] for s in symbols if s in known}


def price_check(panel):
    """All jumps of a quarter or more in a day: what was repaired and why, and what nobody has explained."""
    with np.errstate(all="ignore"):
        move = panel.close[1:] / panel.close[:-1] - 1
    left = [[panel.symbols[i], day_text(panel.days[t + 1]), "jump", round(float(move[t, i]) + 1, 3)]
            for t, i in zip(*np.nonzero(abs(move) > JUMP))]
    gaps = sorted({r[0] for r in panel.repairs if r[2] == "gap"})
    known, out = splits(gaps) if gaps else {}, []
    for symbol, day, kind, ratio in panel.repairs:
        # The source often has the right split on a wrong day, so a year of difference is allowed.
        sure = kind == "gap" and any(min(abs(ratio / f - 1), abs(ratio * f - 1)) < 0.15 and abs((date.fromisoformat(d) - date.fromisoformat(day)).days) < 366
                                     for d, f in known.get(symbol, []))
        out.append([symbol, day, "split" if sure else kind, ratio])
    return {"repaired": sorted(out, key=lambda r: r[1], reverse=True), "open": sorted(left, key=lambda r: r[1], reverse=True)}


def quote(symbol):
    """The latest price: {"price", "time", "high", "low", "open", "day"}. Free prices can be some minutes late."""
    found = chart(symbol, "1d", "5m")
    meta, q = found["meta"], found["indicators"]["quote"][0]
    values = lambda f: [v for v in q.get(f) or [] if v]
    price = meta.get("regularMarketPrice")
    if not price:
        raise DataProblem(f"No price for {symbol}.")
    when = datetime.fromtimestamp(meta["regularMarketTime"], IST)
    bars = [{"time": datetime.fromtimestamp(t, IST).strftime("%H:%M"), "high": h, "low": l}
            for t, h, l in zip(found.get("timestamp") or [], q.get("high") or [], q.get("low") or []) if h and l]
    return {"price": float(price), "time": when.isoformat(timespec="minutes"), "day": when.date().isoformat(),
            "open": float((values("open") or [price])[0]), "high": float(max(values("high") or [price])),
            "low": float(min(values("low") or [price])), "bars": bars}


# ---- who is buying and selling -----------------------------------------------------------------------------------

def number(text):
    try:
        return float(str(text).replace(",", ""))
    except ValueError:
        return float("nan")


def delivery(days_back=45):
    """Share of each day's trading that was really taken home: {symbol: [[day, percent, trades], ...]}."""
    path = HOME / "delivery.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    wanted, day = [], now().date()
    while len(wanted) < days_back:
        if day.weekday() < 5 and not (day == now().date() and now().hour < 19):
            wanted.append(day)
        day -= timedelta(days=1)

    def one(day):
        try:
            text = fetch(f"{NSE}/products/content/sec_bhavdata_full_{day:%d%m%Y}.csv", tries=2).decode()
        except DataProblem as problem:
            return day.isoformat(), {} if "404" in str(problem) and (now().date() - day).days > 3 else None
        return day.isoformat(), {r["SYMBOL"]: [number(r["DELIV_PER"]), number(r["NO_OF_TRADES"])]
                                 for r in rows_of(text) if r.get("SERIES") == "EQ" and number(r["DELIV_PER"]) >= 0}

    with ThreadPoolExecutor(4) as pool:
        for key, found in pool.map(one, [d for d in wanted if d.isoformat() not in known]):
            if found is not None:
                known[key] = found
    known = {d: known[d] for d in sorted(known)[-days_back - 15:]}
    write(path, json.dumps(known).encode())
    return known


def big_deals():
    """Bulk and block deals that NSE published, kept for 60 days."""
    path = HOME / "deals.json"
    known = json.loads(path.read_text()) if path.exists() else []
    for kind in ("bulk", "block"):
        try:
            text = fetch(f"{NSE}/content/equities/{kind}.csv").decode("utf-8", "replace")
        except DataProblem:
            continue
        for r in rows_of(text):
            try:
                day = datetime.strptime(r["Date"].title(), "%d-%b-%Y").date().isoformat()
            except (KeyError, ValueError):
                continue
            price = next((number(v) for k, v in r.items() if k.startswith("Trade Price")), 0)
            row = {"day": day, "kind": kind, "symbol": r["Symbol"], "who": r["Client Name"],
                   "side": "buy" if r["Buy/Sell"].upper().startswith("B") else "sell",
                   "quantity": number(r["Quantity Traded"]), "price": price}
            if row not in known and row["quantity"] > 0 and price > 0:
                known.append(row)
    oldest = (now().date() - timedelta(days=60)).isoformat()
    known = [r for r in known if r["day"] >= oldest]
    write(path, json.dumps(known).encode())
    return known


# ---- news and results --------------------------------------------------------------------------------------------

def feed(url):
    """The items of a news feed: [{"title", "link", "text", "time", "source"}]."""
    raw = fetch(url, tries=2)
    if b"<!DOCTYPE" in raw[:500] or b"<!ENTITY" in raw:
        raise DataProblem("The news feed is not in the usual form.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise DataProblem("The news feed could not be read.") from None
    items = []
    for item in root.iter("item"):
        get = lambda name: unescape(re.sub(r"<[^>]+>", " ", item.findtext(name) or "")).strip()
        when = None
        for form in ("%a, %d %b %Y %H:%M:%S %Z", "%d-%b-%Y %H:%M:%S"):
            try:
                when = datetime.strptime(get("pubDate"), form)
                when = when.replace(tzinfo=timezone.utc if "%Z" in form else IST).astimezone(IST)
                break
            except ValueError:
                pass
        link = get("link")
        if re.match(r"https?://www\.bing\.com/", link):  # Bing wraps the address of the article
            link = (urllib.parse.parse_qs(urllib.parse.urlsplit(link).query).get("url") or [""])[0]
        items.append({"title": get("title")[:300], "link": link if link.startswith("https://") else "",
                      "text": get("description")[:400], "time": when.isoformat(timespec="minutes") if when else "",
                      "source": get("source")[:60]})
    return items


def google_news(words, days=7, most=12):
    query = urllib.parse.quote(f"{words} when:{days}d")
    items = feed(f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en")[:most]
    return [{**i, "text": ""} for i in items]  # its text is only the headline again


def bing_news(words, most=12):
    """News with the first sentences of each article, which Google's feed does not give."""
    items = feed(f"https://www.bing.com/news/search?q={urllib.parse.quote(words)}&format=rss&cc=in&setlang=en-IN")
    for item in items:
        place = urllib.parse.urlsplit(item["link"]).netloc
        item["source"] = item["source"] or (place[4:] if place.startswith("www.") else place) or "Bing News"
    return items[:most]


def company_key(name):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(limited|ltd|the)\b", "", name.lower()))


def filings():
    """What companies told NSE, by company. NSE lists one day, so the last two weeks are kept here."""
    path, since = HOME / "filings.json", (now() - timedelta(days=14)).isoformat()
    found = {}
    for company, rows in (json.loads(path.read_text()) if path.exists() else {}).items():
        rows = [r for r in rows if r["time"] >= since]
        if rows:
            found[company] = rows
    for item in feed(f"{NSE}/content/RSS/Online_announcements.xml"):
        text, _, subject = item["text"].partition("|SUBJECT:")
        row = {**item, "title": subject.strip() or "Announcement", "text": text.strip(), "source": "NSE filing"}
        rows = found.setdefault(company_key(item["title"]), [])
        if item["time"] and not any(r["time"] == row["time"] and r["text"] == row["text"] for r in rows):
            rows.append(row)
    write(path, json.dumps(found).encode())
    return found


def result_dates():
    """Board meetings about results that are announced: {company: date}."""
    path = HOME / "results.json"
    known = json.loads(path.read_text()) if path.exists() else {}
    try:
        for item in feed(f"{NSE}/content/RSS/Board_Meetings.xml"):
            when = re.search(r"Meeting Date: (\d\d-\w{3}-\d{4})", item["text"])
            if when and "result" in item["text"].lower():
                known[company_key(item["title"])] = datetime.strptime(when[1], "%d-%b-%Y").date().isoformat()
    except DataProblem:
        pass
    known = {k: v for k, v in known.items() if v >= now().date().isoformat()}
    write(path, json.dumps(known).encode())
    return known


RESULTS = ("quarterlyOperatingRevenue", "quarterlyNetIncome", "annualOperatingRevenue", "annualNetIncome", "annualTotalDebt",
           "annualStockholdersEquity", "annualOperatingCashFlow")


def company_results(symbol, oldest_days=7):
    """Results of a company in a few figures. Missing ones are None."""
    path = HOME / "results" / f"{price_file(symbol).stem}.json"
    if path.exists() and time.time() - path.stat().st_mtime < oldest_days * 86400:
        return json.loads(path.read_text())
    url = (f"{YAHOO}/ws/fundamentals-timeseries/v1/finance/timeseries/{urllib.parse.quote(yahoo_name(symbol))}"
           f"?type={','.join(RESULTS)}&period1=1500000000&period2={int(time.time())}")
    table = {}
    try:
        for part in json.loads(fetch(url, tries=2))["timeseries"]["result"]:
            kind = part["meta"]["type"][0]
            table[kind] = [(r["asOfDate"], r["reportedValue"]["raw"]) for r in part.get(kind) or [] if r]
    except (KeyError, TypeError, ValueError):
        raise DataProblem(f"No results for {symbol}.") from None
    found = results_in_short(table)
    write(path, json.dumps(found).encode())
    return found


def all_results(symbols):
    """Results of all these companies. They are kept for a week, so this is quick on most days."""
    def one(symbol):
        try:
            company_results(symbol)
        except DataProblem:
            pass

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, symbols))


def saved_results(symbol):
    path = HOME / "results" / f"{price_file(symbol).stem}.json"
    return json.loads(path.read_text()) if path.exists() else None


def results_due(last_quarter, today=None):
    """The last day by law for the next results, if a quarter has ended since the last ones. Otherwise None."""
    today = today or now().date()
    ended = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1) - timedelta(days=1)
    if not last_quarter or last_quarter >= ended.isoformat():
        return None
    due = ended + timedelta(days=60 if ended.month == 3 else 45)
    return due.isoformat() if due >= today else None


def results_in_short(table):
    last = lambda kind: (table.get(kind) or [(None, None)])[-1][1]

    def growth(kind):
        rows = table.get(kind) or []
        if not rows:
            return None
        newest = date.fromisoformat(rows[-1][0])
        for day, old in rows[:-1]:
            if abs((newest - date.fromisoformat(day)).days - 365) < 20 and old and old > 0:
                return round((rows[-1][1] / old - 1) * 100, 1)
        return None

    equity, debt, profit, cash = (last(k) for k in RESULTS[5:6] + RESULTS[4:5] + RESULTS[3:4] + RESULTS[6:7])
    return {"quarter": (table.get("quarterlyNetIncome") or [(None, 0)])[-1][0],
            "quarter_profit_crore": None if last("quarterlyNetIncome") is None else round(last("quarterlyNetIncome") / 1e7), "quarter_profit_growth": growth("quarterlyNetIncome"),
            "quarter_sales_growth": growth("quarterlyOperatingRevenue"), "year_profit_growth": growth("annualNetIncome"),
            "year_sales_growth": growth("annualOperatingRevenue"),
            "return_on_equity": round(profit / equity * 100, 1) if profit is not None and equity and equity > 0 else None,
            "debt_to_equity": round(debt / equity, 2) if debt is not None and equity and equity > 0 else None,
            "cash_backs_profit": None if cash is None or not profit or profit < 0 else cash > 0.7 * profit}
