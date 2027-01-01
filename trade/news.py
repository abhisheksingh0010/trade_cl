"""News of shares and of the market, with a plain word count as a first opinion. An AI can read deeper."""
import re

from . import data

GOOD = ("beats", "beat estimates", "record high", "surge", "surges", "jumps", "rally", "rallies", "upgrade", "upgraded",
        "wins order", "bags order", "secures order", "order win", "new order", "profit rises", "profit jumps", "strong",
        "outperform", "buyback", "bonus issue", "approval", "expands", "expansion", "raises guidance", "soars", "gains",
        "all-time high", "robust", "net profit up", "buy rating", "target raised", "partnership")
BAD = ("misses", "miss estimates", "falls", "plunge", "plunges", "slump", "slumps", "crash", "tumbles", "downgrade",
       "downgraded", "profit falls", "profit drops", "loss widens", "weak", "underperform", "sell rating", "target cut",
       "penalty", "fine", "lawsuit", "strike", "recall", "cuts guidance", "slides", "drops", "declines", "selloff",
       "sell-off", "tariff", "war", "concern", "concerns", "pressure", "stake sale", "sells stake", "pledge", "pledged", "resigns", "steps down",
       "rating cut", "delay", "delays", "probe", "tax demand", "usfda observations", "warning letter")
GRAVE = ("fraud", "forensic audit", "insolvency", "bankruptcy", "default on", "defaults", "raid", "raids",
         "arrests", "arrested", "auditor resigns", "resignation of auditor", "resignation of statutory auditor", "sebi bars",
         "sebi order", "show cause notice", "money laundering", "enforcement directorate", "scam", "ban on",
         "import alert", "suspension of trading", "plant shutdown", "explosion", "cbi",
         "promoter exits", "promoter sells entire", "wilful defaulter", "rating cut to d", "delisting", "accounting lapses")


def has(words, text):
    return [w for w in words if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text)]


# The danger is denied or over. That is no reason for a veto.
OVER = re.compile(r"\b(clears?|cleared|clean chit|dismiss\w*|quash\w*|den(?:y|ies|ied)|sets? aside|acquit\w*|no evidence|refutes?|exonerat\w*)\b")
# Views and price talk are not news: targets, tips, chart reading, lists.
TALK = re.compile(r"target price|price target|\btarget\b.{0,20}(rs|₹|upside)|(buy|sell|hold|reduce|neutral|overweight|underweight|outperform) (rating|call|tag)"
                  r"|(stocks?|shares?) to (buy|sell|watch)|\bto buy\b|should you|brokerage|multibagger|price prediction|forecast|outlook for|option chain"
                  r"|share price (live|today|target)|stock price today|52.?week|all.?time high|\b(ema|rsi|macd|support|resistance|breakout)\b"
                  r"|technical (view|analysis|chart)|intraday|compared|valuation|top \d+|\d+ (stocks|shares)|upside|expert"
                  r"|rated (buy|sell|hold)|open interest|share price, |fundamentals|(under|out)performs|analyst|what investors|momentum")
# With one of these a headline is always kept, whatever else it says.
DANGER = re.compile(r"\b(sebi|rbi|court|hc|sc|nclt|tribunal|cbi|ed|police|usfda|blocks?|bans?|banned|halts?|probe|penalty|fined|fraud|(tax|gst|customs|duty) demand|demand (notice|order)s?|lawsuit|sues?|sued|insolvency"
                    r"|defaults?|downgraded? (by|to)|credit rating|pledged?|resigns?|resignation|quits?|steps down|recalls?|warning letter|import alert"
                    r"|stake sale|sells stake|exits?|cuts? (guidance|outlook))\b")
RESULTS = re.compile(r"\b(results?|profit|loss|pat|revenue)\b")
FORUMS = ("reddit", "twitter", "x.com", "quora", "telegram", "youtube", "facebook", "instagram", "stocktwits", "valuepickr", "linkedin")
# Headlines about people, sport and films that share a name with a company.
ELSEWHERE = re.compile(r"\b(nba|nfl|ipl|cricket\w*|football\w*|bowl(s|ed|er|ing)|batt(er|ing)|wickets?|innings|guard|museum|architecture|movie|film|song|album|trailer|aarti)\b")
GROUPS = {"tata", "adani", "bajaj", "reliance", "hdfc", "icici", "aditya", "mahindra", "jsw", "godrej", "hindustan", "bharat", "indian", "india",
          "power", "bank", "oil", "sbi", "axis", "kotak", "union", "united", "general", "national", "state", "max", "sun", "life", "new",
          "punjab", "central", "steel", "coal", "interglobe", "jindal", "torrent", "apollo", "cholamandalam", "l&t", "lic", "the", "one"}


def risky(item):
    """Grave words in a headline, or in a company's own filing."""
    text = (item["title"] + (" " + item.get("text", "") if item.get("source") == "NSE filing" else "")).lower()
    return bool(has(GRAVE, text)) and not OVER.search(text)


def is_talk(item):
    """Is this only a view or price talk? A headline with a danger in it is always kept."""
    text = item["title"].lower()
    if any(f in f"{item.get('source', '')} {item.get('link', '')}".lower() for f in FORUMS):
        return True
    return bool(TALK.search(text)) and not has(GRAVE, text) and not DANGER.search(text) and not RESULTS.search(text)


def opinion(items):
    """{"score": -100 to 100, "grave": [titles]} from the words in the headlines."""
    plus = minus = 0
    grave = []
    for item in items:
        text = item["title"].lower()
        plus += bool(has(GOOD, text))
        minus += bool(has(BAD, text))
        if risky(item):
            grave.append(item["title"])
            minus += 2
    return {"score": round(100 * (plus - minus) / (plus + minus + 2)), "grave": grave[:3], "count": len(items)}


def short_name(name):
    return re.sub(r"\s*\b(Limited|Ltd\.?|\(India\)|Corporation of India)\b\.?", "", name).strip(" .,")


def names(name, symbol):
    """A test whether a headline is about this company, and not about another one of the same group."""
    words = [w for w in re.findall(r"[a-z0-9&]+", short_name(name).lower()) if len(w) > 2][:2]
    need = [words[:1]] if words and words[0] not in GROUPS else [words]
    stems = lambda text: {w[:5] for w in re.findall(r"[a-z0-9&]+", text.lower())}
    return lambda text: bool(stems(text) >= {w[:5] for w in need[0]} and need[0]) or symbol.lower() in re.findall(r"[a-z0-9&-]+", text.lower())


def dated(items, days):
    """Only items with a date inside the last days."""
    first, last = (data.now() - data.timedelta(days=days)).isoformat(), (data.now() + data.timedelta(hours=2)).isoformat()
    return [i for i in items if i["time"] and first <= i["time"] <= last]


def sorted_out(items, days, most, missing):
    """Newest first, without doubles and old ones. Views are left out, and counted."""
    seen, facts, talk = set(), [], []
    # The one with more text wins among doubles.
    for item in sorted(dated(items, days), key=lambda i: (i["source"] != "NSE filing", -len(i.get("text", "")))):
        title = re.sub(r"\s+-\s+[^-]{2,40}$", "", item["title"]) if item["source"] != "NSE filing" else item["title"] + item["text"]
        key = re.sub(r"\W", "", title.lower())[:60]
        if key not in seen:
            seen.add(key)
            (talk if is_talk(item) else facts).append(item)
    # Dangers first when there are too many, so that none is cut off.
    facts = sorted(facts, key=lambda i: (risky(i), bool(DANGER.search(i["title"].lower())), i["time"]), reverse=True)[:most]
    facts.sort(key=lambda i: i["time"], reverse=True)
    return {"items": facts, "talk": [t["title"] for t in talk][:8], "left_out": len(talk), "days": days, "missing": missing, **opinion(facts)}


def about(symbol, name, filed=None, days=14):
    """Dated news and NSE filings about one share. A failing feed gives a shorter list, and says so."""
    items, missing = list((filed or {}).get(data.company_key(name), [])), 0
    short, about_it = short_name(name), names(name, symbol)
    # A name of one word, such as Eternal, can mean anything.
    more = "" if " " in short else " (share OR shares OR company OR NSE OR crore)"
    asked = [lambda: data.google_news(f'"{short}"{more}', days, 20), lambda: data.bing_news(f'"{short}"' + (" share" if more else ""))]
    if days > 3:
        asked.append(lambda: data.google_news(f'"{short}" (SEBI OR fraud OR default OR lawsuit OR resigns OR penalty OR probe OR "stake sale")', days))
    for ask in asked:
        try:
            items += [i for i in ask() if about_it(i["title"]) and not (more and ELSEWHERE.search(i["title"].lower()))]
        except data.DataProblem:
            missing += 1
    return sorted_out(items, days, 14, missing == len(asked))


def topic(words, days=14):
    """News about a fund, or about what an ETF follows."""
    words, missing, items = re.sub(r"[()]", " ", words), 0, []
    wanted = words if "fund" in words.lower() else f"{words} India price"
    for ask in (lambda: data.google_news(wanted, days), lambda: data.bing_news(wanted)):
        try:
            items += ask()
        except data.DataProblem:
            missing += 1
    return sorted_out(items, days, 10, missing == 2)


def market():
    items, missing = [], False
    for words in ("Nifty Sensex stock market today", "RBI OR inflation OR FII Indian stock market",
                  "global markets Fed crude oil India"):
        try:
            items += data.google_news(words, 2, 7)
        except data.DataProblem:
            missing = True
    items = sorted({i["title"]: i for i in items}.values(), key=lambda i: i["time"], reverse=True)
    return {"items": items[:18], "missing": missing, **opinion(items)}
