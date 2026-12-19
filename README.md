# Quality on Autopilot: A Trading Bot

**Tax-efficient growth that buys what's cheap and never sells.** You add money; the bot buys low-cost index funds and two growth REITs, sending most of it to whatever is furthest below target and leaning toward what is cheap against its own history.

A companion to [Compound Crowns](https://github.com/miguelf-github/compound-crowns), which picks individual dividend growers.

| Holding | Role | Default target |
|---|---|---|
| SPYM | S&P 500 | 35% |
| SCHD | 100 US dividend stocks | 25% |
| QQQM | Nasdaq 100 | 15% |
| AVUV | US small cap value | 15% |
| ENFR | Energy infrastructure | 5% |
| PLD + EQIX | Growth REITs, split equally | 5% |

The defaults are one person's choice, not a recommendation. Setup lets you change them.

## Quick start

1. Install [uv](https://docs.astral.sh/uv/). There is nothing else to install.
2. Create a free [Alpaca](https://alpaca.markets/) account. You'll use its paper trading keys (practice money).
3. Run the guided setup:

```bash
uv run setup_wizard.py
```

It asks for your broker, keys, weights, spending limit, valuations and REIT reviews, checks everything, then shows a sample plan. It never places an order, and you can run it again at any time.

## Use

```bash
uv run bot.py                    # show the plan, place nothing
uv run bot.py --simulate 500     # plan a pretend $500 deposit
uv run bot.py --execute          # Alpaca: place the orders (paper by default)
uv run setup_wizard.py --check   # what needs attention
```

Keep it current: `--step valuations` monthly, `--step reviews` each quarter (both on `setup_wizard.py`).
To run it automatically, see [docs/SCHEDULE.md](docs/SCHEDULE.md).

## Two brokers

| | Alpaca | Robinhood |
|---|---|---|
| Money | Practice by default | Real |
| Who places orders | The bot, with `--execute` | You, from `data/orders/robinhood_ticket_<date>.csv` |
| Holdings come from | Your account | `data/robinhood_holdings.csv`, which you update before each run |

The full rules are in [docs/STRATEGY.md](docs/STRATEGY.md). AI agents should follow [AGENTS.md](AGENTS.md).

## Real money on Alpaca

Off by default. It needs all three: `ALPACA_LIVE_*` keys in `.env`, `"live": true` in `config.json`, and `--live` on every run. Run it on paper first.

## Tests

```bash
uv run tests/test_rules.py
```

## Disclaimer

Not investment or tax advice. You are responsible for every order placed with this software. Every holding is a stock fund or a stock, and any of them can lose half its value or more.
