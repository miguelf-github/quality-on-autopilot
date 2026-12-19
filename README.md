# Quality on Autopilot: A Trading Bot

**Tax-efficient growth that buys what's cheap and never sells.** You add money; the bot buys low-cost index funds and two growth REITs, sending most of it to whatever is furthest below target and leaning toward what is cheap against its own history.

It aims for long-term growth with few taxable events, not guaranteed market-beating returns. Expect it to lag the S&P 500 when a few big tech stocks lead, and to fall with the market in a crash: it holds no bonds.

## Two ways to use it

| | Alpaca paper trading | Robinhood |
|---|---|---|
| Money | Simulated | Real |
| Who places orders | The bot, through Alpaca's API, when you run `--execute` | You, or an AI agent you connect to Robinhood and approve |
| What the bot produces | Orders placed + a report of each run (`data/reports/`) | The same report + an order ticket (`data/orders/robinhood_ticket_<date>.csv`) |
| Holdings come from | Your paper account | `data/robinhood_holdings.csv`, updated before each run |
| Dividends | Not simulated by Alpaca paper, so paper results run a little low | Real; DRIP **on** by default, or off to let the bot [redeploy them](#dividends-drip-on-by-default) |
| Set in `.env` | `BROKER=alpaca` | `BROKER=robinhood` |

Robinhood mode still needs free Alpaca paper keys, for prices. Alpaca can also trade real money, but that is [off by default](#real-money-on-alpaca).

## What it buys

A companion to [Compound Crowns](https://github.com/miguelf-github/compound-crowns), which picks individual dividend growers.

| Holding | Role | Default target |
|---|---|---|
| SPYM | S&P 500 | 35% |
| SCHD | Top 100 US dividend stocks | 25% |
| QQQM | Nasdaq 100 | 15% |
| AVUV | US small cap value, for the Fama-French size and value factors | 15% |
| ENFR | Energy infrastructure | 5% |
| PLD + EQIX | Growth REITs, split equally | 5% |

The defaults are one person's choice, not a recommendation. Setup lets you change them. [Why these holdings](docs/WHY_THESE_HOLDINGS.md) explains each pick and what was left out on purpose.

## Quick start

1. Install [uv](https://docs.astral.sh/uv/). There is nothing else to install.
2. Create a free [Alpaca](https://alpaca.markets/) account. You'll use its paper trading keys (practice money).
3. Get the code. With git:

```bash
git clone https://github.com/miguelf-github/quality-on-autopilot.git
cd quality-on-autopilot
```

   Or choose **Code > Download ZIP** on GitHub, unzip it, and open a terminal in that folder.

4. Run the guided setup:

```bash
uv run setup_wizard.py
```

It asks for your broker and keys, sets up DRIP, then covers weights, an optional limit per run, valuations and REIT reviews, checks everything, then shows a sample plan. It never places an order, and you can run it again at any time.

## Use

```bash
uv run bot.py                    # show the plan, place nothing
uv run bot.py --simulate 500     # plan a pretend $500 deposit
uv run bot.py --execute          # Alpaca: place the orders (paper by default)
uv run setup_wizard.py --check   # what needs attention
```

Each run invests all the cash in the account except a small buffer, so keep only money you want invested there. A new Alpaca paper account starts with a large practice balance, and the first `--execute` invests it. To spread money out instead, set a limit with `uv run setup_wizard.py --step amount`.

Keep it current: `--step valuations` monthly, `--step reviews` each quarter (both on `setup_wizard.py`).

## Dividends: DRIP on by default

| | DRIP on (default) | DRIP off (power users) |
|---|---|---|
| Dividends | Buy more of the holding that paid them | Arrive as cash; the bot sends them to what's light or cheap |
| Effort | None | Run the bot regularly, or the cash sits idle |
| Best for | Most people | People who run it weekly and want every dollar steered |

Choose with `uv run setup_wizard.py --step drip`. The setting can't change your broker, so match it there:

- **Robinhood app:** Account > Menu (3 bars) > Investing > Dividend Reinvestment, then pick the holdings to reinvest. [Robinhood's guide](https://robinhood.com/us/en/support/articles/dividend-reinvestment/)
- **Alpaca:** paper accounts don't simulate dividends. If your real account doesn't offer DRIP, it works like DRIP off.

To run the bot automatically, see [docs/SCHEDULE.md](docs/SCHEDULE.md).

The full rules are in [docs/STRATEGY.md](docs/STRATEGY.md). AI agents should follow [AGENTS.md](AGENTS.md).

## Real money on Alpaca

Off by default. It needs all three: `ALPACA_LIVE_*` keys in `.env`, `"live": true` in `config.json`, and `--live` on every run. Run it on paper first.

## Tests

```bash
uv run tests/test_rules.py
```

## Disclaimer

Not investment or tax advice. You are responsible for every order placed with this software. Every holding is a stock fund or a stock, and any of them can lose half its value or more.
