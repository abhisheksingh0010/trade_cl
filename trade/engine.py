"""What the app does by itself: the evening analysis, the watch during the day, and the fresh analysis on request."""
import threading
import time
import traceback

import numpy as np

from . import ai, alerts, backtest, book, data, etfs, funds, improve, news, outlook, rules, skills, store

WORK = threading.Lock()
JOB = {"name": "", "step": "", "part": 0, "error": "", "done": ""}
MEMORY = {}


def tell(step, part):
    JOB.update(step=step, part=round(part))


def start(name, work, *args):
    """Run one long job in the background. Returns False if another one is running."""
    if not WORK.acquire(blocking=False):
        return False

    def go():
        JOB.update(name=name, step="Starting", part=0, error="", done="")
        try:
            work(*args)
            JOB.update(done=data.now().isoformat(timespec="seconds"))
        except data.DataProblem as problem:
            JOB.update(error=str(problem))
        except Exception as error:  # the app must go on, and the user must see it
            traceback.print_exc()
            JOB.update(error=f"Something went wrong in this step: {type(error).__name__}.")
        finally:
            JOB.update(name="", part=100)
            WORK.release()
    threading.Thread(target=go, daemon=True).start()
    return True


def busy():
    return WORK.locked()


def current():
    return rules.checked(store.settings()["rules"])


def limits():
    return {**rules.RISK, "risk_percent": min(max(float(store.settings()["risk_percent"]), 0.1), 1.0)}


def shares():
    """The Nifty 200, and the shares that the user added or holds."""
    known = dict(data.universe())
    extra = {**(store.get("extra") or {})}
    return known, {s: v for s, v in extra.items() if s not in known}


def measures(fresh=False):
    """All measures of the last finished day. Kept in memory until the prices change."""
    main, extra = shares()
    stamp = (data.price_file("^NSEI").stat().st_mtime if data.price_file("^NSEI").exists() else 0, len(extra),
             data.now().date(), data.now().hour >= 16)
    if fresh or MEMORY.get("stamp") != stamp:
        m = rules.Measures(data.load_panel(main))
        wide = rules.Measures(data.load_panel({**main, **extra})) if extra else m
        for table in (m, wide):
            table.basics = np.array([rules.health(data.saved_results(s), sector == "Financial Services")
                                     for s, sector in zip(table.panel.symbols, table.panel.sectors)], dtype=float)
        MEMORY.update(stamp=stamp, m=m, wide=wide)
    return MEMORY["m"], MEMORY["wide"]


def is_etf(symbol):
    return (data.HOME / "etfs.json").exists() and symbol in etfs.listed()


def etf_measures(also=()):
    """The ETFs are measured among themselves. The user's own ones are added."""
    wanted = {s for s in [*also, *book.mine()["held"], *store.settings()["list"]] if is_etf(s)}
    files = [data.price_file(s) for s in ("^NSEI", *sorted(wanted))]
    stamp = (tuple(f.stat().st_mtime if f.exists() else 0 for f in files), tuple(sorted(wanted)), tuple(etfs.chosen()),
             data.now().date(), data.now().hour >= 16)
    if MEMORY.get("etf_stamp") != stamp:
        MEMORY.update(etf_m=etfs.measures(sorted(wanted - set(etfs.chosen()))), etf_stamp=stamp)
    return MEMORY["etf_m"]


def fund_table():
    path = data.HOME / "funds" / "latest.json"
    stamp = path.stat().st_mtime if path.exists() else 0
    if MEMORY.get("fund_stamp") != stamp:
        MEMORY.update(fund_table=funds.load_table(), fund_stamp=stamp)
    return MEMORY["fund_table"]


def name_of(symbol):
    if is_etf(symbol):
        return etfs.listed()[symbol]["name"]
    main, extra = shares()
    return {**main, **extra}.get(symbol, {"name": symbol})["name"]


def money(value):
    """Rupees the Indian way: 1,23,456."""
    whole, sign = f"{abs(value):.0f}" if abs(value) >= 1000 else f"{abs(value):.2f}", "-" if value < 0 else ""
    head, dot, tail = whole.partition(".")
    if len(head) > 3:
        first, rest = head[:-3], head[-3:]
        groups = []
        while first:
            groups.insert(0, first[-2:])
            first = first[:-2]
        head = ",".join([*groups, rest])
    return f"{sign}₹{head}{dot}{tail}"


# ---- the facts about one share -----------------------------------------------------------------------------------

def facts(m, symbol, t=-1):
    """Every measure of one share in plain numbers."""
    i = m.panel.place[symbol]
    get = lambda table, digits=1: None if np.isnan(table[t, i]) else round(float(table[t, i]), digits)
    gain = lambda days: None if len(m.close) <= days or np.isnan(m.close[t - days, i]) else round(
        float(m.close[t, i] / m.close[t - days, i] - 1) * 100, 1)
    score, parts = rules.report(m, t)
    above = bool(m.close[t, i] > m.ma200[t, i])
    kind = int(outlook.pressure(m)[t, i])
    return {"symbol": symbol, "name": name_of(symbol), "sector": m.panel.sectors[i], "day": data.day_text(m.panel.days[t]),
            "price": get(m.close, 2), "change": round(float(m.change[t, i] * 100), 2) if m.change[t, i] == m.change[t, i] else None,
            "ma20": get(m.ma20, 2), "ma50": get(m.ma50, 2), "ma200": get(m.ma200, 2), "rsi": get(m.rsi), "adx": get(m.adx),
            "trend_up": get(m.up), "trend_down": get(m.down), "rs": get(m.rs, 0), "atr": get(m.atr, 2),
            "usual_move": get(m.move, 2), "year_high": get(m.high_year, 2), "near_high": get(m.near), "volume": get(m.volume_ratio, 2),
            "flow": get(m.flow * 100, 0), "season": get(m.season * 100, 2), "deepest": get(m.deepest), "clean": bool(m.clean[t, i]), "turnover": get(m.turnover, 0),
            "gain_month": gain(21), "gain_quarter": gain(63), "gain_year": gain(248),
            "score": round(float(score[i])), "parts": {k: None if np.isnan(v[i]) else round(float(v[i])) for k, v in parts.items()},
            "verdict": rules.verdict(float(score[i]), not above), "above": above, "pressure": kind,
            "pressure_name": outlook.name_of(kind, float(m.near[t, i]) if m.near[t, i] == m.near[t, i] else 0, above)}


def checks(m, symbol, settings, t=-1):
    """Each rule for buying, and whether the share passes it."""
    i, s = m.panel.place[symbol], settings
    at = lambda table: float(table[t, i])
    return [(bool(ok), words) for ok, words in (
        (at(m.close) > at(m.ma50) > at(m.ma200), "Moving averages: price above the 50-day, and that above the 200-day"),
        (at(m.rs) >= s["rs_min"], f"RS: stronger than {at(m.rs):.0f}% of {'ETFs' if is_etf(symbol) else 'shares'} (needs {s['rs_min']}%)"),
        (at(m.adx) >= s["adx_min"] and at(m.up) > at(m.down), f"ADX: trend strength {at(m.adx):.0f}, going {'up' if at(m.up) > at(m.down) else 'down'} (needs {s['adx_min']}, going up)"),
        (s["rsi_min"] <= at(m.rsi) <= s["rsi_max"], f"RSI: {at(m.rsi):.0f} (needs {s['rsi_min']} to {s['rsi_max']})"),
        (at(m.near) >= s["near_high"], f"Near its high: {at(m.near):.0f}% (needs {s['near_high']}%)"),
        (at(m.move) <= s["max_vol"], f"Calm enough: moves {at(m.move):.1f}% a day (at most {s['max_vol']}%)"),
        (at(m.turnover) >= m.least_turnover, "Traded enough to buy and sell easily"),
        (bool(m.clean[t, i]), "Clean prices: no unexplained jump of 25% or more in the last three months"))]


def mood(m, settings):
    """The market in a few facts."""
    allowed, index = rules.mood(m, settings, -1), m.panel.index
    sectors = {}
    with np.errstate(all="ignore"):
        gain = (m.close[-1] / m.close[-64] - 1) * 100
    for sector in set(m.panel.sectors):
        part = gain[[s == sector for s in m.panel.sectors]]
        if (~np.isnan(part)).sum() >= 3:
            sectors[sector] = round(float(np.nanmean(part)), 1)
    world = []
    for code, name in data.INDEXES.items():
        line = m.panel.world.get(code)
        if line is not None and not np.isnan(line[-21]):
            world.append({"name": name, "value": round(float(line[-1]), 2), "month": round(float(line[-1] / line[-21] - 1) * 100, 1)})
    with_trend, broad = bool(index[-1] > m.index_ma200[-1]), m.breadth[-1] >= settings["breadth"]
    why = [words for bad, words in (
        (not with_trend, "The Nifty 50 is below its 200-day average."),
        (not broad, f"Only {m.breadth[-1]:.0f}% of shares are above their 200-day average."),
        (bool(m.spike[-1]), f"Fear has jumped: the India VIX is at {m.vix[-1]:.0f}, far above its usual level."),
        (m.vix[-1] > 28 and not m.spike[-1], f"Fear is high: the India VIX is at {m.vix[-1]:.0f}.")) if bad]
    return {"why": why, "allowed": allowed, "word": {1.0: "Good", 0.5: "Careful", 0.0: "Dangerous"}[allowed],
            "nifty": round(float(index[-1]), 1), "above": bool(index[-1] > m.index_ma200[-1]), "breadth": round(float(m.breadth[-1])),
            "vix": None if np.isnan(m.vix[-1]) else round(float(m.vix[-1]), 1), "world": world,
            "sectors": sorted(sectors.items(), key=lambda x: -x[1]), "day": data.day_text(m.panel.days[-1])}


# ---- how far the rules can be trusted ----------------------------------------------------------------------------

def proof(m, settings):
    """The rules on old prices, next to doing nothing clever. Kept until the rules or the day change."""
    key = [sorted(settings.items()), limits(), [backtest.SLIP, backtest.charges(10000, "buy")], len(m.panel.repairs), data.day_text(m.panel.days[-1])]
    known = store.get("proof")
    if known and known["key"] == store.json.loads(store.json.dumps(key)):
        return known
    total, recent = len(m.panel.days), len(m.panel.days) - improve.EXAM_DAYS
    out = {"key": key, "parts": []}
    for words, a, b in (("All years", 252, total), ("Last two years", recent, total)):
        mine = backtest.run(m, settings, a, b, limits(), float(store.settings()["capital"]))
        same = backtest.same_shares(m, a, b)
        out["parts"].append({"name": words, "from": data.day_text(m.panel.days[a]), "rules": backtest.summary(mine),
                             "nifty": backtest.measure(m.panel.index[a:b]), "same": backtest.measure(same)})
        if a == 252:
            pick = np.unique(np.linspace(0, b - a - 1, 260).astype(int))
            base = mine["curve"][0]
            out["line"] = [[data.day_text(m.panel.days[a + j]), round(float(mine["curve"][j] / base * 100), 1),
                            round(float(m.panel.index[a + j] / m.panel.index[a] * 100), 1)] for j in pick]
            out["trades"] = [{**x, "bought": data.day_text(x["bought"]), "sold": data.day_text(x["sold"])} for x in mine["trades"][-40:]]
    store.put("proof", out)
    return store.get("proof")


def trust():
    """May these rules be used with real money? Every line must be met."""
    known, done = store.get("proof"), book.record(book.practice())
    if not known:
        return {"ready": False, "tests": []}
    recent, every = known["parts"][1], known["parts"][0]
    tests = [(recent["rules"]["year"] > 0, f"Made money in the last two years of old prices ({recent['rules']['year']:+.1f}% a year)"),
             (recent["rules"]["fall"] < recent["nifty"]["fall"] + 2,
              f"Fell less than the Nifty 50 in the last two years ({recent['rules']['fall']:.0f}% against {recent['nifty']['fall']:.0f}%)"),
             (every["rules"]["year"] > 0 and every["rules"]["profit_factor"] > 1.2, f"Made money over all years ({every['rules']['year']:+.1f}% a year)"),
             (done["trades"] >= 30, f"At least 30 finished practice trades ({done['trades']} so far)"),
             (done["trades"] >= 30 and done["gain"] > 0, "Practice trades made money after costs")]
    return {"ready": all(ok for ok, _ in tests), "tests": [[bool(ok), words] for ok, words in tests]}


# ---- the analysis ------------------------------------------------------------------------------------------------

def load(all_steps=True, part=40):
    """Get everything new. Returns what could not be had."""
    missing = []
    tell("Loading the list of shares", 2)
    main = data.universe(refresh=all_steps)
    _, extra = shares()
    failed = data.update_all([*main, *extra], lambda done, total: tell(f"Loading prices, {done} of {total}", 2 + part * .6 * done / total))
    if failed:
        missing.append(f"No new prices for {', '.join(failed[:6])}{' and others' if len(failed) > 6 else ''}.")
    for words, work, where in (("who takes shares home (delivery)", data.delivery, .8), ("big deals", data.big_deals, .9),
                               ("dates of results", data.result_dates, .95)):
        tell(f"Loading {words}", part * where)
        try:
            work()
        except (data.DataProblem, ValueError, KeyError):
            missing.append(f"Could not load {words}.")
    tell("Loading the results of the companies", part * .97)
    data.all_results([*main, *extra])
    return missing


def days_to_results(symbol, dates):
    when = dates.get(data.company_key(name_of(symbol)))
    return (data.date.fromisoformat(when) - data.now().date()).days if when else None


def articles(found):
    """The dated texts that an AI may use, and nothing else."""
    return [{"date": n["time"][:10], "source": n["source"], "title": n["title"], "text": n.get("text", "")[:400], "link": n["link"]}
            for n in found["items"]]


def study(m, symbol, settings, filed, dates, with_ai=True):
    """News, results and AI views on one share, put together as one decision."""
    f, etf = facts(m, symbol), is_etf(symbol)
    f["news"] = news.topic(f["sector"]) if etf else news.about(symbol, f["name"], filed)
    try:
        f["results"] = None if etf else data.company_results(symbol)
    except data.DataProblem:
        f["results"] = None
    f["results_in"] = days_to_results(symbol, dates)
    f["results_due"] = data.results_due((f["results"] or {}).get("quarter")) if f["results_in"] is None else None
    f["ranges"] = {str(h): outlook_of(m, h).of(f["price"], f["usual_move"], f["pressure"], f["above"]) for h in (5, 20, 60)
                   } if f["usual_move"] else {}
    views, problems = [], []
    if with_ai and ai.active():
        brief = {k: f[k] for k in ("name", "sector", "day", "price", "ma50", "ma200", "rsi", "adx", "rs", "usual_move", "near_high",
                                   "gain_month", "gain_quarter", "gain_year", "pressure_name", "season", "results", "results_in", "results_due")}
        brief["notes"] = ("rs = stronger than this percent of 200 shares. season = usual extra percent for the sector in the coming month. "
                          "results_in = days until the next results, if announced. results_due = last day by law for them. "
                          "Results come every quarter.")
        if etf:
            brief = {k: v for k, v in brief.items() if "results" not in k} | {
                "type": "etf", "follows": f["sector"], "price_above_worth_percent": etfs.premiums(m).get(symbol)}
        views, problems = ai.everyone(brief, articles(f["news"]))
    f.update(views=views, ai_problems=problems, ai=ai.together(views))
    return f


def outlook_of(m, horizon):
    if not hasattr(m, "ranges"):
        m.ranges = {}
    if horizon not in m.ranges:
        m.ranges[horizon] = outlook.Ranges(m, horizon)
    return m.ranges[horizon]


def sized(capital, price, stop, part, most_in_one):
    """(shares, loss at the stop-loss, money needed), if the highest allowed price is paid and with all costs."""
    n = rules.shares_to_buy(capital, capital, price, stop, part, most_in_one)
    loss = lambda n: n * (price - stop) + backtest.charges(n * price, "buy") + backtest.charges(n * stop, "sell") if n else 0.0
    while n and loss(n) > capital * part / 100:
        n -= 1
    return n, round(loss(n), 2), round(n * price, 2)


def doubt(f):
    """News and AI can only make a trade smaller. Returns the reason to take half, or an empty text."""
    if f["ai"] == "caution":
        return f"Half the size: {ai.worst(f['views'], 'caution')}"
    if f["news"]["grave"]:  # an AI read it and found no danger for the company itself; stay careful all the same
        return f"Half the size: look at this headline: {f['news']['grave'][0]}"
    if f["news"]["missing"] or f["ai_problems"] and not f["views"]:
        return "Half the size: the news could not be checked today."
    sure = [v["confidence"] for v in f["views"]]
    if sure and min(sure) < 50:
        return f"Half the size: the AI is only {min(sure)}% sure that it read the news rightly."
    if f["news"]["score"] < -15 or any(v["news"] < -15 for v in f["views"]):
        return "Half the size: the news is rather bad."
    return ""


def risk_now(m, settings):
    """The part of the money, in percent, that one new trade may lose today."""
    slower = rules.brake_of([c[1] for c in book.practice()["curve"]])  # trade smaller after losses
    return limits()["risk_percent"] * (rules.mood(m, settings, -1) or 0.5) * slower


def trade_ideas(m, settings, held, filed, dates, most=8, say=lambda n, total: None):
    """The best trades for the next morning, and those that were turned down with the reason."""
    fit, score = rules.signals(m, settings)
    allowed, limit, wanted = rules.mood(m, settings, -1), limits(), store.settings()
    capital, out = float(wanted["capital"]), []
    order = [i for i in np.argsort(-np.where(fit[-1], score[-1], -1), kind="stable") if fit[-1, i]]
    sectors = [m.panel.sectors[m.panel.place[s]] for s in held if s in m.panel.place]
    for count, i in enumerate(order[:most]):
        symbol = m.panel.symbols[i]
        say(count, min(len(order), most))
        f = study(m, symbol, settings, filed, dates)
        stop, target = rules.plan(f["price"], float(m.atr[-1, i]), settings)
        half, up_to = doubt(f), f["price"] * (1 + limit["gap_percent"] / 100)
        part = round(risk_now(m, settings) * (0.5 if half else 1), 4)
        n, loss, cost = sized(capital, up_to, stop, part, limit["most_in_one"])
        reason, state = "", "buy"
        if f["news"]["grave"] and not f["views"]:
            state, reason = "no", f"Serious news: {f['news']['grave'][0]}"
        elif f["ai"] == "reject":
            state, reason = "no", f"Serious news: {ai.worst(f['views'], 'serious')}"
        elif not allowed:
            state, reason = "wait", "The market is dangerous now. The rules make no new trades."
        elif f["results_in"] is not None and 0 <= f["results_in"] <= 5:
            state, reason = "wait", f"Results come in {f['results_in']} days. Prices can jump either way."
        elif symbol in held:
            state, reason = "wait", "Already in the practice trades."
        elif sectors.count(f["sector"]) >= limit["most_in_sector"]:
            state, reason = "wait", f"There are already {limit['most_in_sector']} trades in {f['sector']}."
        elif len(sectors) >= limit["most_trades"]:
            state, reason = "wait", "The practice book is full."
        elif not n:
            state, reason = "wait", "One share costs more than the limit for one trade."
        if state == "buy":
            sectors.append(f["sector"])
        out.append({**f, "state": state, "reason": reason, "stop": round(stop, 2), "target": round(target, 2), "n": n,
                    "risk_percent": part, "buy_up_to": round(up_to, 2), "half": half,
                    "loss_at_stop": loss, "cost": cost,
                    "checks": checks(m, symbol, settings), "rank": round(float(score[-1, i]))})
    return out


def rushing(m):
    """Shares with heavy buying or selling now, with big deals and how much was taken home."""
    marks, state = outlook.rushes(m), outlook.pressure(m)
    path = data.HOME / "delivery.json"
    taken = store.json.loads(path.read_text()) if path.exists() else {}
    path = data.HOME / "deals.json"
    deals = store.json.loads(path.read_text()) if path.exists() else []
    since = data.day_text(m.panel.days[-10])
    rows = []
    for symbol, i in m.panel.place.items():
        recent = marks[-10:, i]
        own = [d for d in deals if d["symbol"] == symbol and d["day"] >= since]
        if not recent.any() and not own:
            continue
        f = facts(m, symbol)
        home = [v[symbol][0] for d, v in sorted(taken.items()) if symbol in v]
        net = sum(d["quantity"] * d["price"] * (1 if d["side"] == "buy" else -1) for d in own)
        kind = int(state[-1, i]) or int(np.sign(net))
        last = np.flatnonzero(recent)
        rows.append({**{k: f[k] for k in ("symbol", "name", "sector", "price", "change", "volume", "near_high", "rsi", "verdict", "score")},
                     "kind": kind, "what": outlook.name_of(kind, f["near_high"] or 0, f["above"]),
                     "buying": int((recent > 0).sum()), "selling": int((recent < 0).sum()),
                     "last": data.day_text(m.panel.days[len(m.panel.days) - 10 + last[-1]]) if len(last) else own[-1]["day"],
                     "home": round(float(np.mean(home[-5:])), 1) if home else None,
                     "home_usual": round(float(np.mean(home[:-5])), 1) if len(home) > 15 else None,
                     "deals": own[-6:], "net": round(net / 1e7, 1),
                     "range": outlook_of(m, 20).of(f["price"], f["usual_move"], f["pressure"], f["above"]) if f["usual_move"] else None})
    rows.sort(key=lambda r: (abs(r["buying"] - r["selling"]), r["last"], r["volume"] or 0), reverse=True)
    return [r for r in rows if r["kind"]]


def analyse(reload=True, start_part=0, end_part=100):
    """The full evening analysis."""
    span = end_part - start_part
    missing = load(all_steps=data.now().weekday() == 0 or start_part > 0) if reload else []
    say = lambda words, part: tell(words, start_part + span * part / 100)
    say("Working out the measures", 42)
    m, wide = measures(fresh=True)
    settings, limit = current(), limits()
    with store.LOCK:
        for kind, row in book.advance(wide, settings, limit):
            practice_alert(kind, row)
        for kind, row in book.advance_mine(wide, settings):
            mine_alert(kind, row)
    say("Testing the rules on old prices", 46)
    proof(m, settings)
    say("Checking the price ranges", 50)
    ranges = {str(h): outlook.exam(m, h) for h in (5, 20, 60)}
    say("Reading the news of the market", 55)
    try:
        filed = data.filings()
    except data.DataProblem:
        filed = {}
        missing.append("NSE's announcements could not be loaded.")
    path = data.HOME / "results.json"
    dates = store.json.loads(path.read_text()) if path.exists() else {}
    market = news.market()
    practice = book.practice()
    ideas = trade_ideas(m, settings, practice["held"], filed, dates,
                        say=lambda n, total: say(f"Studying trade {n + 1} of {total}", 60 + 28 * n / max(total, 1)))
    for words, work, part in (("ETFs", lambda: analyse_etfs(reload or start_part > 0), 90), ("mutual funds", lambda: missing.extend(analyse_funds(
            reload or start_part > 0, lambda done, total: say(f"Loading mutual funds, month {done} of {total}", 92 + 3 * done / total))), 92)):
        say(f"Studying {words}", part)
        try:
            work()
        except (data.DataProblem, OSError, ValueError, KeyError, IndexError) as problem:
            traceback.print_exc()
            missing.append(f"The report on {words} could not be made." + (f" {problem}" if isinstance(problem, data.DataProblem) else ""))
    say("Writing the report", 96)
    everyone = sorted((facts(m, s) for s in m.panel.symbols if not np.isnan(m.ma200[-1, m.panel.place[s]])), key=lambda f: -f["score"])
    report = {"time": data.now().isoformat(timespec="minutes"), "day": data.day_text(m.panel.days[-1]), "mood": mood(m, settings),
              "market_news": market, "ideas": ideas, "price_check": data.price_check(m.panel), "shares": everyone, "rushing": rushing(m), "after": outlook.after_rushes(m),
              "range_exam": ranges, "missing": missing, "ai": [ai.CHOICES[k][0] for k in ai.active()]}
    old = store.get("report")
    with store.LOCK:
        practice = book.practice()
        practice["orders"] = [{k: i[k] for k in ("symbol", "price", "stop", "target", "risk_percent")} | {
            "mark": [report["day"], i["price"]]} for i in ideas if i["state"] == "buy"]
        store.put("practice", practice)
        store.put("report", report)
    idea_alerts(report, old)
    return report


# ---- ETFs and mutual funds ---------------------------------------------------------------------------------------

def analyse_etfs(refresh=True):
    """The report on ETFs, and the stop-losses of the user's own ones."""
    if refresh:
        etfs.update([s for s in [*book.mine()["held"], *store.settings()["list"]]])
    m, settings = etf_measures(), current()
    with store.LOCK:
        for kind, row in book.advance_mine(m, settings):
            mine_alert(kind, row)
    fit, _ = rules.signals(m, settings)
    rows, known, above = [], etfs.listed(), etfs.premiums(m)
    for symbol, i in m.panel.place.items():
        if np.isnan(m.ma200[-1, i]):
            continue
        f = facts(m, symbol)
        rows.append({**{k: f[k] for k in ("symbol", "name", "sector", "price", "change", "gain_month", "gain_quarter", "gain_year", "rs",
                                          "rsi", "adx", "score", "verdict", "pressure", "pressure_name")},
                     "turnover": round(float(m.turnover[-1, i]), 1), "premium": above.get(symbol),
                     "sort": known[symbol]["sort"], "buy": bool(fit[-1, i]),
                     "others": sum(v["sector"].upper() == f["sector"].upper() for v in known.values()) - 1,
                     "range": outlook_of(m, 20).of(f["price"], f["usual_move"], f["pressure"], f["above"])})
    store.put("etf_report", {"day": data.day_text(m.panel.days[-1]), "time": data.now().isoformat(timespec="minutes"),
                             "rows": sorted(rows, key=lambda r: -r["score"]), "exam": outlook.exam(m, 20), "price_check": data.price_check(m.panel),
                             "proof": etfs.proof(m, settings, limits(), float(store.settings()["capital"]))})


def analyse_funds(refresh=True, say=lambda done, total: None):
    """The report on mutual funds, and a warning if one of the user's funds became weak. Returns what is missing."""
    missing = funds.update(say) if refresh else []
    table, weights = fund_table(), funds.checked(store.settings()["fund_weights"])
    rows = funds.report(table, weights)
    key = [sorted(weights.items()), table.months[-1], len(table.months)]
    old = store.get("fund_report") or {}
    exam = old["exam"] if old.get("key") == store.json.loads(store.json.dumps(key)) else funds.Past(table).exam(weights)
    report = {"key": key, "time": data.now().isoformat(timespec="minutes"), "day": max(r["day"] for r in rows), "rows": rows,
              "exam": exam, "months": len(table.months)}
    store.put("fund_report", report)
    with store.LOCK:
        mine, now = store.get("my_funds") or {}, {str(r["code"]): r for r in rows}
        for code, h in mine.items():
            r = now.get(code)
            if r and r["verdict"] == "bad" and h.get("verdict") not in ("bad", None):
                alerts.send("fund", f"Your fund became weak: {r['name']}",
                            f"It is now among the lowest 30% of funds of its kind ({r['kind']}). Do not hurry: one weak year says "
                            "little. Look at the reason, the exit charge and the tax first.", key=f"f{code}{table.months[-1]}")
            if r:
                h["verdict"] = r["verdict"]
        store.put("my_funds", mine)
    return missing


def study_fund(code):
    """News, cost and the AI's view on one mutual fund."""
    table, report = fund_table(), store.get("fund_report") or {"rows": []}
    f = next((dict(r) for r in report["rows"] if r["code"] == code), None)
    if not f:
        raise data.DataProblem("This fund is not known.")
    f["news"] = news.topic(f["name"], 30)
    known = funds.costs_of(f["house"])
    f["cost"] = known.get(funds.plain_name(f["name"]))
    views, problems = [], []
    if ai.active():
        brief = {k: f[k] for k in ("name", "house", "kind", "peers", "year1", "year3", "year5", "steady", "fall", "wild", "score", "verdict", "cost")}
        brief.update(type="fund", past_of_this_kind=funds.one(table, code)["past"],
            notes="year1, year3, year5 = gain in percent a year. steady = percent of 12-month periods in which it beat the middle fund of "
                  "its kind. fall = deepest fall in three years. score = place among funds of its kind, 100 is best. cost = percent a year.")
        views, problems = ai.everyone(brief, articles(f["news"]))
    return {**f, "views": views, "ai": ai.together(views, "opinion"), "ai_problems": problems, "time": data.now().isoformat(timespec="minutes")}


def practice_alert(kind, row):
    s = row["symbol"]
    if kind == "buy":
        alerts.send("practice", f"Practice: bought {s}", f"{row['n']} shares at {money(row['entry'])}. Stop-loss {money(row['stop'])}.", s, f"pb{s}{row['day']}")
    elif kind == "sell":
        alerts.send("practice", f"Practice: sold {s} ({row['why']})", f"Result {money(row['gain'])} after costs.", s, f"ps{s}{row['sold']}")
    else:
        alerts.send("practice", f"Practice: {s} not bought", "It opened too far above the planned price.", s, f"pk{s}{row['mark'][0]}")


def mine_alert(kind, row):
    s = row["symbol"]
    if kind == "raise":
        alerts.send("stop", f"Raise the stop-loss of {s}", f"From {money(row['old'])} to {money(row['stop'])}. Change it with your broker too.", s, f"mr{s}{row['seen']}")
    else:
        alerts.send("exit", f"Sell {s}: {row['leave']}", "The rules say to leave this trade in the morning.", s, f"ml{s}{row['seen']}")


def idea_alerts(report, old):
    ready = trust()["ready"]
    note = "" if ready else "\nPractice only: these rules have not yet earned trust for real money."
    for i in report["ideas"]:
        if i["state"] == "buy":
            target = f"Target {money(i['target'])}." if i["target"] else "No fixed target: the stop-loss follows the price up."
            alerts.send("buy", f"Buy idea: {i['symbol']}", f"{i['name']}\nBuy at the open, up to {money(i['buy_up_to'])}. Stop-loss {money(i['stop'])}. {target}\n"
                        f"{i['n']} shares, about {money(i['cost'])}. Loss at the stop-loss: about {money(i['loss_at_stop'])}.{note}", i["symbol"], f"b{i['symbol']}{report['day']}")
    if old and old["mood"]["word"] != report["mood"]["word"]:
        alerts.send("market", f"Market mood: {report['mood']['word']}", {
            "Good": "The rules may trade with full risk.", "Careful": "The rules trade with half the risk.",
            "Dangerous": "The rules make no new trades."}[report["mood"]["word"]], key=f"m{report['day']}")


# ---- the watch during the day ------------------------------------------------------------------------------------

def market_open(at=None):
    at = at or data.now()
    return at.weekday() < 5 and 9 * 60 + 15 <= at.hour * 60 + at.minute <= 15 * 60 + 32


def watch():
    """Look at live prices of open trades and of today's ideas, and warn in time."""
    report, today = store.get("report"), data.now().date().isoformat()
    for source, held in (("", book.mine()["held"]), ("Practice: ", book.practice()["held"])):
        for symbol, h in held.items():
            try:
                q = data.quote(symbol)
            except data.DataProblem:
                continue
            if q["day"] != today:
                continue  # a holiday
            since = h.get("at") if h["day"] == today else None  # only prices after the user's own purchase count
            last = (h.get("mark") or [0, 0])[1]
            if last and not 1 - data.JUMP < q["price"] / last < 1 + data.JUMP:
                alerts.send("odd", f"{source}{symbol}: look at the price now", f"The free price jumped from {money(last)} to {money(q['price'])}. That is a split, a "
                            "fault, or real trouble. Check it with your broker. If the fall is real, sell.", symbol, f"o{source[:1]}{symbol}{today}")
                continue
            bars = [b for b in q["bars"] if (not since or b["time"] > since) and b["low"] > q["price"] * (1 - data.JUMP)
                    and b["high"] < q["price"] * (1 + data.JUMP)]  # a single wrong price must not ring the alarm
            low, high = min([b["low"] for b in bars] + [q["price"]]), max([b["high"] for b in bars] + [q["price"]])
            live(symbol, h, q["price"], low, high, source, today)
            remember(symbol, q)
    for i in (report or {}).get("ideas", []):
        if i["state"] != "buy" or report["day"] >= today:
            continue
        try:
            q = data.quote(i["symbol"])
        except data.DataProblem:
            continue
        remember(i["symbol"], q)
        if q["day"] == today and data.now().hour < 11:
            if q["open"] > i["buy_up_to"]:
                alerts.send("skip", f"Do not buy {i['symbol']} today", f"It opened at {money(q['open'])}, too far above the plan.", i["symbol"], f"k{i['symbol']}{today}")
            elif i["stop"] < q["price"] <= i["buy_up_to"]:
                alerts.send("buy", f"{i['symbol']} is in the buying range", f"Now {money(q['price'])}. Buy up to {money(i['buy_up_to'])}, stop-loss {money(i['stop'])}."
                            + ("" if trust()["ready"] else "\nPractice only for now."), i["symbol"], f"r{i['symbol']}{today}")


def live(symbol, h, price, low, high, source, today):
    """The warnings for one open trade."""
    key = f"{source[:1]}{symbol}{today}"
    gain = (price / h["entry"] - 1) * 100
    if low <= h["stop"]:
        alerts.send("exit", f"{source}{symbol} hit its stop-loss: sell", f"Now {money(price)}, stop-loss {money(h['stop'])}. Result about {gain:+.1f}%.", symbol, f"s{key}")
    elif h.get("target") and high >= h["target"]:
        alerts.send("target", f"{source}{symbol} reached its target", f"Now {money(price)}. Take the profit of about {gain:+.1f}%.", symbol, f"t{key}")
    elif not source and price <= h["stop"] * 1.015:
        alerts.send("near", f"{symbol} is close to its stop-loss", f"Now {money(price)}, stop-loss {money(h['stop'])}.", symbol, f"n{key}")


def remember(symbol, q):
    with store.LOCK:
        known = store.get("quotes") or {}
        known[symbol] = {"price": q["price"], "time": q["time"]}
        store.put("quotes", known)


READ = set()  # headlines that an AI has checked already


def watch_news():
    """Serious news about shares that the user or the practice book holds."""
    today = data.now().date().isoformat()
    try:
        filed = data.filings()
    except data.DataProblem:
        filed = {}
    for symbol in {**book.mine()["held"], **book.practice()["held"]}:
        if is_etf(symbol):
            continue  # news about a whole market names many companies
        found = news.about(symbol, name_of(symbol), filed, days=1)
        for title in found["grave"][:1]:
            if (symbol, title) in READ:
                continue
            READ.add((symbol, title))
            views, _ = ai.everyone({"name": name_of(symbol)}, articles(found)) if ai.active() else ([], [])
            if ai.together(views) == "approve":
                continue  # the word was there, but not about a danger for this company
            title = ai.worst(views, "serious") or ai.worst(views, "caution") or title
            alerts.send("news", f"Serious news about {symbol}", f"{title}\nRead it, and think about selling.", symbol, f"g{symbol}{today}")


def clock():
    """Runs for as long as the app does."""
    last_watch = last_news = last_try = 0.0
    while True:
        try:
            wanted, at = store.settings(), data.now()
            if wanted["watch"]:
                if market_open(at) and time.time() - last_watch > 240:
                    last_watch = time.time()
                    watch()
                    alerts.resend()
                if 8 <= at.hour < 22 and time.time() - last_news > 3600:
                    last_news = time.time()
                    watch_news()
                if due(at) and time.time() - last_try > 1800:
                    last_try = time.time()
                    start("Evening analysis", analyse)
        except Exception:
            traceback.print_exc()
        time.sleep(20)


def due(at):
    """Is there a finished trading day that was not studied yet?"""
    report = store.get("report")
    if not report:
        return False  # the user starts the first one
    day = at.date()
    if at.hour * 60 + at.minute < 16 * 60 + 15:
        day -= data.timedelta(days=1)
    while day.weekday() > 4:
        day -= data.timedelta(days=1)
    return report["day"] < day.isoformat() and (report["time"][:10] < at.date().isoformat() or (
        at.hour >= 16 and report["time"][11:13] < "16"))


# ---- section two: the fresh analysis -----------------------------------------------------------------------------

def fresh():
    """Start again from nothing: new data, news and ideas. Better rules replace the old ones only after the exam."""
    before = store.get("report")
    missing = load(True, 20)
    tell("Looking for new trading skills on GitHub", 21)
    found = skills.find()
    m, _ = measures(fresh=True)
    settings = current()
    tell("Reading the news of the market", 24)
    market, now_mood = news.market(), mood(m, settings)
    tell("Learning ideas from the new skills", 27)
    brief = {**{k: now_mood[k] for k in ("word", "above", "breadth", "vix")}, "best_sectors": now_mood["sectors"][:4],
             "news": [n["title"] for n in market["items"][:10]]}
    ideas, notes = skills.ideas(found, brief, settings)
    rounds = store.get("rounds") or []
    result = improve.search(m, settings, [i["settings"] for i in ideas], seed=len(rounds) + 1,
                            tell=lambda done, total: tell(f"Testing rules on ten years of prices, {done} of {total}", 32 + 38 * done / total))
    half_year = (data.now() - data.timedelta(days=180)).isoformat()
    exams = sum(1 for r in rounds if r["time"] > half_year)  # these used nearly the same exam years
    good, why = improve.better(result, exams)
    changed = {k: [settings[k], v] for k, v in result["best"].items() if settings[k] != v} if good else {}
    good = good and bool(changed)
    from_ideas = [i for i in ideas if rules.checked(i["settings"]) == result["best"]]
    if good:
        store.change_settings(rules=result["best"])
    tell("Testing the score of mutual funds", 70)
    try:
        for_funds = funds.search(fund_table(), store.settings()["fund_weights"], seed=len(rounds) + 1)
        if for_funds["better"]:
            store.change_settings(fund_weights=for_funds["new_weights"])
    except data.DataProblem as problem:
        for_funds = None
        notes.append(str(problem))
    report = analyse(reload=False, start_part=72, end_part=99)
    was = {f["symbol"] for f in (before or {}).get("shares", []) if f["verdict"] == "good"}
    is_ = {f["symbol"] for f in report["shares"] if f["verdict"] == "good"}
    rounds.append({
        "time": data.now().isoformat(timespec="minutes"), "funds": for_funds, "kept": not good, "why": why, "changed": changed, "old_rules": settings,
        "new_rules": result["best"] if good else settings, "tried": result["tried"], "now_exam": result["now_exam"],
        "best_exam": result["best_exam"], "honest": result["honest"], "exam_from": data.day_text(m.panel.days[result["exam_start"]]),
        "exams_before": exams, "skills": found, "ideas": [{k: i[k] for k in ("change", "why", "from")} for i in ideas],
        "from_idea": from_ideas[0]["from"] if good and from_ideas else "", "notes": notes + missing,
        "mood_before": (before or {}).get("mood", {}).get("word"), "mood": report["mood"]["word"], "news": market["score"],
        "now_good": sorted(is_ - was)[:12] if before else [], "no_longer_good": sorted(was - is_)[:12]})
    store.put("rounds", rounds[-30:])
    alerts.send("fresh", "Fresh analysis is ready", ("Better rules were found and are in use. " if good else "The old rules stay. ") + why)


def go_back(number):
    """Use the rules from before a fresh analysis again."""
    rounds = store.get("rounds") or []
    if not 0 <= number < len(rounds):
        raise data.DataProblem("This analysis is not known.")
    before = rounds[number]
    store.change_settings(rules=before["old_rules"], **({"fund_weights": before["funds"]["old_weights"]} if before.get("funds") else {}))
