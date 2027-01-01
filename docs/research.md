# What it is based on

Only ideas were taken from these projects. All code here is original.

## What research says

| Finding | What the app does |
|---|---|
| [About 88% of people who traded futures and options lost money](https://www.businesstoday.in/personal-finance/story/87-7-of-fo-traders-lost-money-in-fy26-despite-sebi-curbs-why-retail-investors-keep-losing-567419-2026-11-14) (SEBI, year to March 2026, as reported by Business Today) | No futures or options |
| [71% of people who traded shares within the day lost money](https://www.business-standard.com/markets/news/7-in-10-intraday-traders-in-equity-cash-suffered-losses-in-fy23-sebi-study-124072400975_1.html) (SEBI, year to March 2023, as reported by Business Standard) | Trades for weeks and months, not within the day |
| [The advantage of AI traders vanishes in longer and broader tests](https://arxiv.org/abs/2505.07078) | The rules decide, the AI may only say no |
| [AI models remember the past, which spoils tests on old data](https://arxiv.org/abs/2605.24564) | The AI takes no part in the tests on old prices |
| Strong shares tended to stay strong in India, but with very deep falls | Strength is the main rule, with a switch for bad markets and stop-losses |
| From April 2026, orders sent by programs need registration and a fixed internet address (SEBI and NSE) | The app sends no orders |

## Projects that gave ideas

- [RakshaQuant](https://github.com/HimanshuMohanty-Git24/RakshaQuant): the AI may only turn trades down; costs of NSE
- [claude-trading-skills](https://github.com/tradermonty/claude-trading-skills): market mood from many shares, size from risk
- [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill): a plan with an exit before each trade
- [india-trade-cli](https://github.com/hopit-ai/india-trade-cli) and [indian-trading-agent](https://github.com/pradeepsiddappa/indian-trading-agent): sources for the Indian market
- [TradingAgents](https://github.com/TauricResearch/TradingAgents): several opinions on one trade
- [openalgo](https://github.com/marketcalls/openalgo): how orders by program work in India, a reason to leave them out
