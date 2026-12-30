"""Investors router: CRUD + folio listing, family-scoped filtering.

Every query is scoped to the authenticated advisor (``owned_by``) via the
helpers in ``api.auth`` — a missing *or* cross-advisor id returns 404 alike, so
ownership never leaks. PATCH applies only the fields present in the request body.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from django.conf import settings
from django.db import IntegrityError
from django.db.models import OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from folioman_core.models import SecurityType
from ninja import Query, Router, Status
from ninja.errors import HttpError
from pydantic import ValidationError

from folioman_app.api.auth import (
    families_for,
    get_owned_family,
    get_owned_investor,
    investors_for,
)
from folioman_app.api.schemas import (
    FolioOut,
    FundNavPeakOut,
    InvestorDetailOut,
    InvestorIn,
    InvestorOut,
    InvestorSummaryOut,
    InvestorUpdate,
    RosterAggregateOut,
    SchemeDetailOut,
    SecurityRef,
    TransactionIn,
    TransactionOut,
    ValuationStatusOut,
    ValueSeriesOut,
)
from folioman_app.models import Investor, NAVHistory, Security
from folioman_app.security.pan import pan_hash
from folioman_app.services.valuation import (
    build_investor_summary,
    build_roster_summary,
    build_scheme_detail,
    build_valuation_status,
    default_series_start,
    security_value_series,
    value_series,
)
from folioman_app.tasks.import_csv import create_manual_transaction

router = Router(tags=["investors"])

DashboardAsset = Literal["mf", "stocks"]
_DASHBOARD_TYPES: dict[DashboardAsset, frozenset[str]] = {
    "mf": frozenset({SecurityType.MF.value}),
    "stocks": frozenset({SecurityType.EQUITY.value, SecurityType.FOREIGN_EQUITY.value}),
}


@router.get("/", response=list[InvestorOut])
def list_investors(request, family_id: int | None = None, unaffiliated: bool = False):
    qs = investors_for(request)
    if unaffiliated:
        qs = qs.filter(family__isnull=True)
    elif family_id is not None:
        qs = qs.filter(family_id=family_id)
    return list(qs)


@router.post("/", response={201: InvestorOut})
def create_investor(request, payload: InvestorIn):
    data = payload.model_dump(exclude={"pan", "family_id"})
    investor = Investor(owned_by=request.auth, **data)
    if payload.family_id is not None:
        investor.family = get_owned_family(request, payload.family_id)
    if payload.pan:
        investor.set_pan(payload.pan)
    try:
        investor.save()
    except IntegrityError as exc:
        raise HttpError(409, "Another investor already has this PAN.") from exc
    return Status(201, investor)


@router.get("/aggregate", response=RosterAggregateOut)
def roster_aggregate(request, as_of: date | None = None):
    """Advisor-wide roster header. Declared before ``/{investor_id}`` so the literal
    path wins over the int param route."""
    investors = list(investors_for(request))
    family_count = families_for(request).count()
    return build_roster_summary(investors, family_count, as_of or date.today())


@router.get("/{investor_id}", response=InvestorDetailOut)
def get_investor(request, investor_id: int):
    return get_owned_investor(request, investor_id)


@router.patch("/{investor_id}", response=InvestorOut)
def update_investor(request, investor_id: int, payload: InvestorUpdate):
    investor = get_owned_investor(request, investor_id)
    data = payload.model_dump(exclude_unset=True)
    if "pan" in data:
        new_pan = data.pop("pan")
        # The PAN is the join key statements attach to. Once data is imported,
        # changing or clearing it would strand that data (a later statement with the
        # old PAN forks a fresh investor), so refuse — only a no-op resend is allowed.
        if investor.pan_locked and pan_hash(new_pan or "") != investor.pan_hash:
            raise HttpError(
                409,
                "This investor already has imported statements, so its PAN is locked — "
                "changing it would split their holdings across two records.",
            )
        investor.set_pan(new_pan)
    if "family_id" in data:
        family_id = data.pop("family_id")
        investor.family = get_owned_family(request, family_id) if family_id is not None else None
    for field, value in data.items():
        setattr(investor, field, value)
    try:
        investor.save()
    except IntegrityError as exc:
        raise HttpError(409, "Another investor already has this PAN.") from exc
    return investor


@router.delete("/{investor_id}", response={204: None})
def delete_investor(request, investor_id: int):
    get_owned_investor(request, investor_id).delete()
    return Status(204, None)


@router.get("/{investor_id}/summary", response=InvestorSummaryOut)
def investor_summary(
    request, investor_id: int, as_of: date | None = None, asset: DashboardAsset | None = None
):
    """Roster headline numbers: current INR value, tax-ready vs total holdings,
    items needing attention, and the last successful import date."""
    investor = get_owned_investor(request, investor_id)
    return build_investor_summary(
        investor, as_of or date.today(), _DASHBOARD_TYPES.get(asset) if asset else None
    )


@router.get("/{investor_id}/fund-nav-peaks", response=list[FundNavPeakOut])
def investor_fund_nav_peaks(request, investor_id: int):
    """Compare the latest NAV with the highest recorded NAV of the exact scheme."""
    investor = get_owned_investor(request, investor_id)
    history = NAVHistory.objects.filter(
        security_id=OuterRef("pk"), nav__gt=0, date__lte=date.today()
    )
    latest = history.order_by("-date")
    peak = history.order_by("-nav", "-date")
    securities = (
        Security.objects.filter(security_type=SecurityType.MF.value)
        .filter(
            Q(pk__in=investor.holdings.values("security_id"))
            | Q(pk__in=investor.transactions.values("security_id"))
        )
        .order_by("pk")
        .annotate(
            latest_date=Subquery(latest.values("date")[:1]),
            latest_nav=Subquery(latest.values("nav")[:1]),
            first_date=Subquery(history.order_by("date").values("date")[:1]),
            peak_date=Subquery(peak.values("date")[:1]),
            peak_nav=Subquery(peak.values("nav")[:1]),
        )
        .values("pk", "latest_nav", "latest_date", "first_date", "peak_nav", "peak_date")
    )
    results = []
    for row in securities:
        if row["latest_date"] == row["first_date"]:
            continue  # One point does not establish a useful peak comparison.
        row["security_id"] = row.pop("pk")
        row["below_peak_pct"] = (row["peak_nav"] - row["latest_nav"]) * 100 / row["peak_nav"]
        results.append(row)
    return results


@router.get("/{investor_id}/value-series", response=ValueSeriesOut)
def investor_value_series(
    request,
    investor_id: int,
    from_: date | None = Query(None, alias="from"),
    to: date | None = None,
    granularity: Literal["daily", "weekly", "monthly"] = "monthly",
    asset: DashboardAsset | None = None,
):
    """Net-worth-over-time, reconstructed from the ledger + NAV history. The final
    point matches the point-in-time ``/summary`` value for the same ``to`` date."""
    investor = get_owned_investor(request, investor_id)
    end = to or date.today()
    start = from_ or default_series_start(end)
    points = value_series(
        investor,
        from_=start,
        to=end,
        granularity=granularity,
        security_types=_DASHBOARD_TYPES.get(asset) if asset else None,
    )
    return {
        "investor_id": investor.id,
        "start": start,
        "end": end,
        "granularity": granularity,
        "points": points,
    }


@router.get("/{investor_id}/valuation-status", response=ValuationStatusOut)
def investor_valuation_status(request, investor_id: int):
    """Whether the day-wise valuation is ready (chart gate) or still computing —
    the dashboard polls this and shows a placeholder + provisional value meanwhile."""
    investor = get_owned_investor(request, investor_id)
    return build_valuation_status(investor)


@router.get("/{investor_id}/holdings/{security_id}", response=SchemeDetailOut)
def scheme_detail(request, investor_id: int, security_id: int, as_of: date | None = None):
    """One scheme's detail: identity, metrics, integrity, NAV history, ledger.
    404 if the investor has never held or transacted this security."""
    investor = get_owned_investor(request, investor_id)
    security = get_object_or_404(Security, id=security_id)
    held = (
        investor.transactions.filter(security=security).exists()
        or investor.holdings.filter(security=security).exists()
    )
    if not held:
        raise HttpError(404, "investor has no holding for this security")
    return build_scheme_detail(investor, security, as_of or date.today())


@router.get("/{investor_id}/holdings/{security_id}/value-series", response=ValueSeriesOut)
def scheme_value_series(
    request,
    investor_id: int,
    security_id: int,
    to: date | None = None,
    granularity: Literal["daily", "weekly", "monthly"] = "monthly",
):
    """One holding's worth over time (units held x NAV) with the invested baseline,
    over its full history. 404 if the investor has never transacted this security."""
    investor = get_owned_investor(request, investor_id)
    security = get_object_or_404(Security, id=security_id)
    held = (
        investor.transactions.filter(security=security).exists()
        or investor.holdings.filter(security=security).exists()
    )
    if not held:
        raise HttpError(404, "investor has no holding for this security")
    # A snapshot-only holding (no ledger) yields an empty series — the UI shows a
    # "no day-wise history" note, as the dashboard does for snapshot positions.
    end = to or date.today()
    start, points = security_value_series(investor, security, to=end, granularity=granularity)
    return {
        "investor_id": investor.id,
        "start": start,
        "end": end,
        "granularity": granularity,
        "points": points,
    }


@router.get("/{investor_id}/folios", response=list[FolioOut])
def list_folios(request, investor_id: int):
    investor = get_owned_investor(request, investor_id)
    return list(investor.folios.all())


@router.get("/{investor_id}/securities", response=list[SecurityRef])
def list_securities(request, investor_id: int):
    """Securities the investor has touched (any transaction or holding), name-sorted.

    Backs the merger/demerger acquirer picker — the acquiring company is almost
    always already in the portfolio (e.g. HDFCBANK after the HDFC merger)."""
    investor = get_owned_investor(request, investor_id)
    sec_ids = set(investor.transactions.values_list("security_id", flat=True))
    sec_ids |= set(investor.holdings.values_list("security_id", flat=True))
    sec_ids.discard(None)
    return list(Security.objects.filter(id__in=sec_ids).order_by("name"))


@router.get("/{investor_id}/transactions", response=list[TransactionOut])
def list_transactions(request, investor_id: int, asset: DashboardAsset | None = None):
    investor = get_owned_investor(request, investor_id)
    qs = investor.transactions.all()
    if asset is not None:
        qs = qs.filter(security__security_type__in=_DASHBOARD_TYPES[asset])
    return list(qs)


@router.post("/{investor_id}/transactions", response={201: TransactionOut})
def create_transaction(request, investor_id: int, payload: TransactionIn):
    """Manually add one transaction (security identified inline, upserted).

    Gated off by default in the first release (CAS/eCAS imports only). Flip
    ``FOLIOMAN_MANUAL_TXNS=1`` to enable; the logic below is unchanged.
    """
    if not settings.MANUAL_TRANSACTIONS_ENABLED:
        raise HttpError(503, "Manual transaction entry isn't available yet — import a CAS instead.")
    investor = get_owned_investor(request, investor_id)
    try:
        txn = create_manual_transaction(investor, payload.model_dump())
    except (ValueError, ValidationError) as exc:
        raise HttpError(422, str(exc)) from exc
    return Status(201, txn)
