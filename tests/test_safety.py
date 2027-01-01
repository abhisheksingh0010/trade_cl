import unittest
from unittest import mock

import numpy as np

from tests.test_app import M, PANEL, Case
from trade import alerts, backtest, book, data, engine, rules, store

INDEX = np.full(120, 20000.0)


def prices(*changes):
    """One share at 100 rupees, with {day: factor} applied from that day on."""
    close = np.full((120, 1), 100.0)
    for day, factor in changes:
        close[day:] *= factor
    return {k: close.copy() for k in ("open", "high", "low", "close")} | {"volume": np.full((120, 1), 1e5)}


class Prices(Case):
    def test_one_wrong_day_is_taken_out(self):
        for wrong in (5, 0.2, 1.3):
            fields = prices((50, wrong), (51, 1 / wrong))
            found = data.mend(fields, INDEX)
            self.assertEqual([r[2] for r in found], ["wrong day"])
            self.assertTrue(np.isnan(fields["close"][50, 0]))
            self.assertLess(np.nanmax(abs(fields["close"] - 100)), 1e-9)

    def test_gap_is_repaired_and_a_real_fall_stays(self):
        fields = prices((50, 0.5))
        self.assertEqual(data.mend(fields, INDEX)[0][2], "gap")
        np.testing.assert_allclose(fields["close"], 50)
        fields = prices((50, 0.7))
        fields["open"][50] = 98  # it opened normally and fell during the day
        self.assertEqual(data.mend(fields, INDEX), [])
        self.assertEqual(fields["close"][50, 0], 70)

    def test_repairs_are_checked_against_known_splits(self):
        panel = PANEL.upto(len(PANEL.days))
        day = data.day_text(PANEL.days[300])
        panel.repairs = [["S0", day, "gap", 0.2], ["S1", day, "gap", 0.6], ["S2", day, "wrong day", 4.0]]
        with mock.patch.object(data, "splits", return_value={"S0": [[day, 0.2]], "S1": []}):
            found = {r[0]: r[2] for r in data.price_check(panel)["repaired"]}
        self.assertEqual(found, {"S0": "split", "S1": "gap", "S2": "wrong day"})

    def test_no_trade_for_three_months_after_a_jump(self):
        panel = PANEL.upto(len(PANEL.days))
        for table in (panel.open, panel.high, panel.low, panel.close):
            table[700:, 3] *= 1.4
        m = rules.Measures(panel)
        self.assertFalse(m.clean[700:762, 3].any())
        self.assertTrue(m.clean[770, 3])
        self.assertFalse(rules.signals(m, rules.START)[0][700:762, 3].any())


class Score(Case):
    HEALTHY = {"return_on_equity": 22, "year_profit_growth": 25, "quarter_profit_growth": 20, "year_sales_growth": 18,
               "debt_to_equity": 0.1, "cash_backs_profit": True}
    SICK = {"return_on_equity": 2, "year_profit_growth": -30, "quarter_profit_growth": -40, "year_sales_growth": -5,
            "debt_to_equity": 2.5, "cash_backs_profit": False}

    def test_parts_add_up_and_an_unknown_part_does_not_count(self):
        self.assertAlmostEqual(sum(rules.WEIGHTS.values()), 1)
        total, parts = rules.report(M)
        self.assertTrue(np.isnan(parts["basics"]).all())
        np.testing.assert_allclose(total, (.3 * parts["trend"] + .3 * parts["risk"] + .2 * parts["volume"]) / .8)

    def test_health_of_a_company(self):
        self.assertGreater(rules.health(self.HEALTHY, False), 75)
        self.assertLess(rules.health(self.SICK, False), 20)
        self.assertTrue(np.isnan(rules.health(None, False)))
        bank = {**self.HEALTHY, "debt_to_equity": 9, "cash_backs_profit": False}
        self.assertEqual(rules.health(bank, True), rules.health({**bank, "debt_to_equity": 0}, True))

    def test_todays_results_are_never_used_for_the_past(self):
        m = rules.Measures(PANEL)
        before = rules.report(m, 600)[0]
        m.basics = np.full(len(PANEL.symbols), 100.0)
        np.testing.assert_array_equal(before, rules.report(m, 600)[0])
        self.assertGreater(rules.report(m)[0].sum(), rules.report(M)[0].sum())


class Risk(Case):
    def test_fear_that_jumps_halves_the_risk(self):
        m = rules.Measures(PANEL)
        calm = rules.mood(m, rules.START)
        fear = np.full(len(PANEL.days), 13.0)
        fear[600:605] = 24
        panel = PANEL.upto(len(PANEL.days))
        panel.world = {"^INDIAVIX": fear}
        now = rules.mood(rules.Measures(panel), rules.START)
        self.assertLessEqual(now[600:605].max(), 0.5)
        np.testing.assert_array_equal(now[300:600], calm[300:600])

    def test_loss_with_all_costs_stays_inside_the_limit(self):
        for price, stop in ((1000, 920), (52, 48), (4000, 3900)):
            n, loss, _ = engine.sized(100000, price, stop, 1, 100)
            self.assertGreater(n, 0)
            self.assertLessEqual(loss, 1000)
            self.assertGreater(loss, n * (price - stop))

    def test_every_cost_is_in(self):
        """A round trip of 50,000 rupees: brokerage 40, STT 100, and the rest."""
        both = backtest.charges(50000, "buy") + backtest.charges(50000, "sell")
        self.assertGreater(both, 40 * 1.18 + 100 + 7.5 + 15)
        self.assertLess(both, 190)

    def test_doubt_only_makes_trades_smaller(self):
        view = {"confidence": 80, "news": 10}
        fine = {"views": [view], "ai": "approve", "ai_problems": [], "news": {"score": 0, "grave": [], "missing": False}}
        self.assertEqual(engine.doubt(fine), "")
        self.assertEqual(engine.doubt({**fine, "views": []}), "")
        for bad in ({**fine, "views": [{**view, "confidence": 30}]}, {**fine, "views": [view, {**view, "news": -50}]},
                    {**fine, "news": {**fine["news"], "score": -40}}, {**fine, "news": {**fine["news"], "missing": True}},
                    {**fine, "views": [], "ai_problems": ["x"]}):
            self.assertIn("Half", engine.doubt(bad))


class Live(Case):
    def watch(self, price, low):
        today = data.now().date().isoformat()
        store.put("mine", {"held": {"S0": {"symbol": "S0", "n": 5, "entry": 100, "stop": 92, "target": 0, "day": "2026-01-01",
                                           "mark": ["2026-01-01", 101]}}, "closed": []})
        with mock.patch.object(data, "quote", return_value={"price": price, "day": today, "time": today, "open": price, "high": price,
                                                            "low": low, "bars": [{"time": "10:00", "low": low, "high": price}]}):
            engine.watch()
        return [a["kind"] for a in alerts.latest()]

    def test_one_wrong_price_does_not_ring_the_alarm(self):
        self.assertEqual(self.watch(100, 10), [])

    def test_a_real_stop_does(self):
        self.assertEqual(self.watch(95, 91), ["exit"])

    def test_a_huge_jump_asks_to_look(self):
        self.assertEqual(self.watch(20, 20), ["odd"])


if __name__ == "__main__":
    unittest.main()
