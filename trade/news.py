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
       "sell-off", "tariff", "war", "concern", "concerns", "pressure", "stake sale")
GRAVE = ("fraud", "forensic audit", "insolvency", "bankruptcy", "default on", "defaults", "raid", "raids", "arrest",
         "arrested", "auditor resigns", "resignation of auditor", "resignation of statutory auditor", "sebi bars",
         "sebi order", "show cause notice", "money laundering", "enforcement directorate", "scam", "ban on",
         "import alert", "suspension of trading", "plant shutdown", "explosion")


def has(words, text):
    return [w for w in words if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text)]


def opinion(items):
    """{"score": -100 to 100, "grave": [titles]} from the words in the headlines."""
    plus = minus = 0
    grave = []
    for item in items:
        text = item["title"].lower()
        plus += bool(has(GOOD, text))
        minus += bool(has(BAD, text))
        if has(GRAVE, text):
            grave.append(item["title"])
            minus += 2
    return {"score": round(100 * (plus - minus) / (plus + minus + 2)), "grave": grave[:3], "count": len(items)}


def short_name(name):
    return re.sub(r"\s*\b(Limited|Ltd\.?|\(India\)|Corporation of India)\b\.?", "", name).strip(" .,")


def about(symbol, name, filed=None, days=7):
    """News and NSE filings about one share, newest first. A failing feed gives a shorter list, and says so."""
    items, missing = list((filed or {}).get(data.company_key(name), []))[:5], False
    words = [w for w in re.findall(r"[a-z0-9&]+", short_name(name).lower()) if len(w) > 2][:2]
    try:
        found = data.google_news(f'"{short_name(name)}" share', days)
        items += [i for i in found if any(w in i["title"].lower() for w in [*words, symbol.lower()])]
    except data.DataProblem:
        missing = True
    seen, out = set(), []
    for item in sorted(items, key=lambda i: i["time"], reverse=True):
        key = re.sub(r"\W", "", item["title"].lower())[:60]
        if key not in seen:
            seen.add(key)
            out.append(item)
    return {"items": out[:12], "missing": missing, **opinion(out[:12])}


def topic(words, days=7):
    """News about a fund, or about what an ETF follows."""
    words, missing, items = re.sub(r"[()]", " ", words), False, []
    try:
        items = data.google_news(words if "fund" in words.lower() else f"{words} India price", days)
    except data.DataProblem:
        missing = True
    items = sorted(items, key=lambda i: i["time"], reverse=True)[:10]
    return {"items": items, "missing": missing, **opinion(items)}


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
