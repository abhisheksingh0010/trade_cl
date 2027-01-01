import json
import unittest
from unittest import mock

import numpy as np

from tests.market import panel
from tests.test_app import Case
from trade import data, engine, etfs, funds, rules, store, web

TEXT = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Flexi Cap Fund)

Good House Mutual Fund

1;INF1;-;Good Flexi Cap Fund - Direct Plan - Growth;100.5;31-Dec-2026
2;INF2;-;Good Flexi Cap Fund - Regular Plan - Growth;90.5;31-Dec-2026
3;INF3;-;Good Flexi Cap Fund - Direct Plan - IDCW;50.5;31-Dec-2026
4;INF4;-;Good New Flexi Cap Fund - Direct Plan - Growth;N.A.;31-Dec-2026
"""


def table(months=110, count=40, seed=3):
    """Made-up funds of two kinds. The first ones of each kind are a little better, and the last one is closed early."""
    chance = np.random.default_rng(seed)
    better = np.tile(np.linspace(0.004, -0.004, count // 2), 2)
    price = 10 * np.exp(np.cumsum(0.008 + better + chance.normal(0, 0.04, (months, 1)) + chance.normal(0, 0.01, (months, count)), axis=0))
    price[90:, -1] = np.nan
    kinds = np.tile(np.array(["Large cap"] * (count // 2) + ["Small cap"] * (count // 2), dtype="U40"), (months, 1))
    kinds[90:, -1] = ""
    names = [f"Made up {i}" for i in range(count)]
    return funds.Table([f"{2017 + m // 12}-{m % 12 + 1:02d}" for m in range(months)], list(range(1, count + 1)), names, kinds, price)


T = table()


class Funds(Case):
    def test_only_direct_plans_with_growth_are_read(self):
        rows = funds.read_prices(TEXT, {})
        self.assertEqual(list(rows), [1])
        kind, name, price, day, isin, house = rows[1]
        self.assertEqual((kind, name, price, day, isin, house),
                         ("Flexi cap", "Good Flexi Cap Fund - Direct Plan - Growth", 100.5, "2026-12-31", "INF1", "Good House Mutual Fund"))

    def test_score_does_not_look_ahead(self):
        for end in (60, 88):
            early, whole = funds.part_places(T.upto(end), end - 1), funds.part_places(T, end - 1)
            for name in funds.WEIGHTS:
                np.testing.assert_allclose(early[name], whole[name], err_msg=name)

    def test_better_funds_get_a_better_score(self):
        score = funds.scores(funds.part_places(T, 80), funds.START)
        self.assertGreater(score[:5].mean(), score[15:20].mean() + 30)
        exam = funds.Past(T).exam(funds.START)
        self.assertGreater(exam["gap"], 2)

    def test_luck_is_not_called_skill(self):
        """Funds that are all alike: a good score must not promise a gain."""
        chance = np.random.default_rng(8)
        price = 10 * np.exp(np.cumsum(chance.normal(0.008, 0.02, (110, 200)), axis=0))
        alike = funds.Table(T.months, range(200), [f"F{i}" for i in range(200)], np.full((110, 200), "Large cap", dtype="U40"), price)
        self.assertLess(abs(funds.Past(alike).exam(funds.START)["gap"]), 1.5)

    def test_closed_funds_count_in_the_exam(self):
        past = funds.Past(T)
        row = next(r for r in past.rows if r[0] == 84)
        self.assertFalse(np.isnan(row[2][-1]))

    def test_young_funds_are_not_judged(self):
        price = T.price.copy()
        price[:90, 0] = np.nan
        young = funds.Table(T.months, T.codes, T.names, T.kinds, price)
        self.assertTrue(np.isnan(funds.scores(funds.part_places(young, 109), funds.START)[0]))

    def test_new_face_value_is_not_a_gain(self):
        price = T.price.copy()
        price[50:, 2] *= 100
        mended = funds.mend(price)
        np.testing.assert_allclose(mended[-1] / mended[0], T.price[-1] / T.price[0], rtol=0.15)

    def test_a_missing_month_does_not_shift_the_others(self):
        days = funds.month_ends(data.now().date())
        for day in days:
            if day != days[40]:
                funds.month_file(day).parent.mkdir(exist_ok=True)
                np.savez(funds.month_file(day), code=np.array([7]), price=np.array([10.0]), kind=np.array(["Large cap"]), name=np.array(["A"]))
        with mock.patch.object(funds, "latest", return_value={}):
            found = funds.load_table()
        self.assertEqual(len(found.months), len(days))
        self.assertTrue(np.isnan(found.price[40, 0]))

    def test_index_funds_are_compared_by_index(self):
        self.assertEqual(funds.index_of("UTI Nifty 50 Index Fund"), funds.index_of("HDFC Nifty50 Index Fund"))
        self.assertNotEqual(funds.index_of("UTI Nifty 50 Index Fund"), funds.index_of("UTI Nifty Next 50 Index Fund"))

    def test_search_never_uses_the_exam_years(self):
        price, late = T.price.copy(), len(T.months) - 24
        price[late:] = price[late - 1] * np.exp(np.random.default_rng(1).normal(0, 0.3, price[late:].shape))
        other = funds.Table(T.months, T.codes, T.names, T.kinds, price)
        self.assertEqual(funds.search(T, None, tries=15)["new_weights"], funds.search(other, None, tries=15)["new_weights"])

    def test_strange_weights_are_not_taken(self):
        self.assertEqual(funds.checked({"year1": 99, "other": 3, "fall": "x"})["year1"], 2)
        self.assertEqual(funds.checked({k: 0 for k in funds.START}), funds.START)


class OwnFunds(Case):
    def setUp(self):
        super().setUp()
        now = {c: (T.kinds[-1, i], T.names[i], float(T.price[-1, i]), "2026-02-27", f"I{c}", "House") for i, c in enumerate(T.codes[:-1])}
        for patch in (mock.patch.object(web, "listed", return_value={}), mock.patch.object(funds, "latest", return_value=now), mock.patch.object(engine, "fund_table", return_value=T)):
            patch.start()
            self.addCleanup(patch.stop)
        engine.analyse_funds(refresh=False)
        self.client, self.head = web.app.test_client(), {"X-Trade": "1", "Host": "localhost:8420"}

    def post(self, path, **body):
        return self.client.post(f"/api/{path}", json=body, headers=self.head)

    def alerts(self):
        with store.base() as b:
            return b.execute("select count(*) from alerts where kind='fund'").fetchone()[0]

    def test_pages(self):
        found = self.client.get("/api/funds/1", headers=self.head).json
        self.assertEqual(found["fund"]["name"], "Made up 0")
        self.assertEqual([v["years"] for v in found["saving"]], [3, 5])
        self.assertEqual(self.client.get("/api/funds/999", headers=self.head).status_code, 400)
        self.assertEqual(self.client.get("/api/search?q=made up 7", headers=self.head).json["found"][0]["fund"], 8)

    def test_own_fund_and_one_warning_when_it_becomes_weak(self):
        rows = store.get("fund_report")["rows"]
        weak = next(r["code"] for r in rows if r["verdict"] == "bad")
        self.assertEqual(self.post("funds/mine", code=weak, units="10.5", paid="1000").status_code, 200)
        engine.analyse_funds(refresh=False)
        self.assertEqual(self.alerts(), 0)  # it was weak already when the user wrote it down
        mine = store.get("my_funds")
        mine[str(weak)]["verdict"] = "watch"
        store.put("my_funds", mine)
        engine.analyse_funds(refresh=False)
        engine.analyse_funds(refresh=False)
        self.assertEqual(self.alerts(), 1)
        self.assertEqual(self.post("funds/mine", code=weak, units="-1", paid="1000").status_code, 400)
        self.post("funds/mine", code=weak, remove=True)
        self.assertEqual(store.get("my_funds"), {})


class Etfs(Case):
    def setUp(self):
        super().setUp()
        self.panel = panel()
        known = {s: {"name": s, "sector": f"Index {i}", "isin": f"I{i}", "sort": "EQUITY"} for i, s in enumerate(self.panel.symbols)}
        data.write(data.HOME / "etfs.json", json.dumps(known).encode())
        data.write(data.HOME / "etf-chosen.json", json.dumps(list(known)).encode())
        self.m = rules.Measures(self.panel)
        for patch in (mock.patch.object(web, "listed", return_value={}), mock.patch.object(engine, "etf_measures", return_value=self.m)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_report_and_price_above_worth(self):
        last, day = float(self.panel.close[-1, 0]), data.day_text(self.panel.days[-1])
        prices = {1: ("ETF", "S0", last / 1.02, day, "I0", "H"), 2: ("ETF", "S1", 5.0, "2020-01-01", "I1", "H")}
        with mock.patch.object(funds, "latest", return_value=prices):
            engine.analyse_etfs(refresh=False)
        rows = {r["symbol"]: r for r in store.get("etf_report")["rows"]}
        self.assertEqual(rows["S0"]["premium"], 2.0)
        self.assertIsNone(rows["S1"]["premium"])  # the two prices are not of the same day
        self.assertEqual(len(store.get("etf_report")["proof"]), 2)

    def test_own_etf_is_followed(self):
        price, client = float(self.panel.close[-1, 0]), web.app.test_client()
        answer = client.post("/api/mine/buy", json={"symbol": "S0", "price": price, "n": 3, "stop": price * .9},
                             headers={"X-Trade": "1", "Host": "localhost:8420"})
        self.assertEqual(answer.status_code, 200, answer.data)
        self.assertEqual(store.get("extra") or {}, {})  # it does not get into the report on shares
        with mock.patch.object(funds, "latest", return_value={}):
            engine.analyse_etfs(refresh=False)


class Mend(Case):
    def test_a_price_that_jumps_ten_times_is_repaired(self):
        close = np.full((100, 1), 10.0)
        close[50:] = 99.0
        fields = {k: close.copy() for k in ("open", "high", "low", "close")} | {"volume": np.full((100, 1), 1e5)}
        data.mend(fields, np.full(100, 20000.0))
        np.testing.assert_allclose(fields["close"], 99.0)


if __name__ == "__main__":
    unittest.main()
