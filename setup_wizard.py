# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Guided setup for Quality on Autopilot. Safe to run again at any time.

  uv run setup_wizard.py                     walk through everything
  uv run setup_wizard.py --step valuations   just one step (see --help)
  uv run setup_wizard.py --check             show what still needs attention
"""
import argparse
import shutil
import sys
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
import json

import bot

ROOT = Path(__file__).resolve().parent
REVIEW_DAYS = 130  # the default in config.example.json
QUESTIONS = {
    "cash_flow_growing": "Is cash flow per share (FFO or AFFO) growing?",
    "dividend_covered": "Does that cash flow comfortably cover the dividend?",
    "debt_ok": "Is debt under control?",
}


# ---------- helpers ----------

def ask(prompt, default=""):
    return input(f"  {prompt}{f' [{default}]' if default else ''}: ").strip() or default


def ask_number(prompt, default=""):
    while True:
        text = ask(prompt, default)
        if not text:
            return None
        try:
            value = float(text.replace("%", "").replace("$", "").replace(",", ""))
            if 0 <= value < float("inf"):
                return value
        except ValueError:
            pass
        print("  Please enter a number, 0 or higher.")


def today():
    return datetime.now(timezone.utc).date()


def save_config(cfg):
    (ROOT / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def save_env(name, value):
    path = ROOT / ".env"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    new = f"{name}={value}"
    kept = [new if line.split("=")[0].strip() == name else line for line in lines]
    path.write_text("\n".join(kept if new in kept else kept + [new]) + "\n", encoding="utf-8")


def create_files():
    for name, example in ((".env", ".env.example"), ("config.json", "config.example.json")):
        if not (ROOT / name).exists():
            shutil.copy(ROOT / example, ROOT / name)
            print(f"  Created {name}")


# ---------- steps ----------

def step_broker():
    print("  alpaca: the bot places orders, with practice money by default.")
    print("  robinhood: the bot writes an order ticket and you place it.")
    while (broker := ask("Broker", bot.load_env(ROOT / ".env").get("BROKER") or "alpaca").lower()) \
            not in ("alpaca", "robinhood"):
        print("  Type alpaca or robinhood.")
    save_env("BROKER", broker)


def step_keys():
    print("  Create PAPER keys at https://app.alpaca.markets (switch to the paper account first).")
    print("  Both brokers need them: Robinhood mode uses Alpaca's free prices.")
    print("  Already run another bot? Make a separate paper account for this one.")
    print("  Typing stays hidden. Press Enter to keep what you have.")
    for name, label in (("ALPACA_API_KEY", "Paper API key"), ("ALPACA_SECRET_KEY", "Paper secret key")):
        if value := getpass(f"  {label}: ").strip():
            save_env(name, value)


def step_robinhood():
    path = bot.DATA / "robinhood_holdings.csv"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "examples" / "robinhood_holdings.example.csv", path)
    print(f"  Put your real share counts and CASH in {path}")
    print("  The numbers there now are examples.")
    ask("Press Enter when it's saved")


def step_drip():
    cfg = bot.load_config()
    robinhood = (bot.load_env(ROOT / ".env").get("BROKER") or "alpaca").lower() == "robinhood"
    print("  on (default): each holding's dividends buy more of it, even if you never run the bot.")
    print("  off (power users): dividends arrive as cash, and the bot sends them to what's light or")
    print("  cheap. Only choose off if you'll run the bot regularly; otherwise the cash sits idle.")
    while (choice := ask("DRIP", "on" if cfg.get("drip", True) else "off").lower()) not in ("on", "off"):
        print("  Type on or off.")
    cfg["drip"] = choice == "on"
    save_config(cfg)
    print("  This setting can't change your broker, so match it there:")
    if not robinhood:
        print("  Paper account: nothing to do, because it doesn't simulate dividends.")
        if cfg["drip"]:
            print("  Real account: turn DRIP on if it's offered. If not, dividends arrive as cash")
            print("  and the bot invests them on its next run.")
        else:
            print("  Real account: make sure DRIP is off.")
    else:
        print("    1. Robinhood app: Account > Menu (3 bars) > Investing > Dividend Reinvestment")
        if cfg["drip"]:
            print("    2. Enable it, switch it On, and select each of this bot's holdings")
            print("  Check the list again after your first purchases, in case new holdings aren't selected.")
        else:
            print("    2. Switch it Off, or unselect this bot's holdings")
            print("  Include dividends in the CASH row before each run.")
    ask("Press Enter when done")


def show_weights(cfg):
    for s, w in cfg["targets"].items():
        print(f"    {s:<6}{100 * (w or 0):5.1f}%")
    print(f"    REITs {100 * (cfg['reits']['target'] or 0):5.1f}%  "
          f"(split equally: {', '.join(cfg['reits']['stocks'])})")


def step_weights():
    cfg = bot.load_config()
    show_weights(cfg)
    if ask("Keep these weights? y/n", "y").lower().startswith("y"):
        return
    while True:
        print("  Enter percentages that add up to 100. Use 0 to leave something out.")
        for s, w in list(cfg["targets"].items()):
            cfg["targets"][s] = (ask_number(s, f"{100 * (w or 0):g}") or 0) / 100 or None
        reits = cfg["reits"]
        reits["target"] = (ask_number("REITs, together", f"{100 * (reits['target'] or 0):g}") or 0) / 100 or None
        try:
            bot.validate(cfg)
            break
        except bot.BotError as e:
            print(f"  Not saved: {e}. Try again.")
    save_config(cfg)


def step_amount():
    cfg = bot.load_config()
    print("  By default each run invests all the cash in the account except a small buffer")
    print(f"  (${cfg['cash_buffer']:g}). Set a limit to spread large deposits over several runs. 0 means no limit.")
    amount = ask_number("Limit per run in dollars", f"{cfg['max_per_run'] or 0:g}")
    cfg["max_per_run"] = amount or None
    save_config(cfg)


def step_valuations():
    cfg = bot.load_config()
    print("  For each holding, compare today's figure with its own 5- or 10-year average.")
    print("  Take every P/E from ONE source, all the same kind (such as forward 12-month). Sources can")
    print("  differ by 20% on the same day, which makes a fund look cheap when it isn't.")
    source = ""
    print("  Use pe for broad funds, yield for dividend funds and REITs. Enter skips a holding.")
    reits = list(cfg["reits"]["stocks"])
    for s in [*cfg["targets"], *reits]:
        v = cfg["valuations"].get(s)
        now = "nothing entered"
        if v:
            kind = "pe" if "pe" in v else "yield"
            now = f"{kind} {v[kind]} vs normal {v['normal_' + kind]}, dated {v['as_of']}"
        kind = ask(f"{s} ({now}) - pe, yield or Enter to skip").lower()
        if kind not in ("pe", "yield"):
            continue
        current, normal = ask_number(f"{s} {kind} today"), ask_number(f"{s} average {kind}")
        if not current or not normal:
            print("  Skipped: both numbers are needed.")
            continue
        source = ask("Source", source)
        cfg["valuations"][s] = {kind: current, f"normal_{kind}": normal,
                                "as_of": today().isoformat(), "source": source}
        save_config(cfg)


def step_reviews():
    cfg = bot.load_config()
    print("  Single stocks are only bought after you check their latest quarterly report.")
    print("  Answer y or n. Press Enter to skip a company; it won't be bought until reviewed.")
    for s, review in cfg["reits"]["stocks"].items():
        print(f"  {s}")
        answers = {}
        for name, question in QUESTIONS.items():
            answer = ask(question + " y/n").lower()
            if answer not in ("y", "yes", "n", "no"):
                break
            answers[name] = answer.startswith("y")
        if len(answers) == len(QUESTIONS):
            review.update(answers, reviewed=today().isoformat())
            save_config(cfg)
        else:
            print(f"  Skipped {s}.")


# ---------- check ----------

def check():
    """Print what's ready and what isn't. Returns the number of blocking problems."""
    problems = 0

    def line(passed, label, fix=""):
        nonlocal problems
        problems += not passed
        print(f"  [{'ok' if passed else 'fix'}]  {label}" + (f"\n         -> {fix}" if not passed and fix else ""))

    try:
        cfg = bot.load_config()
        bot.validate(cfg)
        line(True, "weights add up to 100%")
    except (bot.BotError, ValueError, KeyError) as e:
        line(False, f"config.json: {e}", "uv run setup_wizard.py --step weights")
        return problems
    env = bot.load_env(ROOT / ".env")
    funds, stocks = bot.base_weights(cfg)
    try:
        api = bot.connect(env)
        alpaca = api.alpaca if isinstance(api, bot.Robinhood) else api
        alpaca.prices(list({**funds, **stocks}))
        line(True, "Alpaca keys and prices work")
        if alpaca is api:
            others = set(api.snapshot([])["holdings"]) - set(funds) - set(cfg["reits"]["stocks"])
            if others:
                print(f"  [note] this paper account also holds {', '.join(sorted(others))}. If another bot\n"
                      "         uses it, give this one its own paper account: they would share cash.")
        else:
            api.snapshot([*funds, *stocks])
            line(True, "Robinhood holdings file is readable and fresh")
    except (bot.BotError, ValueError, KeyError) as e:
        line(False, str(e), "uv run setup_wizard.py --step keys (or --step robinhood)")
    cheap, skipped = bot.cheapness(cfg["valuations"], [*funds, *stocks], cfg["valuation_max_age_days"], today())
    for s, why in skipped.items():
        print(f"  [note] {s}: {why}, so no valuation lean")
    if bot.mixed_sources(cfg["valuations"], cheap):
        print("  [note] P/E figures come from different sources, so the lean may be misleading")
    for s in stocks:
        if why := bot.review_problem(cfg["reits"]["stocks"][s], cfg["reits"]["review_max_age_days"], today()):
            print(f"  [note] {s} won't be bought: {why}")
    if cfg["reits"]["review_max_age_days"] < REVIEW_DAYS:
        print(f"  [note] reviews expire after {cfg['reits']['review_max_age_days']} days. The year-end report can come more\n"
              f"         than that after the third-quarter one; {REVIEW_DAYS} is the new default (review_max_age_days)")
    print(f"\n  {'Ready.' if not problems else f'{problems} to fix.'}")
    return problems


STEPS = {"broker": ("Choose a broker", step_broker), "keys": ("Alpaca paper keys", step_keys),
         "robinhood": ("Robinhood holdings", step_robinhood),
         "drip": ("Dividend reinvestment (DRIP)", step_drip), "weights": ("Target weights", step_weights),
         "amount": ("Limit per run (optional)", step_amount), "valuations": ("Valuations (monthly)", step_valuations),
         "reviews": ("REIT reviews (quarterly)", step_reviews)}


def main():
    p = argparse.ArgumentParser(description="Guided setup for Quality on Autopilot")
    p.add_argument("--step", choices=STEPS, help="run one step only")
    p.add_argument("--check", action="store_true", help="show what still needs attention")
    args = p.parse_args()
    if args.check:
        return 1 if check() else 0
    create_files()
    if args.step:
        STEPS[args.step][1]()
        return 0
    print("\nQuality on Autopilot setup. Nothing here places an order. Ctrl+C stops; finished steps are saved.")
    for name, (title, step) in STEPS.items():
        if name == "robinhood" and bot.load_env(ROOT / ".env").get("BROKER") != "robinhood":
            continue
        print(f"\n== {title} ==")
        step()
    print("\nSetup check")
    if check():
        return 1
    print("\nSample plan for a pretend $500 deposit")
    result = bot.main(["--simulate", "500"])
    print("\nNext: uv run bot.py shows your real plan. See docs/SCHEDULE.md to automate it.")
    return result


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Finished steps are saved; run it again to continue.")
    except bot.BotError as e:
        sys.exit(f"STOPPED: {e}")
