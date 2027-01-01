# Trade helper

A private app for the Indian share market. It studies the 200 largest shares (Nifty 200), finds trade ideas, tells you when to buy, when to sell and where to put the stop-loss, compares ETFs and mutual funds, and learns from your request for a fresh analysis.

**It never places an order, and it cannot promise a profit.** You decide and trade with your own broker.

## Start it on a Mac

1. On this page press **Code**, then **Download ZIP**, and open the ZIP file. (Or clone it in VS Code.)
2. Double-click `start.command`. If the Mac refuses to open it, go to System Settings, Privacy & Security, and press **Open Anyway**.
3. The app opens in your browser. Press **Start the analysis**.

In VS Code you can also use the menu Terminal, Run Task, **Start the trade helper**.

If Python is missing, get it from [python.org](https://www.python.org/downloads/). On Windows or Linux, run `pip install -r requirements.txt` and then `python -m trade`.

## What it does

**Section 1: Trades**

| Page | What it is for |
|---|---|
| Today | Market mood, the ideas for the next morning, and your practice money |
| Trade ideas | Each idea with stop-loss, number of shares, possible loss, news and the AI's opinion |
| Good and bad shares | A score from 0 to 100 for every share, in four parts: trend, low risk, volume and fundamentals, so that you see why |
| Heavy buying and selling | Shares where heavy buying, profit booking or loss booking has begun, with a likely price range |
| ETFs | One ETF for each index or metal, the one that is easiest to sell, with score, likely range and whether the market asks too much for it |
| Mutual funds | About 1,700 direct plans, each compared with funds of its own kind: good, watch or bad. Also your own funds |
| My selection | Shares, ETFs and funds that you choose, studied in detail with the latest news |
| My trades | Shares and ETFs that you really bought. The app watches it and tells you when to sell |

**Section 2: Fresh analysis.** Only when you press the button, it starts again from nothing: new prices, news and trading skills from GitHub. It tests new rules on old prices and changes section 1 only if they pass an exam on years they have not seen. You can always go back.

## Choose an AI

Under **Settings** you can switch on one or more:

- **Claude** or **ChatGPT** with the plan you already have, through the Claude Code or Codex app on your computer. No key.
- **Gemini** with a free key from [aistudio.google.com](https://aistudio.google.com).
- OpenAI or Anthropic with a paid key.
- Any other model with the OpenAI format, such as [Ollama](https://ollama.com), which runs free on your own computer.

The AI gets only articles and filings with a date in the last 14 days, and must name the article for every fact. The app checks that, and then decides itself:

| Found in the news | What happens |
|---|---|
| Serious, such as fraud, a ban, debt not paid, or owners leaving | No trade |
| A smaller danger, or the news could not be checked | Half the size |
| Nothing bad, or good news | The trade stays as it is. Good news never makes it bigger |

Price targets, tips, forum talk and price headlines are left out. The AI's own opinion is shown apart from the facts and decides nothing. The AI can never choose a share or raise your risk. Without an AI, the app looks for serious words in the headlines.

## Alerts

Alerts show in the app, on your Mac, and on your phone by Telegram (free, set up under Settings). You get one when there is a buy idea, when the price enters the buying range, when to raise the stop-loss, when a stop-loss or target is hit, when the rules say to leave, when there is serious news, and when one of your mutual funds falls to the lowest 30% of its kind.

Alerts come only while the app is running and the Mac is awake. Prices are free ones and can be some minutes late. **Always set the stop-loss with your broker too.**

## How good are the rules?

Tested day by day on ten years of prices, with costs, at a risk of 0.5% for each trade:

| | These rules | Nifty 50 | The same shares in equal parts |
|---|---|---|---|
| All years since 2018, a year | 6.7% | 10.2% | 19.9% |
| Deepest fall in that time | 14.1% | 38.4% | 37.3% |
| The last two years, a year | **-2.7%** | 3.2% | 6.4% |

(On 1 January 2027, with the rules that the app starts with.)

So the rules did what you asked first: they kept the risk low. But they earned less than simply holding an index fund, and they lost a little in the last two years. That is why the app starts with practice money and says "Practice only" until all its checks are met. The app shows the exact figures of the day on the page Trade ideas.

The price ranges are honest: in the last two years about 80% of prices ended inside the 80% range. The direction cannot be foretold: it was right about half the time.

**The score of good and bad shares** is there to explain, not to pick trades. On old prices (without fundamentals, which cannot be tested), good shares fell less in the next three months than bad ones, 14% against 17% at the worst point, but rose hardly more.

**ETFs.** The same rules earned 1.7% a year on ETFs since 2018, and holding the same ETFs in equal parts 12.4%. In the last two years it was -0.7% against 5.7%. They did keep the deepest fall small: 10% against 27%. So for ETFs the app shows the report, but sends no buying alerts.

**Mutual funds.** In 25 tests since 2019, 59 of 100 funds rated good beat the middle fund of their kind in the next year, and 40 of 100 rated bad. But on average both gained about the same. Use the score to avoid weak funds, not to change funds often.

More in [how it works](docs/how-it-works.md) and [what it is based on](docs/research.md).

## Good to know

- All data stays in the folder `data` on your computer. Keys are in a file that only you can read. Nothing of it goes to GitHub.
- Only your own computer can open the app.
- It is for your own use. Giving tips to others may need a registration with SEBI.
- Prices come from Yahoo, fund prices and costs from AMFI, lists and deals from NSE, news from Google News and Bing News. They are free and may change or stop.
