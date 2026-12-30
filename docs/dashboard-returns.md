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

## Mutual fund NAV comparison

Open the **Mutual funds** asset-class detail from the dashboard. The Securities
table shows each fund's share of the mutual fund allocation and its matching
donut color. Sort by allocation or distance below the highest NAV on file.

The comparison uses the exact scheme's stored NAV history, not your purchase
price or portfolio value. Distance below peak is
`(highest recorded NAV - latest recorded NAV) / highest recorded NAV × 100`.
Check the latest NAV date and the history start date before comparing funds.
With fewer than two positive NAV observations, no comparison is shown.
The highest NAV on file may not be the fund's lifetime high, and a return to
that price is not guaranteed.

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
