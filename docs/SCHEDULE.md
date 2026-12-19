# Running it automatically

With Alpaca, a weekly run works well: if there's no new cash, it does nothing. Run it during US market hours (9:30-16:00 New York time); outside them it stops without ordering. Each run is saved in `data/reports/`. Read the reports, because a stopped run doesn't alert you.

Test it by hand first. `--execute` places orders without asking.

**Windows** (Mondays at 10:33 local time; convert from New York time):

```bat
schtasks /Create /TN "Quality on Autopilot" /SC WEEKLY /D MON /ST 10:33 /TR "cmd /c cd /d C:\path\to\quality-on-autopilot && uv run bot.py --execute"
```

**macOS / Linux** (`crontab -e`, computer's local time):

```
33 10 * * 1 cd /path/to/quality-on-autopilot && uv run bot.py --execute
```

The computer must be on. To stop: `schtasks /Delete /TN "Quality on Autopilot"`, or delete the cron line.

**Robinhood** can't be fully automated here: update `data/robinhood_holdings.csv`, run `uv run bot.py`, then place the ticket yourself.
