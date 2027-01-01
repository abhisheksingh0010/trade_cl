import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from tests.market import panel
from trade import ai, alerts, backtest, book, data, engine, improve, news, outlook, rules, skills, store, web

PANEL = panel()
M = rules.Measures(PANEL)


class Case(unittest.TestCase):
    """Each test has its own empty data folder, and no test may use the internet."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (mock.patch.object(data, "HOME", Path(folder.name)),
                      mock.patch("urllib.request.urlopen", side_effect=AssertionError("internet")),
                      mock.patch.object(data, "fetch", side_effect=data.DataProblem("no internet")),
                      mock.patch.object(ai, "send", side_effect=AssertionError("internet"))):
            patch.start()
            self.addCleanup(patch.stop)


class Rules(Case):
    def test_no_rule_looks_ahead(self):
        """What the rules say on a day must be the same when later days are not known yet."""
        for end in (500, 701):
            early = rules.Measures(PANEL.upto(end))
            fit, score = rules.signals(early, rules.START)
            whole_fit, whole_score = rules.signals(M, rules.START)
            np.testing.assert_array_equal(fit[-1], whole_fit[end - 1])
            np.testing.assert_allclose(score[-1], whole_score[end - 1], rtol=1e-8)
            self.assertEqual(rules.mood(early, rules.START, -1), rules.mood(M, rules.START, end - 1))
            np.testing.assert_array_equal(outlook.pressure(early)[-1], outlook.pressure(M)[end - 1])
            np.testing.assert_allclose(rules.report(early, -1)[0], rules.report(M, end - 1)[0], rtol=1e-8)

    def test_stop_never_goes_down(self):
        self.assertEqual(rules.next_stop(100, 101, 10, rules.START), 100)
        self.assertGreater(rules.next_stop(100, 300, 10, rules.START), 100)

    def test_size_keeps_the_loss_small(self):
        n = rules.shares_to_buy(100000, 100000, 200, 180, 0.5, 10)
        self.assertEqual(n, 25)
        self.assertLessEqual(rules.shares_to_buy(100000, 100000, 200, 199, 0.5, 10) * 200, 10000)
        self.assertEqual(rules.shares_to_buy(100000, 150, 200, 180, 0.5, 10), 0)

    def test_settings_stay_inside_the_allowed_choices(self):
        wild = rules.checked({"stop_atr": 500, "rs_min": "abc", "risk_percent": 50})
        self.assertEqual(set(wild), set(rules.SETTINGS))
        for name, value in wild.items():
            self.assertIn(value, rules.SETTINGS[name][1])

    def test_costs_are_taken(self):
        self.assertGreater(backtest.charges(10000, "sell"), 10)
        self.assertGreater(backtest.charges(10000, "buy"), 10)

    def test_split_is_not_a_crash(self):
        fields = {f: getattr(PANEL, f).copy() for f in data.FIELDS}
        for f in ("open", "high", "low", "close"):
            fields[f][600:, 3] /= 2
        data.mend(fields, PANEL.index)
        change = fields["close"][600, 3] / fields["close"][599, 3]
        self.assertGreater(change, 0.9)
        np.testing.assert_allclose(fields["close"][:, 4], PANEL.close[:, 4])

    def test_real_crash_during_the_day_stays(self):
        fields = {f: getattr(PANEL, f).copy() for f in data.FIELDS}
        for f in ("high", "low", "close"):
            fields[f][600:, 3] /= 2
        fields["open"][601:, 3] /= 2
        data.mend(fields, PANEL.index)
        self.assertLess(fields["close"][600, 3] / fields["close"][599, 3], 0.6)

    def test_ranges_hold_about_as_often_as_they_say(self):
        found = outlook.exam(M, 20, 300)
        self.assertTrue(65 < found["inside"] < 93, found)
        levels = outlook.Ranges(M, 20).of(100, 2, 0, True)
        self.assertEqual(levels, sorted(levels))

    def test_results_are_due_by_law(self):
        day = data.date.fromisoformat
        self.assertEqual(data.results_due("2026-09-30", day("2027-01-02")), "2027-02-14")
        self.assertIsNone(data.results_due("2026-12-31", day("2027-01-20")))
        self.assertEqual(data.results_due("2026-12-31", day("2027-04-20")), "2027-05-30")


class Practice(Case):
    def test_same_steps_as_the_test_on_old_prices(self):
        """Practice money, moved on day by day, must give the same trades as the test on old prices."""
        store.change_settings(capital=1000000)
        start, end, limits = 400, 620, rules.RISK
        test = backtest.run(M, rules.START, start, end, limits, 1000000.0)
        for t in range(start, end):
            m = rules.Measures(PANEL.upto(t + 1))
            book.advance(m, rules.START, limits)
            now = book.practice()
            fit, score = rules.signals(m, rules.START)
            allowed = rules.mood(m, rules.START, -1) * rules.brake_of([c[1] for c in now["curve"]])
            now["orders"] = []
            for i in np.argsort(-np.where(fit[-1], score[-1], -1), kind="stable"):
                if fit[-1, i] and allowed and PANEL.symbols[i] not in now["held"]:
                    price = float(m.close[-1, i])
                    stop, target = rules.plan(price, float(m.atr[-1, i]), rules.START)
                    now["orders"].append({"symbol": PANEL.symbols[i], "price": price, "stop": stop, "target": target,
                                          "risk_percent": limits["risk_percent"] * allowed, "mark": [now["day"], price]})
            store.put("practice", now)
        final = book.practice()
        self.assertGreater(len(final["closed"]), 5)
        mine = {(c["symbol"], c["bought"]) for c in final["closed"]}
        other = {(x["symbol"], data.day_text(x["bought"])) for x in test["trades"]}
        self.assertGreater(len(mine & other) / len(mine), 0.5)
        self.assertLess(abs(final["curve"][-1][1] / test["curve"][-1] - 1), 0.06)

    def hold(self, **more):
        symbol, last = PANEL.symbols[0], data.day_text(PANEL.days[-1])
        price = float(M.close[-1, 0])
        return {"symbol": symbol, "n": 10, "entry": price, "stop": price * .9, "target": 0, "top": price, "risk": price, "day": last,
                "count": 0, "leave": "", "seen": last, "mark": [last, price], **more}

    def test_split_changes_an_open_trade(self):
        row = self.hold()
        twice = panel()
        twice.close[-1, 0] /= 2
        entry = row["entry"]
        book.fit_split(row, twice)
        self.assertEqual(row["n"], 20)
        self.assertAlmostEqual(row["entry"], entry / 2)

    def test_alerts_for_stop_target_and_only_once(self):
        h = self.hold(stop=90.0, entry=100.0, target=120.0)
        engine.live("S0", h, 95, 89, 96, "", "2027-01-01")
        engine.live("S0", h, 95, 89, 96, "", "2027-01-01")
        engine.live("S0", h, 121, 110, 121, "", "2027-01-04")
        engine.live("S0", h, 91, 90.5, 93, "", "2027-01-05")
        self.assertEqual([a["kind"] for a in alerts.latest()], ["near", "target", "exit"])

    def test_old_low_does_not_count_for_a_new_trade(self):
        today = data.now().date().isoformat()
        store.put("mine", {"held": {"S0": self.hold(stop=90.0, entry=100.0, day=today, at="11:00", mark=[today, 100.0])}, "closed": []})
        bars = [{"time": "10:00", "high": 95, "low": 85}, {"time": "11:05", "high": 101, "low": 99}]
        with mock.patch.object(data, "quote", return_value={"price": 100.0, "day": today, "open": 90, "bars": bars, "time": ""}):
            engine.watch()
        self.assertEqual(alerts.latest(), [])


class Ai(Case):
    def test_bad_answers_count_as_wait(self):
        form = '{"events": [], "sentiment_score": 50, "confidence": %s, "opinion": "%s"}'
        for answer, opinion in ((form % (50, "BUY EVERYTHING"), "wait"), ("Sure!\n" + form % (50, "reject") + " bye", "reject"),
                                (form % (900, "approve"), "approve")):
            with mock.patch.object(ai, "ask", return_value=answer):
                view = ai.judge("claude", {})
                self.assertEqual((view["opinion"], view["decision"], view["news"]), (opinion, "approve", 0))
                self.assertLessEqual(view["confidence"], 100)
        with mock.patch.object(ai, "ask", return_value="no json"), self.assertRaises(ai.AiProblem):
            ai.judge("claude", {})

    def test_one_no_is_enough(self):
        self.assertEqual(ai.together([{"decision": "approve"}, {"decision": "reject"}]), "reject")
        self.assertEqual(ai.together([]), "none")

    def ideas(self, view):
        def study(m, symbol, settings, filed, dates, with_ai=True):
            return {**engine.facts(m, symbol), "news": {"items": [], "grave": [], "score": 0, "count": 0, "missing": False}, "results_in": None,
                    "ai_problems": [],
                    "views": [view] if view else [], "ai": ai.together([view] if view else [])}
        with mock.patch.object(engine, "study", study), mock.patch.object(engine, "name_of", lambda s: s), \
                mock.patch.object(rules, "mood", lambda *a: 1.0):
            loose = {**rules.START, "rs_min": min(rules.SETTINGS["rs_min"][1])}
            return engine.trade_ideas(M, loose, {}, {}, {})

    def test_ai_can_stop_a_trade_but_never_add_risk(self):
        plain = self.ideas(None)
        self.assertTrue(plain)
        greedy = {"ai": "X", "decision": "approve", "confidence": 100, "news": 100, "risks": [], "reasons": [], "events": [], "n": 9999, "stop": 1,
                  "risk_percent": 50}
        for a, b in zip(plain, self.ideas(greedy)):
            self.assertEqual([a[k] for k in ("n", "stop", "target", "risk_percent", "state")],
                             [b[k] for k in ("n", "stop", "target", "risk_percent", "state")])
        self.assertEqual({i["state"] for i in self.ideas({**greedy, "decision": "reject"})}, {"no"})

    def test_trades_get_smaller_after_losses(self):
        store.put("practice", {**book.practice(), "curve": [["d", 100000, 1], ["d", 90000, 1]]})
        self.assertEqual({i["risk_percent"] for i in self.ideas(None)}, {0.25})

    def test_programs_get_no_tools(self):
        store.change_settings(ai={"claude": {"on": True, "model": ""}})
        done = mock.Mock(returncode=0, stdout="{}", stderr="")
        with mock.patch.object(ai, "program", return_value="/x/claude"), mock.patch("subprocess.run", return_value=done) as run:
            ai.ask("claude", "hello")
        call = run.call_args[0][0]
        self.assertEqual(call[call.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", call)
        store.change_settings(ai={"claude": {"on": True, "model": "--dangerous"}})
        with mock.patch.object(ai, "program", return_value="/x/claude"), self.assertRaises(ai.AiProblem):
            ai.ask("claude", "hello")

    def test_every_kind_of_service(self):
        store.keep_secret("ai_gemini", "k1")
        store.keep_secret("ai_anthropic", "k2")
        store.change_settings(ai={"gemini": {"on": True, "model": "g"}, "anthropic": {"on": True, "model": "c"},
                                  "other": {"on": True, "model": "m", "url": "http://evil.example/v1"}})
        with mock.patch.object(ai, "send", return_value={"choices": [{"message": {"content": "hi"}}]}) as send:
            self.assertEqual(ai.ask("gemini", "x"), "hi")
            self.assertEqual(send.call_args[0][1]["Authorization"], "Bearer k1")
        with mock.patch.object(ai, "send", return_value={"content": [{"type": "thinking"}, {"type": "text", "text": "hi"}]}) as send:
            self.assertEqual(ai.ask("anthropic", "x"), "hi")
            self.assertEqual(send.call_args[0][1]["x-api-key"], "k2")
        with self.assertRaises(ai.AiProblem):
            ai.ask("other", "x")

    def test_ideas_from_projects_are_only_allowed_settings(self):
        answer = '{"ideas":[{"settings":{"stop_atr":99,"risk_percent":50,"run":"rm"},"why":"w","from":"p"},{"settings":"x"}]}'
        store.change_settings(ai={"claude": {"on": True, "model": ""}})
        with mock.patch.object(ai, "ask", return_value=answer):
            found, _ = skills.ideas([], {}, rules.START)
        self.assertEqual(len(found), 1)
        self.assertEqual(set(found[0]["change"]), {"stop_atr"})
        self.assertIn(found[0]["settings"]["stop_atr"], rules.SETTINGS["stop_atr"][1])


class Alerts(Case):
    def test_telegram_is_sent_once_and_again_after_a_failure(self):
        store.keep_secret("telegram", "12:SECRET")
        updates = [{"message": {"chat": {"type": "group", "id": 1}}}, {"message": {"chat": {"type": "private", "id": 77}}}]
        with mock.patch.object(alerts, "telegram", return_value=updates):
            store.change_settings(telegram_chat=alerts.find_chat(), mac_alerts=False)
        self.assertEqual(store.settings()["telegram_chat"], "77")
        with mock.patch("urllib.request.urlopen", side_effect=OSError("https://api.telegram.org/bot12:SECRET/x")):
            self.assertTrue(alerts.send("buy", "T", "B", key="k"))
        self.assertNotIn("SECRET", json.dumps(alerts.latest()))
        with mock.patch.object(alerts, "telegram") as sent:
            alerts.resend()
            alerts.resend()
            self.assertFalse(alerts.send("buy", "T", "B", key="k"))
        self.assertEqual(sent.call_count, 1)
        self.assertEqual(alerts.latest()[0]["sent"], "telegram")


class Fresh(Case):
    def found(self, **more):
        return {"best_exam": {"year": 9, "fall": 10}, "now_exam": {"year": 5, "fall": 11}, "best_old": 2, "now_old": 1, **more}

    def test_only_clearly_better_rules_pass(self):
        self.assertTrue(improve.better(self.found(), 0)[0])
        self.assertFalse(improve.better(self.found(), 9)[0])
        self.assertFalse(improve.better(self.found(best_exam={"year": 30, "fall": 20}), 0)[0])
        self.assertFalse(improve.better(self.found(best_exam={"year": 5.2, "fall": 11}), 0)[0])
        self.assertFalse(improve.better(self.found(best_old=0), 0)[0])

    def test_choice_does_not_depend_on_the_exam_years(self):
        big = panel(1500, 16, 2)
        first = improve.search(rules.Measures(big), rules.START, tries=24)
        cut = len(big.days) - improve.EXAM_DAYS
        for f in ("open", "high", "low", "close"):
            getattr(big, f)[cut + 1:] = getattr(big, f)[cut + 1:][:, ::-1] * 3
        second = improve.search(rules.Measures(big), rules.START, tries=24)
        self.assertEqual(first["best"], second["best"])
        self.assertNotEqual(first["best_exam"], second["best_exam"])

    def test_go_back(self):
        old = rules.checked({"stop_atr": 3.0})
        store.put("rounds", [{"old_rules": old}])
        engine.go_back(0)
        self.assertEqual(engine.current(), old)
        with self.assertRaises(data.DataProblem):
            engine.go_back(5)


class News(Case):
    def test_words(self):
        items = [{"title": "Forensic audit finds fraud at X"}, {"title": "X wins order, shares surge"}]
        found = news.opinion(items)
        self.assertEqual(len(found["grave"]), 1)
        self.assertLess(found["score"], 0)
        self.assertEqual(news.opinion([{"title": "Banking on growth; financed by defaulters"}])["grave"], [])


class Web(Case):
    def setUp(self):
        super().setUp()
        self.client = web.app.test_client()
        self.head = {"X-Trade": "1", "Host": "localhost:8420"}

    def post(self, path, body, head=None):
        return self.client.post(f"/api/{path}", json=body, headers=head or self.head)

    def test_other_websites_cannot_use_it(self):
        self.assertEqual(self.post("settings", {"capital": 5000}, {"Host": "localhost:8420"}).status_code, 403)
        self.assertEqual(self.client.get("/api/state", headers={"Host": "evil.example"}).status_code, 403)

    def test_keys_are_kept_apart_and_never_shown(self):
        self.assertEqual(self.post("settings/ai", {"kind": "gemini", "on": True, "model": "m", "key": "SECRET-KEY-1"}).status_code, 200)
        for path in ("state", "report", "alerts"):
            self.assertNotIn("SECRET-KEY-1", self.client.get(f"/api/{path}", headers=self.head).get_data(as_text=True))
        self.assertEqual(stat.S_IMODE(os.stat(data.HOME / "secrets.json").st_mode), 0o600)
        self.assertNotIn(b"SECRET-KEY-1", (data.HOME / "trade.db").read_bytes())
        self.post("settings/ai", {"kind": "gemini", "forget": True})
        self.assertEqual(store.secrets(), {})

    def test_risk_has_a_limit(self):
        self.assertEqual(self.post("settings", {"risk_percent": 5}).status_code, 400)
        self.assertEqual(self.post("settings", {"risk_percent": "nan"}).status_code, 400)
        store.change_settings(risk_percent=40)
        self.assertLessEqual(engine.limits()["risk_percent"], 1)

    def test_own_trade_from_start_to_end(self):
        with mock.patch.object(web, "listed", return_value={"S0": "Share"}), mock.patch.object(web, "have", return_value=M), \
                mock.patch.object(engine, "name_of", lambda s: s):
            price = float(M.close[-1, 0])
            good = {"symbol": "s0", "n": "10", "price": str(price), "stop": price * .9, "target": ""}
            for wrong in ({"stop": price * 1.1}, {"n": "1.5"}, {"price": "abc"}, {"price": price * 10}, {"symbol": "NOPE"}, {"target": 1}):
                found = self.post("mine/buy", {**good, **wrong})
                self.assertEqual(found.status_code, 400, wrong)
                self.assertTrue(json.loads(found.data)["error"])
            self.assertEqual(self.post("mine/buy", good).status_code, 200)
            self.assertEqual(self.post("mine/buy", good).status_code, 400)
            self.assertEqual(self.post("mine/sell", {"symbol": "S0", "price": price + 5}).status_code, 200)
            self.assertAlmostEqual(book.mine()["closed"][0]["gain"], 50, 1)

    def test_state_on_the_first_day(self):
        state = json.loads(self.client.get("/api/state", headers=self.head).data)
        self.assertFalse(state["trust"]["ready"])
        self.assertEqual(state["practice"]["cash"], 100000)


class Clock(Case):
    def test_evening_analysis_runs_once_for_each_trading_day(self):
        at = lambda text: data.datetime.fromisoformat(f"{text}+05:30")
        self.assertFalse(engine.due(at("2026-12-31T17:00")))  # the user starts the first one
        store.put("report", {"day": "2026-12-30", "time": "2026-12-30T16:20+05:30"})
        self.assertFalse(engine.due(at("2026-12-31T12:00")))
        self.assertTrue(engine.due(at("2026-12-31T16:20")))
        self.assertTrue(engine.due(at("2027-01-03T10:00")))  # the Mac was asleep: catch up on Sunday
        store.put("report", {"day": "2026-12-30", "time": "2026-12-31T16:20+05:30"})
        self.assertFalse(engine.due(at("2026-12-31T18:00")))  # a holiday: tried already
        self.assertTrue(engine.market_open(at("2026-12-31T09:20")))
        self.assertFalse(engine.market_open(at("2027-01-02T10:00")))


class Never(unittest.TestCase):
    def test_no_order_can_be_placed(self):
        """The app informs. No broker's address may appear in the program."""
        for path in Path(web.__file__).parent.glob("*.py"):
            text = path.read_text().lower()
            for word in ("kite.zerodha", "api.upstox", "smartapi", "api.dhan", "api.fyers", "place_order", "placeorder"):
                self.assertNotIn(word, text, path.name)


if __name__ == "__main__":
    unittest.main()
