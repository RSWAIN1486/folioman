# Dashboard returns

Use **Both**, **Mutual funds**, or **Stocks** at the top of the dashboard to
switch the value chart, returns, allocation, and holdings together. **Both**
shows the full portfolio, including any other asset classes. The filtered chart
includes historical positions that have since been sold.

**Reset zoom**, below the chart's slider, restores the selected time range and
rescales the Y-axis. On charts without a time-range preset, it restores the full
history.

The dashboard uses two different invested amounts:

- **Invested** beside net worth is the FIFO cost basis of units still held.
- **All-time invested** below the chart is lifetime buys and transfers in, minus
  sells, transfers out, and cash dividends, through the latest plotted value
  date. Reinvested proceeds count only when they appear as a new cash buy.

**All-time returns** are the latest plotted value minus all-time invested.
Their percentage is that gain divided by all-time invested, not an annualized
rate. The return-window selector's **All time** option uses the same figures.
**XIRR** remains the separate annualized, money-weighted return.

Only complete ledger transactions contribute to these lifetime cashflows. If
transaction history is unavailable, the dashboard does not substitute the
still-held cost basis. A zero or negative net investment has no meaningful
absolute-return denominator, so the percentage is unavailable while the rupee
amounts remain visible.

## Yearly allocation

- **Invested by year** breaks down all-time invested by calendar year: buys and
  transfers in, minus sells, transfers out, and cash dividends. The center shows
  the same net amount as the all-time invested card. Years with net withdrawals
  are labelled, and their slices are sized by the magnitude of the withdrawal.
- **Returns by year** shows the change in portfolio value minus net cash flows
  within each calendar year, through the latest available valuation. Losses are
  labelled in the donut, slice sizes show magnitude, and the center shows the
  signed net result across the displayed years.

The Allocation card opens on **Funds** by default and remembers the last view
selected in the browser.
