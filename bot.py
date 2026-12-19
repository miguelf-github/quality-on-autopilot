# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Quality on Autopilot: a buy-only index fund bot. Standard library only.

  uv run bot.py                    show the plan, place nothing
  uv run bot.py --simulate 500     show the plan for a pretend $500 deposit
  uv run bot.py --execute          Alpaca: place orders (paper unless config "live" is true)
  uv run bot.py --execute --live   Alpaca: place REAL orders (also needs "live": true)

With BROKER=robinhood it writes an order ticket and never places orders.
There is deliberately no sell code in this file.
"""
import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
PAPER_URL, LIVE_URL = "https://paper-api.alpaca.markets", "https://api.alpaca.markets"
DATA_URL = "https://data.alpaca.markets"
MIN_ORDER = 1.0  # Alpaca's minimum dollar amount for a fractional order
FULL_TILT_GAP = 0.20
MAX_HOLDINGS_AGE_HOURS = 24
REVIEW_CHECKS = ("cash_flow_growing", "dividend_covered", "debt_ok")

ENV_KEYS = ("BROKER", "ALPACA_API_KEY", "ALPACA_SECRET_KEY", "ALPACA_LIVE_API_KEY", "ALPACA_LIVE_SECRET_KEY")


class BotError(Exception):
    """A condition under which the bot must not trade."""


def load_env(path=None):
    """Read KEY=value lines from .env. Real environment variables win,
    including settings that .env leaves out."""
    path = path or ROOT / ".env"
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, eq, value = line.partition("=")
            if eq and not name.lstrip().startswith("#"):
                values[name.strip()] = value.strip().strip("\"'")
    return {**values, **{k: v for k, v in os.environ.items() if k in values or k in ENV_KEYS}}


def load_config():
    path = ROOT / "config.json"
    if not path.exists():
        raise BotError("config.json not found; run: uv run setup_wizard.py")
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- pure logic ----------

def base_weights(cfg):
    """Weights for funds, and for the REIT group split equally. null = not bought yet."""
    funds = {s: w for s, w in cfg["targets"].items() if w is not None}
    reits = cfg["reits"]
    stocks = {}
    if reits["target"] is not None:
        stocks = {s: reits["target"] / len(reits["stocks"]) for s in reits["stocks"]}
    return funds, stocks


def validate(cfg):
    funds, stocks = base_weights(cfg)
    weights = {**funds, **stocks}
    if not funds or any(w <= 0 for w in weights.values()):
        raise BotError("set at least one fund, and make every weight above 0 (or null)")
    if len(weights) != len(funds) + len(stocks):
        raise BotError("a REIT is also listed under targets")
    if abs(sum(weights.values()) - 1) > 1e-6:
        raise BotError(f"target weights add up to {sum(weights.values()):.4f}, not 1.0")
    if any(w > cfg["reits"]["max_each"] + 1e-9 for w in stocks.values()):
        raise BotError("the REIT target gives each stock more than max_each")
    if not 0 <= cfg["max_tilt"] <= 0.5:
        raise BotError("max_tilt must be between 0 and 0.5")
    cap = cfg["max_per_run"]
    if (cap is not None and cap <= 0) or cfg["cash_buffer"] < 0:
        raise BotError("max_per_run must be positive or null, and cash_buffer not negative")


def review_problem(review, max_age_days, today):
    """Why a single stock may not be bought, or None if its review is current and passes."""
    if not review["reviewed"]:
        return "not reviewed yet"
    age = (today - date.fromisoformat(review["reviewed"])).days
    if age < 0:
        return "review date is in the future"
    if age > max_age_days:
        return f"review is {age} days old"
    failed = [c for c in REVIEW_CHECKS if review[c] is not True]
    return "failed " + ", ".join(failed) if failed else None


def fill_from_funds(funds, stocks):
    """Scale the funds so that, with the stocks as given, everything adds up to 1."""
    scale = (1 - sum(stocks.values())) / sum(funds.values())
    return {**{s: w * scale for s, w in funds.items()}, **stocks}


def cheapness(valuations, symbols, max_age_days, today):
    """Discount of each P/E (or yield) to its own normal level (0.10 = 10% cheaper).

    Compared with its own history because small value always has a lower P/E than
    the Nasdaq. Funds with missing or old figures are left out, with a reason.
    """
    cheap, skipped = {}, {}
    for s in symbols:
        v = valuations.get(s)
        if not v:
            skipped[s] = "no valuation entered"
            continue
        age = (today - date.fromisoformat(v["as_of"])).days
        # A high yield means a low price, so yield is compared the other way up.
        now, normal = ((v["pe"], v["normal_pe"]) if "pe" in v
                       else (v["normal_yield"], v["yield"]))
        if now <= 0 or normal <= 0:
            raise BotError(f"{s}: valuation figures must be above 0")
        if age < 0:
            raise BotError(f"{s}: valuation date {v['as_of']} is in the future")
        if age > max_age_days:
            skipped[s] = f"valuation is {age} days old"
        else:
            cheap[s] = 1 - now / normal
    return cheap, skipped


def mixed_sources(valuations, cheap):
    """True if the P/E figures in use don't all name the same source."""
    sources = {(valuations[s].get("source") or "not named").strip().lower()
               for s in cheap if "pe" in valuations[s]}
    return len(sources) > 1


def tilted_targets(targets, cheap, max_tilt):
    """Nudge targets toward cheaper funds, by at most max_tilt before rescaling.

    A fund 20 points cheaper than the average gets the full nudge. Funds without
    a valuation get none; with fewer than two there is nothing to compare.
    """
    if len(cheap) < 2:
        return dict(targets)
    avg = sum(cheap.values()) / len(cheap)
    raw = {s: w * (1 + max_tilt * max(-1, min(1, (cheap.get(s, avg) - avg) / FULL_TILT_GAP)))
           for s, w in targets.items()}
    total = sum(raw.values())
    return {s: w / total for s, w in raw.items()}


def allocate(amount, holdings, targets):
    """Split amount across funds in proportion to how far each is below target."""
    if amount < MIN_ORDER:
        return {}
    total = amount + sum(holdings.get(s, 0) for s in targets)
    gaps = {s: max(0.0, w * total - holdings.get(s, 0)) for s, w in targets.items()}
    while gaps:
        gap_sum = sum(gaps.values())
        orders = {s: amount * g / gap_sum for s, g in gaps.items()}
        # Drop the smallest order if it is too small, and respread its money.
        smallest = min(orders, key=orders.get)
        if orders[smallest] >= MIN_ORDER or len(orders) == 1:
            break
        del gaps[smallest]
    cents = Decimal("0.01")
    rounded = {s: float(Decimal(str(v)).quantize(cents, ROUND_DOWN))
               for s, v in orders.items()}
    return {s: v for s, v in rounded.items() if v >= MIN_ORDER}


def investable(cash, cfg):
    """Cash only: never borrows, keeps the buffer, obeys the optional limit."""
    spare = max(0.0, cash - cfg["cash_buffer"])
    return spare if cfg["max_per_run"] is None else min(spare, cfg["max_per_run"])


# ---------- Alpaca ----------

class Alpaca:
    def __init__(self, live, env):
        # Separate names so paper keys and live keys cannot be mixed up.
        prefix = "ALPACA_LIVE" if live else "ALPACA"
        key, secret = env.get(prefix + "_API_KEY"), env.get(prefix + "_SECRET_KEY")
        if not key or not secret:
            raise BotError(f"{prefix}_API_KEY and {prefix}_SECRET_KEY are not set in .env")
        self.base = LIVE_URL if live else PAPER_URL
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
                        "Content-Type": "application/json"}

    def call(self, path, body=None, base=None, **params):
        url = (base or self.base) + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url, headers=self.headers, data=json.dumps(body).encode() if body else None)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            raise BotError(f"Alpaca {e.code} on {path}: {e.read().decode(errors='replace')}")
        except OSError as e:
            # Never retried: an order may have gone through before the failure.
            raise BotError(f"network problem on {path}: {e}")


    def prices(self, symbols):
        trades = self.call("/v2/stocks/trades/latest", base=DATA_URL,
                           symbols=",".join(symbols), feed="iex")["trades"]
        missing = [s for s in symbols if s not in trades]
        if missing:
            raise BotError(f"no price for {', '.join(missing)}")
        return {s: float(trades[s]["p"]) for s in symbols}

    def snapshot(self, symbols):
        account = self.call("/v2/account")
        if account.get("trading_blocked") or account.get("account_blocked"):
            raise BotError("Alpaca reports this account is blocked from trading")
        return {"cash": min(float(account["cash"]), float(account["buying_power"])),
                "holdings": {p["symbol"]: float(p["market_value"])
                             for p in self.call("/v2/positions")}}


# ---------- Robinhood (order ticket only) ----------

class Robinhood:
    """Plans from data/robinhood_holdings.csv. Prices come from Alpaca's free data."""

    def __init__(self, path, alpaca, now=None):
        self.path, self.alpaca = path, alpaca
        self.now = now or datetime.now(timezone.utc)

    def snapshot(self, symbols):
        if not self.path.exists():
            raise BotError(f"{self.path.name} not found; run: uv run setup_wizard.py")
        saved = datetime.fromtimestamp(self.path.stat().st_mtime, timezone.utc)
        hours = (self.now - saved).total_seconds() / 3600
        if hours > MAX_HOLDINGS_AGE_HOURS:
            raise BotError(f"{self.path.name} was last saved {hours:.0f} hours ago; update it first")
        quantity = {}
        with self.path.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                s = row["symbol"].strip().upper()
                if s in quantity:
                    raise BotError(f"{s} is listed twice in {self.path.name}")
                quantity[s] = float(row["quantity"])
        if "CASH" not in quantity:
            raise BotError(f"{self.path.name} needs a CASH row")
        held = [s for s in symbols if quantity.get(s)]
        prices = self.alpaca.prices(held) if held else {}
        # Holdings outside the plan are only reported, so a missing price can't stop the run.
        unpriced = []
        for s in quantity:
            if quantity[s] and s != "CASH" and s not in symbols:
                try:
                    prices.update(self.alpaca.prices([s]))
                except BotError:
                    unpriced.append(s)
        return {"cash": quantity["CASH"], "holdings": {s: quantity[s] * p for s, p in prices.items()},
                "unpriced": unpriced}


def ignored_line(holdings, counted, unpriced=()):
    """One line on what NOW% leaves out, or None if it covers everything."""
    outside = {s: v for s, v in holdings.items() if s not in counted and v}
    if not outside and not unpriced:
        return None
    largest = sorted(outside, key=outside.get, reverse=True)
    names = [f"{s} ${outside[s]:,.2f}" for s in largest[:5]] + [f"{s} (no price)" for s in unpriced]
    more = f", and {len(largest) - 5} more" if len(largest) > 5 else ""
    return (f"Ignoring ${sum(outside.values()):,.2f} outside this plan, which NOW% leaves out: "
            f"{', '.join(names)}{more}")


def write_ticket(orders):
    path = DATA / "orders" / f"robinhood_ticket_{date.today().isoformat()}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["side", "symbol", "dollars"])
        w.writerows(["buy", s, f"{v:.2f}"] for s, v in orders.items())
    return path


# ---------- run ----------

def run(cfg, api, execute, simulate=None, out=print):
    validate(cfg)
    today = datetime.now(timezone.utc).date()
    funds, stocks = base_weights(cfg)
    reits, blocked = cfg["reits"], {}
    for s in stocks:
        why = review_problem(reits["stocks"][s], reits["review_max_age_days"], today)
        if why:
            blocked[s] = why
    # A blocked stock's share goes to the funds, never to the other stocks.
    stocks = {s: w for s, w in stocks.items() if s not in blocked}
    weights = fill_from_funds(funds, stocks)
    symbols = list(weights)
    if execute and isinstance(api, Robinhood):
        raise BotError("Robinhood mode only writes a ticket; it never places orders")
    snap = api.snapshot(symbols)
    holdings = {s: v for s, v in snap["holdings"].items() if s in weights}
    amount = simulate if simulate is not None else investable(snap["cash"], cfg)
    cheap, skipped = cheapness(cfg["valuations"], symbols, cfg["valuation_max_age_days"], today)
    tilted = tilted_targets(weights, cheap, cfg["max_tilt"])
    tilted = fill_from_funds({s: tilted[s] for s in funds},
                             {s: min(tilted[s], reits["max_each"]) for s in stocks})
    orders = allocate(amount, holdings, tilted)

    held = sum(holdings.values())
    out(f"\nHoldings ${held:,.2f}   Investing ${amount:,.2f}\n")
    counted = set(weights)
    if ignored := ignored_line(snap["holdings"], counted, snap.get("unpriced", ())):
        out(ignored + "\n")
    waiting = snap["cash"] - cfg["cash_buffer"] - amount
    if simulate is None and waiting >= MIN_ORDER:
        out(f"${waiting:,.2f} is waiting for later runs because of your ${cfg['max_per_run']:,.0f} limit\n")
    out("FUND    NOW%  TARGET%  TILTED%  VS NORMAL PRICE     BUY")
    for s in symbols:
        now = 100 * holdings.get(s, 0) / held if held else 0
        out(f"{s:<6}{now:6.1f}{100 * weights[s]:9.1f}{100 * tilted[s]:9.1f}"
            f"{f'{-100 * cheap[s]:+.0f}%' if s in cheap else '-':>17}{orders.get(s, 0):10,.2f}")

    out("Dividends: DRIP on, each holding buys more of itself" if cfg.get("drip", True) else
        "Dividends: DRIP off, they arrive as cash and are invested by this plan")
    for s, why in blocked.items():
        out(f"NOT BUYING {s}: {why}")
    unset = [s for s, w in cfg["targets"].items() if w is None]
    if reits["target"] is None:
        unset += reits["stocks"]
    if unset:
        out(f"No weight set yet: {', '.join(unset)}")
    if len(cheap) < 2:
        out("Valuation lean is off: it needs at least two current valuations (setup_wizard.py --step valuations)")
    else:
        for s, why in skipped.items():
            out(f"No valuation tilt for {s}: {why}")
    if mixed_sources(cfg["valuations"], cheap):
        out("CHECK VALUATIONS: P/E figures come from different sources, so the lean may be misleading")

    if not orders:
        out("\nNothing to invest.")
        return []
    if isinstance(api, Robinhood) and simulate is None:
        out(f"\nTicket: {write_ticket(orders)}\nNo orders were placed. Place these yourself.")
        return []
    if not execute:
        out("\nPlan only. No orders were placed.")
        return []

    if not api.call("/v2/clock")["is_open"]:
        raise BotError("the market is closed, so no orders were placed")
    pending = [o["symbol"] for o in api.call("/v2/orders", status="open", limit=500)
               if o["symbol"] in weights]
    if pending:
        raise BotError(f"orders still open for {', '.join(pending)}; not adding more")

    placed = []
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    for s, dollars in orders.items():
        # One id per fund per day: Alpaca rejects a repeat, so a double run can't double buy.
        order = api.call("/v2/orders", body={
            "symbol": s, "notional": f"{dollars:.2f}", "side": "buy", "type": "market",
            "time_in_force": "day", "client_order_id": f"indexbot-{day}-{s}"})
        placed.append((s, dollars, order["id"]))
        log(s, dollars, order["id"], api.base)
        out(f"Submitted: buy ${dollars:,.2f} of {s}")
    return placed


def log(symbol, dollars, order_id, base):
    path = DATA / "orders" / "alpaca_orders.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_utc", "account", "symbol", "dollars", "order_id"])
        w.writerow([datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "paper" if "paper" in base else "LIVE", symbol, f"{dollars:.2f}", order_id])


def connect(env, live=False):
    broker = (env.get("BROKER") or "alpaca").lower()
    if broker == "robinhood":
        return Robinhood(DATA / "robinhood_holdings.csv", Alpaca(False, env))
    if broker != "alpaca":
        raise BotError(f"BROKER must be alpaca or robinhood, not {broker}")
    return Alpaca(live, env)


def main(argv=None):
    p = argparse.ArgumentParser(description="Buy-only index fund bot")
    p.add_argument("--execute", action="store_true", help="place the orders (Alpaca)")
    p.add_argument("--live", action="store_true", help="confirm use of real money (Alpaca)")
    p.add_argument("--simulate", type=float, metavar="DOLLARS", help="plan a pretend deposit")
    args = p.parse_args(argv)
    report = []

    def out(line=""):
        print(line)
        report.append(str(line))

    error = None
    try:
        if args.simulate is not None and (args.execute or args.simulate <= 0):
            raise BotError("--simulate needs a positive amount and can't be used with --execute")
        cfg = load_config()
        api = connect(load_env(), args.live)
        if isinstance(api, Robinhood):
            if args.execute or args.live:
                raise BotError("Robinhood mode only writes a ticket; drop --execute and --live")
            out("Robinhood: plan and ticket only")
        else:
            if cfg["live"] != args.live:
                raise BotError('real money needs both "live": true in config.json and --live')
            out("*** REAL MONEY ***" if args.live else "Alpaca paper account (simulated money)")
        run(cfg, api, args.execute, args.simulate, out)
    except KeyError as e:
        error = f"STOPPED: missing setting or field {e}"
    except (BotError, ValueError) as e:
        error = f"STOPPED: {e}"
    if error:
        out(error)
    reports = DATA / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    (reports / f"run_{stamp}.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
