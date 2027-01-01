import json
import unittest
from unittest import mock

from tests.test_app import Case
from trade import ai, alerts, book, data, engine, news

ARTICLES = [{"date": "2026-12-30", "source": "Mint", "title": "SEBI bars X promoters from the market", "text": "SEBI fined them Rs 1,250 crore.", "link": "https://m.in/1"},
            {"date": "2026-12-29", "source": "ET", "title": "X wins order", "text": "Worth Rs 500 crore.", "link": ""}]


def event(**more):
    return {"article": 1, "event_type": "regulator", "risk_flag": "serious", "is_fact": True, "one_line_summary": "SEBI fined them 1250 crore.",
            "source_date": "2020-01-01", **more}


def answer(*events, **more):
    return json.dumps({"sentiment_score": -60, "events": list(events), "confidence": 80, "opinion": "approve", "outlook": "", "reasons": [], "risks": [], **more})


def item(title, hours=5, **more):
    return {"title": title, "time": (data.now() - data.timedelta(hours=hours)).isoformat(timespec="minutes"), "link": "", "text": "", "source": "Mint", **more}


class Facts(Case):
    def judge(self, *answers):
        with mock.patch.object(ai, "ask", side_effect=list(answers)) as asked:
            return ai.judge("claude", {"name": "X"}, ARTICLES), asked

    def test_a_proven_danger_stops_the_trade_whatever_the_opinion(self):
        view, _ = self.judge(answer(event()))
        self.assertEqual((view["decision"], view["opinion"]), ("reject", "approve"))
        self.assertEqual(view["events"][0]["source_date"], "2026-12-30")  # the date of the article, not of the AI
        self.assertIn("Mint, 2026-12-30", ai.worst([view], "serious"))

    def test_an_opinion_decides_nothing(self):
        view, _ = self.judge(answer(opinion="reject", risks=["It ran up"]))
        self.assertEqual(view["decision"], "approve")

    def test_claims_without_an_article_are_dropped(self):
        view, _ = self.judge(answer(event(article=9), event(article=0), event(article=None), event(article=True), event(is_fact=False), "fraud!"))
        self.assertEqual((view["events"], view["dropped"], view["decision"], view["news"]), ([], 6, "approve", 0))

    def test_invented_numbers_are_not_shown(self):
        view, _ = self.judge(answer(event(one_line_summary="SEBI fined them 9,999 crore.")))
        self.assertEqual(view["events"][0]["one_line_summary"], ARTICLES[0]["title"])

    def test_good_news_cannot_be_a_serious_danger_and_unknown_words_are_careful(self):
        view, _ = self.judge(answer(event(article=2, event_type="order_or_approval", one_line_summary="New order")))
        self.assertEqual(view["decision"], "caution")
        view, _ = self.judge(answer(event(event_type="aliens", risk_flag="maybe")))
        self.assertEqual((view["events"][0]["event_type"], view["decision"]), ("other", "caution"))

    def test_wrong_form_is_asked_once_more_and_then_refused(self):
        view, asked = self.judge("I think it is fine", answer())
        self.assertEqual((view["decision"], asked.call_count), ("approve", 2))
        for bad in ('{"decision": "approve"}', answer().replace("[]", '"none"', 1), answer(sentiment_score="high")):
            with self.assertRaises(ai.AiProblem):
                self.judge(bad, bad)

    def test_only_the_given_articles_are_sent(self):
        _, asked = self.judge(answer())
        text = asked.call_args[0][1]
        self.assertIn("SEBI bars X promoters", text)
        self.assertIn("Never add anything from memory", text)

    def test_two_ais_the_most_careful_counts(self):
        rows = [{"decision": d} for d in ("approve", "caution")]
        self.assertEqual(ai.together(rows), "caution")
        self.assertEqual(ai.together([*rows, {"decision": "reject"}]), "reject")


class Gate(Case):
    def test_a_serious_headline_needs_an_ai_that_read_it(self):
        base = {"ai": "approve", "ai_problems": [], "news": {"score": 0, "grave": ["Fraud at X"], "missing": False}}
        self.assertIn("Half", engine.doubt({**base, "views": [{"confidence": 90, "news": 0, "events": []}]}))


class Sorting(Case):
    def test_old_undated_and_double_news_is_left_out(self):
        found = news.sorted_out([item("X opens a plant"), item("X opens a plant - Mint", 8), item("Old news of X", 24 * 20), item("No date", time="")], 14, 14, False)
        self.assertEqual([i["title"] for i in found["items"]], ["X opens a plant"])

    def test_views_are_left_out_but_dangers_never(self):
        talk = ["X share price target raised to Rs 500", "5 stocks to buy today", "X hits 52-week high", "Should you buy X?"]
        facts = ["Brokerage cuts X after SEBI order", "X vs Y: Madras HC blocks sale of its car", "X profit falls 20%, analysts worried", "X signs contract"]
        for title in talk:
            self.assertTrue(news.is_talk(item(title)), title)
        for title in facts:
            self.assertFalse(news.is_talk(item(title)), title)
        self.assertTrue(news.is_talk(item("X is a fraud, sell", link="https://www.reddit.com/r/x")))

    def test_dangers_are_not_cut_off_by_many_harmless_ones(self):
        rows = [item(f"X sells car number {n}", 1) for n in "abcdefghijklmnopqrst"] + [item("Madras HC blocks a car of X", 200)]
        self.assertIn("Madras HC blocks a car of X", [i["title"] for i in news.sorted_out(rows, 14, 14, False)["items"]])

    def test_a_denied_danger_is_no_veto(self):
        self.assertTrue(news.risky(item("Forensic audit finds fraud at X")))
        self.assertFalse(news.risky(item("Court quashes fraud case against X")))

    def test_a_person_with_the_name_of_a_company_does_not_count(self):
        rows = [item("Bucks terminate Gary Trent Jr contract after NBA probe"), item("Trent gets GST demand notice", source="TradingView")]
        with mock.patch.object(data, "google_news", return_value=rows), mock.patch.object(data, "bing_news", return_value=[]):
            self.assertEqual([i["title"] for i in news.about("TRENT", "Trent Limited")["items"]], [rows[1]["title"]])
        self.assertFalse(news.risky(item("Can he arrest the slide of X?")))

    def test_another_company_of_the_group_does_not_count(self):
        motors, glenmark = news.names("Tata Motors Limited", "TMCV"), news.names("Glenmark Pharmaceuticals Ltd.", "GLENMARK")
        self.assertTrue(motors("Tata Motors sales rise"))
        self.assertFalse(motors("Fraud at Tata Steel"))
        self.assertTrue(glenmark("Glenmark gets approval"))

    def test_bing_gives_the_address_of_the_article(self):
        raw = (b'<?xml version="1.0"?><rss><channel><item><title>X fined</title><link>http://www.bing.com/news/apiclick.aspx?ref=F&amp;url='
               b'https%3a%2f%2fwww.mint.in%2fa&amp;c=1</link><description>By SEBI</description><pubDate>Wed, 30 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>')
        with mock.patch.object(data, "fetch", return_value=raw):
            found = data.bing_news("X")[0]
        self.assertEqual((found["link"], found["source"], found["text"]), ("https://www.mint.in/a", "mint.in", "By SEBI"))

    def test_filings_are_kept_for_two_weeks(self):
        first, old = item("X Limited", text="X informed about A|SUBJECT: Updates"), item("X Limited", 24 * 30, text="Old|SUBJECT: Updates")
        second = item("X Limited", 1, text="X informed about B|SUBJECT: Updates")
        with mock.patch.object(data, "feed", side_effect=[[first, old], [second, first], [second]]):
            data.filings()
            self.assertEqual(len(data.filings()["x"]), 2)
            self.assertEqual(len(data.filings()["x"]), 2)


class Watch(Case):
    def alert(self, view):
        engine.READ.clear()
        found = {"grave": ["Card fraud at a shop"], "items": [item("Card fraud at a shop")]}
        with mock.patch.object(book, "mine", return_value={"held": {"S0": {}}}), mock.patch.object(engine, "name_of", lambda s: s), \
                mock.patch.object(news, "about", return_value=found), mock.patch.object(ai, "active", return_value=["claude"]), \
                mock.patch.object(ai, "judge", **view):
            engine.watch_news()
        return [a["kind"] for a in alerts.latest()]

    def test_harmless_headline_gives_no_alarm(self):
        self.assertEqual(self.alert({"return_value": {"decision": "approve", "events": []}}), [])

    def test_alarm_stays_for_a_smaller_danger(self):
        danger = {"risk_flag": "caution", "one_line_summary": "RBI fines X", "source": "Mint", "source_date": "2026-12-30"}
        self.assertEqual(self.alert({"return_value": {"decision": "caution", "events": [danger]}}), ["news"])

    def test_alarm_stays_if_the_ai_fails(self):
        self.assertEqual(self.alert({"side_effect": ai.AiProblem("x")}), ["news"])


if __name__ == "__main__":
    unittest.main()
