# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Tests for the money rules and setup. No network or keys needed.

Run:  uv run tests/test_rules.py
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot
import setup_wizard as wizard

REPO = Path(__file__).resolve().parent.parent
TODAY = datetime.now(timezone.utc).date().isoformat()


def val(pe, normal, as_of=TODAY):
    return {"pe": pe, "normal_pe": normal, "as_of": as_of}


def review(when=TODAY, **changes):
    return {"reviewed": when, "cash_flow_growing": True, "dividend_covered": True,
            "debt_ok": True, **changes}


def with_reits(pld, eqix, **changes):
    targets = {"SPYM": .3, "QQQM": .2, "SCHD": .2, "AVUV": .2, "ENFR": None}
    return {**CFG, "targets": targets, "reits": {
        "target": .1, "max_each": .05, "review_max_age_days": 130,
        "stocks": {"PLD": pld, "EQIX": eqix}}, **changes}


CFG = {"reits": {"target": None, "max_each": .05, "review_max_age_days": 130,
                 "stocks": {"PLD": None, "EQIX": None}},
       "valuation_max_age_days": 45, "valuations": {"SPYM": val(19, 19), "QQQM": val(14, 24)},
       "live": False, "max_tilt": 0.2, "max_per_run": 500, "cash_buffer": 5,
       "targets": {"SPYM": .25, "QQQM": .25, "SCHD": .25, "AVUV": .25}}


class FakeApi(bot.Alpaca):
    base = "https://paper-api.alpaca.markets"

    def __init__(self, cash="1000", is_open=True, open_orders=(), positions=()):
        self.cash, self.is_open = cash, is_open
        self.open_orders, self.positions = list(open_orders), list(positions)
        self.sent = []

    def call(self, path, body=None, **params):
        if body:
            self.sent.append(body)
            return {"id": "x"}
        return {"/v2/account": {"cash": self.cash, "buying_power": "99999"},
                "/v2/positions": self.positions, "/v2/orders": self.open_orders,
                "/v2/clock": {"is_open": self.is_open}}[path]


def go(api, execute=True, cfg=CFG, **kw):
    with mock.patch.object(bot, "log"):
        return bot.run(cfg, api, execute, out=lambda *_: None, **kw)


class Tests(unittest.TestCase):
    def test_empty_account_follows_targets(self):
        self.assertEqual(bot.allocate(400, {}, CFG["targets"]), dict.fromkeys(CFG["targets"], 100))

    def test_underweight_gets_the_money(self):
        orders = bot.allocate(100, {"SPYM": 1000, "QQQM": 1000, "SCHD": 1000, "AVUV": 500},
                              CFG["targets"])
        self.assertEqual(orders, {"AVUV": 100})

    def test_never_spends_more_than_amount(self):
        for amount in (1, 1.5, 3.33, 10.01, 99.99, 500):
            for h in ({}, {"SPYM": 50}, {"AVUV": 7, "SCHD": 900}):
                orders = bot.allocate(amount, h, CFG["targets"])
                total = sum(orders.values())
                self.assertLessEqual(total, amount + 1e-9)
                self.assertGreater(total, amount - 0.05)
                self.assertTrue(all(v >= 1 for v in orders.values()))

    def test_cheaper_fund_gets_more_within_limit(self):
        api = FakeApi()
        go(api)
        buys = {o["symbol"]: float(o["notional"]) for o in api.sent}
        self.assertGreater(buys["QQQM"], buys["SCHD"])
        self.assertGreater(buys["SCHD"], buys["SPYM"])
        t = bot.tilted_targets(CFG["targets"], {"SPYM": -5, "QQQM": 5}, .2)
        self.assertAlmostEqual(sum(t.values()), 1)
        self.assertAlmostEqual(t["QQQM"], .30)
        self.assertAlmostEqual(t["SPYM"], .20)

    def test_old_or_missing_valuations_are_ignored(self):
        cheap, skipped = bot.cheapness(
            {"SPYM": val(10, 20, "2026-01-01"), "QQQM": val(18, 24, "2026-03-01"), "AVUV": None},
            CFG["targets"], 45, date(2026, 3, 10))
        self.assertEqual(cheap, {"QQQM": .25})
        self.assertEqual(set(skipped), {"SPYM", "SCHD", "AVUV"})
        self.assertEqual(bot.tilted_targets(CFG["targets"], cheap, .2), CFG["targets"])

    def bought(self, cfg):
        api = FakeApi()
        go(api, cfg=cfg)
        return {o["symbol"]: float(o["notional"]) for o in api.sent}

    def test_reviewed_reits_are_bought_up_to_the_cap(self):
        cheap = {"PLD": {"yield": 9, "normal_yield": 3, "as_of": TODAY}, "SPYM": val(20, 20)}
        buys = self.bought(with_reits(review(), review(), valuations=cheap))
        self.assertLessEqual(buys["PLD"], 25)  # 5% of $500 even though it looks very cheap
        self.assertIn("EQIX", buys)
        self.assertNotIn("ENFR", buys)
        self.assertGreater(sum(buys.values()), 499.9)

    def test_reits_without_a_passing_review_are_skipped(self):
        for bad in (review(None), review("2020-01-01"), review("2999-01-01"),
                    review(debt_ok=False), review(dividend_covered=None)):
            buys = self.bought(with_reits(review(), bad))
            self.assertNotIn("EQIX", buys)
            self.assertLessEqual(buys["PLD"], 25)  # does not inherit EQIX's share
            self.assertGreater(sum(buys.values()), 499.9)

    def test_high_yield_counts_as_cheap(self):
        v = {"PLD": {"yield": 4, "normal_yield": 3, "as_of": TODAY}}
        today = datetime.now(timezone.utc).date()
        self.assertEqual(bot.cheapness(v, ["PLD"], 45, today)[0], {"PLD": .25})

    def test_refuses_reit_target_above_cap(self):
        cfg = with_reits(review(), review())
        cfg["reits"]["max_each"] = .04
        with self.assertRaises(bot.BotError):
            go(FakeApi(), cfg=cfg)

    def test_robinhood_writes_a_ticket_and_never_orders(self):
        now = datetime.now(timezone.utc)
        prices = mock.Mock()
        prices.prices.side_effect = lambda symbols: {s: 10.0 for s in symbols}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(bot, "DATA", Path(d)):
            path = Path(d) / "robinhood_holdings.csv"
            path.write_text("symbol,quantity,average_cost\nCASH,105,\nSPYM,2,80\nNVDA,5,100\n")
            api = bot.Robinhood(path, prices, now)
            self.assertEqual(api.snapshot(["SPYM", "AVUV"]), {"cash": 105, "holdings": {"SPYM": 20, "NVDA": 50}, "unpriced": []})
            go(api, execute=False)
            ticket = next(Path(d).glob("orders/robinhood_ticket_*.csv")).read_text().splitlines()
            self.assertEqual(ticket[0], "side,symbol,dollars")
            self.assertTrue(all(row.startswith("buy,") for row in ticket[1:]))
            with self.assertRaises(bot.BotError):
                go(api, execute=True)
            os.utime(path, (now.timestamp() - 90000,) * 2)
            with self.assertRaises(bot.BotError):
                api.snapshot(["SPYM"])
            for bad in ("symbol,quantity\nSPYM,2\n", "symbol,quantity\nCASH,9\nSPYM,1\nSPYM,2\n"):
                path.write_text(bad)
                with self.assertRaises(bot.BotError):
                    api.snapshot(["SPYM"])

    def test_ignored_holdings_are_reported(self):
        def report(positions):
            lines = []
            bot.run(CFG, FakeApi(positions=positions), False, out=lambda x="": lines.append(str(x)))
            return "\n".join(lines)
        spym = {"symbol": "SPYM", "market_value": "100"}
        self.assertNotIn("Ignoring", report([spym]))
        self.assertIn("Ignoring $50.00 outside this plan, which NOW% leaves out: OLD $50.00",
                      report([spym, {"symbol": "OLD", "market_value": "50"}]))

    def test_unpriced_outside_holding_does_not_stop_the_run(self):
        def prices(symbols):
            if "OTCX" in symbols:
                raise bot.BotError("no price")
            return {s: 10.0 for s in symbols}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "h.csv"
            path.write_text("symbol,quantity\nCASH,9\nSPYM,1\nOLD,2\nOTCX,3\n")
            snap = bot.Robinhood(path, mock.Mock(prices=prices)).snapshot(["SPYM"])
        self.assertEqual(snap, {"cash": 9, "holdings": {"SPYM": 10, "OLD": 20}, "unpriced": ["OTCX"]})
        self.assertIn("OTCX (no price)", bot.ignored_line(snap["holdings"], {"SPYM"}, snap["unpriced"]))

    def test_environment_variables_work_without_a_line_in_env(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict("os.environ", {"ALPACA_API_KEY": "real", "UNRELATED": "x"}):
            path = Path(d) / ".env"
            self.assertEqual(bot.load_env(path)["ALPACA_API_KEY"], "real")
            path.write_text("ALPACA_API_KEY=file\nBROKER=alpaca\n")
            env = bot.load_env(path)
            self.assertEqual((env["ALPACA_API_KEY"], env["BROKER"]), ("real", "alpaca"))
            self.assertNotIn("UNRELATED", env)

    def test_example_has_no_valuations_to_copy(self):
        example = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(set(example["valuations"].values()), {None})

    def test_mixed_pe_sources_are_flagged(self):
        for a, b, expected in (("FactSet", "factset ", False), ("FactSet", "Nasdaq", True), ("FactSet", "", True)):
            lines = []
            cfg = {**CFG, "valuations": {"SPYM": {**val(17, 19), "source": a}, "QQQM": {**val(17, 23), "source": b}}}
            bot.run(cfg, FakeApi(), False, out=lambda x="": lines.append(str(x)))
            self.assertEqual("CHECK VALUATIONS" in "\n".join(lines), expected)

    def test_example_config_is_valid(self):
        bot.validate(json.loads((bot.ROOT / "config.example.json").read_text(encoding="utf-8")))

    def test_wizard_saves_answers(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(wizard, "ROOT", Path(d)), \
                mock.patch.object(bot, "ROOT", Path(d)), mock.patch("builtins.print"):
            for name in ("config.example.json", ".env.example"):
                (Path(d) / name).write_text((REPO / name).read_text(encoding="utf-8"), encoding="utf-8")
            wizard.create_files()
            with mock.patch("builtins.input", side_effect=["robinhood"]):
                wizard.step_broker()
            with mock.patch.object(wizard, "getpass", side_effect=["k", "s"]):
                wizard.step_keys()
            env = bot.load_env(Path(d) / ".env")
            self.assertEqual((env["BROKER"], env["ALPACA_API_KEY"], env["ALPACA_SECRET_KEY"]),
                             ("robinhood", "k", "s"))
            # Weights: 90% is rejected and asked again, then 100% is saved.
            with mock.patch("builtins.input", side_effect=["n", *"40 10 25 15 0 0".split(),
                                                           *"50 10 25 15 0 0".split()]):
                wizard.step_weights()
            cfg = bot.load_config()
            self.assertEqual(cfg["targets"]["SPYM"], .5)
            self.assertIsNone(cfg["targets"]["ENFR"])
            self.assertIsNone(cfg["reits"]["target"])
            with mock.patch("builtins.input", side_effect=["y", "y", "y", "n", "y", ""]):
                wizard.step_weights()      # keep
                wizard.step_reviews()      # PLD fails debt; EQIX: blank at 2nd question = skip
            stocks = bot.load_config()["reits"]["stocks"]
            self.assertIs(stocks["PLD"]["debt_ok"], False)
            self.assertIsNone(stocks["EQIX"]["reviewed"])
            with mock.patch("builtins.input", side_effect=["", "", "yield", "3.02", "3.28", "",
                                                           "", "", "", ""]):
                wizard.step_valuations()
            v = bot.load_config()["valuations"]
            self.assertEqual((v["SCHD"]["yield"], v["SCHD"]["normal_yield"]), (3.02, 3.28))
            self.assertIsNone(v["SPYM"])

    def test_drip_defaults_on_and_can_be_turned_off(self):
        example = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
        self.assertIs(example["drip"], True)
        for broker, answers, saved, expected in (
                ("robinhood", ["", ""], True, "switch it On"),
                ("robinhood", ["maybe", "off", ""], False, "Switch it Off"),
                ("alpaca", ["", ""], True, "turn DRIP on"),
                ("alpaca", ["off", ""], False, "make sure DRIP is off")):
            with mock.patch.object(bot, "load_env", return_value={"BROKER": broker}), \
                    mock.patch.object(bot, "load_config", return_value=dict(example)), \
                    mock.patch.object(wizard, "save_config") as save, \
                    mock.patch("builtins.input", side_effect=answers), \
                    mock.patch("builtins.print") as shown:
                wizard.step_drip()
            self.assertIs(save.call_args.args[0]["drip"], saved)
            self.assertIn(expected, " ".join(str(c.args[0]) for c in shown.call_args_list))

    def test_plan_shows_drip_setting(self):
        for cfg, expected in ((CFG, "DRIP on"), ({**CFG, "drip": False}, "DRIP off")):
            lines = []
            bot.run(cfg, FakeApi(), False, out=lines.append)
            self.assertIn(expected, " ".join(lines))

    def test_orders_are_capped_buys_only(self):
        api = FakeApi(cash="100000")
        go(api)
        self.assertTrue(all(o["side"] == "buy" for o in api.sent))
        self.assertLessEqual(sum(float(o["notional"]) for o in api.sent), 500)

    def test_no_limit_by_default_and_limit_is_explained(self):
        example = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
        self.assertIsNone(example["max_per_run"])
        self.assertEqual(bot.investable(2000, {**CFG, "max_per_run": None}), 1995)
        self.assertEqual(bot.investable(-50, {**CFG, "max_per_run": None}), 0)
        for cap, expected in ((None, False), (500, True)):
            api, lines = FakeApi(cash="2000"), []
            with mock.patch.object(bot, "log"):
                bot.run({**CFG, "max_per_run": cap}, api, True, out=lines.append)
            self.assertAlmostEqual(sum(float(o["notional"]) for o in api.sent), cap or 1995, delta=.05)
            self.assertIs("$1,495.00 is waiting" in " ".join(lines), expected)

    def test_never_uses_margin(self):
        for cash in ("-50", "0", "5"):
            api = FakeApi(cash=cash)
            go(api)
            self.assertEqual(api.sent, [])

    def test_plan_only_sends_nothing(self):
        api = FakeApi()
        go(api, execute=False)
        go(api, execute=False, simulate=300)
        self.assertEqual(api.sent, [])

    def test_refuses_when_closed_or_orders_pending(self):
        for api in (FakeApi(is_open=False), FakeApi(open_orders=[{"symbol": "SPYM"}])):
            with self.assertRaises(bot.BotError):
                go(api)
            self.assertEqual(api.sent, [])

    def test_refuses_bad_weights_and_future_dates(self):
        with self.assertRaises(bot.BotError):
            go(FakeApi(), cfg={**CFG, "targets": {"SPYM": .5, "AVUV": .4}})
        with self.assertRaises(bot.BotError):
            bot.cheapness({"SPYM": val(10, 20, "2026-03-11")}, ["SPYM"], 45, date(2026, 3, 10))

    def test_review_window_spans_the_year_end_report(self):
        example = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(example["reits"]["review_max_age_days"], 130)
        q3 = review("2026-11-01")
        self.assertIsNone(bot.review_problem(q3, 130, date(2027, 3, 5)))  # 10-K filed late Feb
        self.assertEqual(bot.review_problem(q3, 130, date(2027, 3, 12)), "review is 131 days old")

    def test_check_notes_an_old_review_window(self):
        example = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
        for days, noted in ((100, True), (130, False)):
            cfg = {**example, "reits": {**example["reits"], "review_max_age_days": days}}
            with mock.patch.object(bot, "load_config", return_value=cfg), \
                    mock.patch.object(bot, "load_env", return_value={}), \
                    mock.patch.object(bot, "connect", side_effect=bot.BotError("no keys")), \
                    mock.patch("builtins.print") as printed:
                wizard.check()
            text = "\n".join(str(c.args[0]) for c in printed.call_args_list if c.args)
            self.assertEqual("reviews expire after 100 days" in text, noted)


if __name__ == "__main__":
    unittest.main()
