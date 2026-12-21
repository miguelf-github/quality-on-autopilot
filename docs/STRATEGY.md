# Strategy

## Each run
1. **Cash:** takes all your cash, minus `cash_buffer`. It never borrows. Set `max_per_run` to limit each run and spread large deposits out; `null` means no limit.
2. **Valuation lean:** compares each holding with its own history: P/E below normal, or yield above normal, counts as cheap. Targets shift toward cheaper holdings by at most `max_tilt` (20%) before rescaling. A holding 20 points cheaper than the average gets the full shift. Figures older than 45 days are ignored, and the lean needs at least two current figures. Set `max_tilt` to 0 to turn it off.
3. **Buy what's light:** splits the money among holdings below target, most to the furthest below.

Holdings are never compared with each other's P/E, because small value nearly always has a lower one than the Nasdaq. Cheap holdings can stay cheap for years, so this is a lean, not a bet.

## REITs (single stocks)
An index replaces its losers; a single stock doesn't. So:
- The group shares one target, split equally. Neither stock's target can pass `max_each` (5%).
- A stock is bought only if you reviewed its latest quarterly report in the last 130 days (`review_max_age_days`) and confirmed that cash flow per share is growing, it covers the dividend, and debt is under control. The longest gap between reports runs from the third-quarter report (late October or early November) to the year-end report (late February), about 115 to 125 days, so 130 leaves time to review the new one without blocking both REITs each winter.
- If a stock isn't cleared, its share goes to the funds, not to the other REIT.

## Dividends
**DRIP on (default, `"drip": true`):** dividends compound even if nobody runs the bot. The cost is some steering: they buy more of the holding that paid them, even when it is heavy or expensive. New deposits correct for that. DRIP doesn't know about REIT reviews, so if PLD or EQIX fails one, turn off DRIP for that stock.

**DRIP off (power users, `"drip": false`):** dividends arrive as cash and join new deposits, so every dollar follows the rules above, including the REIT reviews. Run the bot regularly, weekly for example, or the cash sits idle.

The setting records your choice and is shown on each plan. It can't change the broker, so DRIP must be switched there too.

## Taxes (US)
- The bot never sells, so it never realizes capital gains. Dividends are still taxable each year in a regular account.
- Reinvested dividends (DRIP) are taxed the same as dividends paid in cash.
- If you sell one of these holdings at a loss in any account, pause the bot and turn off DRIP for it. Buying it within 30 days before or after, even through DRIP, can trigger the wash sale rule. The bot can't see your other accounts.

## Limits
- With no selling, new deposits may be too small to correct drift in a large account.
- Percentages cover only the holdings in `config.json`. Everything else in the account is ignored, including a stock that failed its review. Each run says how much that is.
- A fund's P/E differs a lot between sources. In late November 2026 the Nasdaq 100's forward P/E was listed anywhere from 16.75 to 19.97. Use one source and one kind (forward or trailing) for **every** fund, not just for both numbers of one fund. The bot warns you if the P/E sources don't match. The example config has no valuations, so the lean stays off until you enter your own.
