# How it works

## Every evening

After 16:15 on a trading day, while the app runs (or when you press Analyse again):

1. **Load and check** prices of the Nifty 200, the indexes, oil and the rupee, how many shares were taken home (delivery), big deals, and results of the companies. See "Faults in the prices" below.
2. **Move the practice money on**: sell what hit its stop-loss, buy yesterday's ideas at the open, raise the stops.
3. **Judge the market.** Full risk if the Nifty 50 is above its 200-day average and enough shares are in a rising trend. Half the risk if only one holds, or if the India VIX is above 28, or above 18 and 40% higher than its average of three months. A banner then says so, and why. No new trades if neither holds.
4. **Find trades.** A share must pass every rule: price above the 50-day average and that above the 200-day average, strong RS, a real trend by ADX, RSI neither cold nor overheated, near its one-year high, calm enough, and easy to trade, without an unexplained jump in the last three months. The best come first, by strength, buying pressure, calmness and the time of year.
5. **Check each one** for serious news, for results within five days, and with every AI that is switched on. A proven serious event stops the trade. A smaller danger, rather bad news, news that could not be loaded, or an AI that is less than 50% sure of its reading makes it half as big. News and AI never choose a share and never make a trade bigger. See "How news is checked".
6. **Size it.** Each idea has an entry, a stop-loss from the usual daily move (ATR), and a number of shares. The loss at the stop-loss, with all costs and at the highest price you may pay, is at most the chosen part of your money (0.5% at first, at most 1%). Never more than 10% of the money in one share, 3 shares of one sector, or 15 trades. After a fall of 8% the trades get half as big, after 15% a quarter.

## Limits that nothing can change

An AI, a fresh analysis and a project on GitHub can only choose among allowed settings or turn a trade down. They cannot change the risk, the number of trades, or the share of the money in one trade. Text from news and from GitHub is treated as data. No program from GitHub is ever run.

## The score of good and bad shares

| Part | Counts | Made of |
|---|---|---|
| Trend | 30% | Strength against the others (RS), moving averages, ADX, RSI |
| Low risk | 30% | Calm price, small falls lately |
| Volume | 20% | More trading on rising than on falling days |
| Fundamentals | 20% | Return on equity, growth of profit and sales, debt, profit that arrives as cash |

A part that is not known does not count. For banks, debt and cash are left out. ETFs have no fundamentals. The score explains a share; the trade ideas use their own tested rules.

## Faults in the prices

Every move of 25% or more in one day is looked at before any test.

- **One wrong day**, where the price is back the next day: taken out.
- **A gap between two days** while the market is calm: a split or a company split off, which the source did not adjust. Older prices are brought in line. The app compares it with the known splits and says if it is confirmed.
- **Anything else** stays, because most are real, such as the banks in 2017 or March 2020. But the share gets no new trade for three months.

During the day, one wrong price does not ring the stop-loss alarm. A jump of 25% asks you to look at your broker's price.

## Costs in the tests

Each buy and each sale pays brokerage (0.1%, from 5 to 20 rupees), STT, exchange and SEBI fees, GST and stamp duty, a sale also the DP charge. Each is done at a price 0.15% worse than the one on the screen.

## The likely price range

The app looks at what happened after all similar days of all shares: same kind of buying or selling pressure, same side of the 200-day average. It measures the moves in units of the share's own usual daily move, and shows where 50% and 80% of prices ended after 5, 20 and 60 days of trading. It learns from the older years and is checked on the last two.

"Profit booking" means heavy selling near a high in a rising trend. "Loss booking" means heavy selling in a falling trend.

## ETFs

The app takes NSE's list, and keeps for each index or metal the ETF that is traded most, if that is at least half a crore rupees a day. Liquid ETFs are left out. They get the same measures as shares, but are compared only with each other. "Above its worth" compares the closing price with the value that the fund house gave for the same day.

## Mutual funds

- The prices are AMFI's own, for the end of each month of the last ten years. Funds that were closed are in them too, so the past does not look better than it was. Only direct plans with growth are used.
- A fund is compared only with funds of its kind, and an index fund only with funds of the same index. It needs three years of prices and at least five funds to compare.
- The score is the place in that group from 0 to 100. It counts the gain of one, three and five years, how often the fund beat the middle fund, and how deep it fell. The upper 30% is good, the lowest 30% is bad.
- The test goes back to each quarter since 2019, scores the funds with what was known then, and looks at the next twelve months.
- The yearly cost is shown after a detailed study. It is not in the score, because old costs are not known and so it cannot be tested.
- There is no stop-loss. Funds are for years, and selling has exit charges and tax.

## How news is checked

1. **Load.** Headlines from Google News, articles with their first sentences from Bing News, and what the company told NSE. Only items with a date in the last 14 days count. NSE lists one day, so the app keeps them for two weeks. That store starts empty and fills on the days on which the app runs.
2. **Sort.** Price targets, ratings, tips, forums and price talk are left out. A headline with a danger in it always stays. News of another company of the same group is left out.
3. **Read.** The AI gets these articles with numbers, and nothing else. It answers in a fixed form: `sentiment_score`, and for each event `event_type`, `risk_flag`, `one_line_summary`, `source_date` and the number of the article.
4. **Check.** An event without a real article is dropped. The date, source and link come from the article and not from the AI. If a sentence has a number that is not in the article, the headline is shown instead. An answer in the wrong form is asked once more, and then counts as "not checked".
5. **Decide.** The app decides from the risk flags. The AI's opinion is shown, but decides nothing.

If a headline has a serious word such as "fraud", and the AI finds that it is not about a danger for the company, the trade gets half as big and the headline is shown. Without an AI such a word stops the trade.

**What it cannot do.** The sources are free and mostly give a headline or a few sentences, not the whole article. The check proves that an article exists, not that the article is right or that the AI judged the danger well. Read the source before you buy.

## The fresh analysis

About 320 sets of rules, some of them ideas that the AI read in new projects, play through the older years. The one that is good in most years, and whose neighbours are good as well, takes an exam on the last two years. It replaces your rules only if it earns clearly more for the risk, and does not fall deeper. Each further exam on the same years makes luck more likely, so the bar rises each time.

News cannot be tested this way: nobody has all the news of the past, and an AI may remember what happened next. So only rules on prices are tested.

## What the tests on old prices cannot show

- They use today's list of shares, which leaves out companies that failed. Real results would have been lower.
- Dividends and income tax are not counted. Brokerage, taxes on trading and a small worse price are.
- A stop-loss can be jumped over by a sudden fall at the open. The test counts the worse price.

## The parts

| File | What it does |
|---|---|
| `trade/data.py` | Loads prices, lists, deals, results and news |
| `trade/indicators.py` | Moving average, RSI, ADX, RS, time of year |
| `trade/rules.py` | The rules, their allowed settings and the limits of risk |
| `trade/backtest.py` | Plays the rules on old prices, with costs |
| `trade/outlook.py` | Heavy buying and selling, and price ranges |
| `trade/etfs.py`, `trade/funds.py` | ETFs and mutual funds |
| `trade/improve.py`, `trade/skills.py` | The fresh analysis and the search on GitHub |
| `trade/ai.py` | Any AI model |
| `trade/book.py` | Practice money and your own trades |
| `trade/alerts.py` | Telegram, Mac and in the app |
| `trade/engine.py` | Runs it all at the right time |
| `trade/web.py`, `trade/static` | The pages |
