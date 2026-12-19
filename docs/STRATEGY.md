# Strategy

## Each run
1. **Cash:** takes your cash, minus `cash_buffer`, up to `max_per_run`. It never borrows.
2. **Valuation lean:** compares each holding with its own history: P/E below normal, or yield above normal, counts as cheap. Targets shift toward cheaper holdings by at most `max_tilt` (20%) before rescaling. A holding 20 points cheaper than the average gets the full shift. Figures older than 45 days are ignored, and the lean needs at least two current figures. Set `max_tilt` to 0 to turn it off.
3. **Buy what's light:** splits the money among holdings below target, most to the furthest below.

Holdings are never compared with each other's P/E, because small value nearly always has a lower one than the Nasdaq. Cheap holdings can stay cheap for years, so this is a lean, not a bet.

## REITs (single stocks)
An index replaces its losers; a single stock doesn't. So:
- The group shares one target, split equally. Neither stock's target can pass `max_each` (5%).
- A stock is bought only if you reviewed its latest quarterly report in the last 100 days and confirmed that cash flow per share is growing, it covers the dividend, and debt is under control.
- If a stock isn't cleared, its share goes to the funds, not to the other REIT.

## Taxes (US)
- The bot never sells, so it never realizes capital gains. Dividends are still taxable each year in a regular account.
- Keep the broker's dividend reinvestment off. Dividends arrive as cash and go to what's light.
- If you sell one of these holdings at a loss in any account, pause the bot: buying it within 30 days before or after can trigger the wash sale rule. The bot can't see your other accounts.

## Limits
- With no selling, new deposits may be too small to correct drift in a large account.
- Percentages cover only the holdings in `config.json`. Everything else in the account is ignored.
- A fund's listed P/E differs between websites. Use the same source and the same kind (forward or trailing) for both numbers.
