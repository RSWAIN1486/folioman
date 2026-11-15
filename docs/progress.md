## Completed
- Added a repeatable hosted deployment script with local AMD64 builds, SSH image transfer, retained database backups, app health gating, singleton scheduler restart, optional Lightsail SSH-rule management, and public health verification.
- Removed the AI workspace, external model integrations, agent APIs, and encrypted chat storage from the web and desktop application.
- Added a dedicated local Caddy override for loopback HTTPS using Caddy's internal development CA; the hosted override remains public-domain-only.
- Added manual price-refresh actions in the Dashboard header and Settings → NAV freshness that refresh the advisor's tracked prices and recompute values immediately in both desktop and hosted/server mode.
- Replaced the fixed dashboard 1D-return card with a return-window selector (1 day through all time) and a dedicated all-time return block in the shared web/desktop frontend.
- Added all-time net invested beside all-time returns; the all-time percentage now shows absolute gain over net lifetime cash invested, while XIRR remains the annualized measure.
- Enabled mouse-wheel and trackpad zoom on value charts, with Y-axis bounds that rescale to the visible period, while retaining the draggable overview slider.
- Added Buy/Sell transaction markers to portfolio, asset-class, and individual-security value charts; the dashboard value chart now opens on all-time history.
- Automatic price refresh still runs on the shared 6-hour scheduler, with optional OS-level refresh while the desktop app is closed.

## In Progress
- Planned docs called out in [README.md](./README.md) are still being filled in as their features settle.

## Decisions
- Capped `cryptography` below 49 because its locked macOS wheel failed to load against the local OpenSSL runtime; 48.0.1 restores desktop tests without changing the PAN-encryption API.
- Manual price refresh is advisor-scoped and reuses the same backfill plus valuation pipeline as the scheduled refresh path.
- The investor dashboard's return-window card is computed client-side from the persisted value series plus complete ledger cashflows; `1D` uses the backend's last-trading-day delta. All-time net invested is buys/transfers-in minus sells/transfers-out/cash dividends, and all-time gain and absolute percentage share that base. Missing lifetime cashflows do not fall back to held cost basis.
- Read-only/demo instances keep the manual refresh control hidden; the backend still enforces write locks.
- Local server-mode source runs mirror Docker's split runtime: keep `folioman_server` and `folioman_server run-scheduler` running separately, or dashboards stay provisional after imports.
- MF catch-up backfill now repairs a missing previous trading-day NAV even when the latest NAV is already present, so dashboard 1D return uses the true latest two trading days in server mode.
- Memory-constrained Docker hosts run one Gunicorn worker with two threads; the valuation scheduler remains a singleton.

## Blockers
- None currently tracked.
