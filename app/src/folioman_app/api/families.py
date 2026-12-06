"""Families router: CRUD + combined aggregate valuation.

Every query is scoped to the authenticated advisor (``owned_by``) via the
helpers in ``api.auth``. Deleting a family demotes its investors to solo
(Investor.family is SET_NULL) — their data is untouched. The aggregate is
family-level valuation only; tax exports stay per-investor (each PAN files its
own ITR).
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from django.db import IntegrityError, transaction
from django.db.models import Count, DecimalField, F, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from folioman_core.models import TransactionType
from ninja import Query, Router, Status
from ninja.errors import HttpError

from folioman_app.api.auth import families_for, get_owned_family, investors_for
from folioman_app.api.schemas import (
    FamilyAggregateOut,
    FamilyCashActivityRow,
    FamilyCreateIn,
    FamilyDetailOut,
    FamilyIn,
    FamilyOut,
    InvestorOut,
    ValuationStatusOut,
    ValueSeriesOut,
)
from folioman_app.models import Family, Transaction
from folioman_app.services.valuation import (
    build_family_aggregate,
    build_family_valuation_status,
    default_series_start,
    family_value_series,
)

router = Router(tags=["families"])


def _with_count(qs):
    return qs.annotate(investor_count=Count("investors"))


@router.get("/", response=list[FamilyOut])
def list_families(request):
    return list(_with_count(families_for(request)))


@router.post("/", response={201: FamilyOut})
def create_family(request, payload: FamilyCreateIn):
    investor_ids = set(payload.investor_ids)
    try:
        with transaction.atomic():
            members = investors_for(request).filter(pk__in=investor_ids)
            if (
                investor_ids
                and set(members.select_for_update().order_by("pk").values_list("pk", flat=True))
                != investor_ids
            ):
                raise HttpError(404, "One or more selected investors could not be found.")

            family = Family.objects.create(owned_by=request.auth, name=payload.name)
            if investor_ids:
                members.update(family=family, updated_at=timezone.now())
    except IntegrityError as exc:
        if families_for(request).filter(name=payload.name).exists():
            raise HttpError(409, "A family with this name already exists.") from exc
        raise
    family.investor_count = len(investor_ids)
    return Status(201, family)


@router.get("/{family_id}", response=FamilyDetailOut)
def get_family(request, family_id: int):
    family = get_owned_family(request, family_id)
    return FamilyDetailOut(
        id=family.id,
        name=family.name,
        investor_count=family.investors.count(),
        created_at=family.created_at,
        investors=[InvestorOut.from_orm(i) for i in family.investors.all()],
    )


@router.patch("/{family_id}", response=FamilyOut)
def update_family(request, family_id: int, payload: FamilyIn):
    family = get_owned_family(request, family_id)
    family.name = payload.name
    family.save()
    family.investor_count = family.investors.count()
    return family


@router.delete("/{family_id}", response={204: None})
def delete_family(request, family_id: int):
    get_owned_family(request, family_id).delete()
    return Status(204, None)


@router.get("/{family_id}/aggregate", response=FamilyAggregateOut)
def family_aggregate(request, family_id: int, as_of: date | None = None):
    family = get_owned_family(request, family_id)
    return build_family_aggregate(family, as_of or date.today())


@router.get("/{family_id}/cash-activity", response=list[FamilyCashActivityRow])
def family_cash_activity(request, family_id: int):
    """Complete cash activity grouped by day and type, without statement details."""
    family = get_owned_family(request, family_id)
    cash_types = (
        TransactionType.BUY,
        TransactionType.SELL,
        TransactionType.TRANSFER_IN,
        TransactionType.TRANSFER_OUT,
        TransactionType.DIVIDEND,
    )
    return list(
        Transaction.objects.filter(
            investor__family=family,
            investor__owned_by=request.auth,
            cost_basis_complete=True,
            transaction_type__in=[kind.value for kind in cash_types],
        )
        .values("date", "transaction_type")
        .annotate(
            count=Count("id"),
            cash=Sum(
                Coalesce("amount", F("units") * F("nav_or_price"), output_field=DecimalField())
            ),
        )
        .order_by("date", "transaction_type")
        .values("date", "transaction_type", "count", amount=F("cash"))
    )


@router.get("/{family_id}/value-series", response=ValueSeriesOut)
def family_value_series_endpoint(
    request,
    family_id: int,
    from_: date | None = Query(None, alias="from"),
    to: date | None = None,
    granularity: Literal["daily", "weekly", "monthly"] = "monthly",
):
    """Family-wide net-worth-over-time, aggregated across the family's investors."""
    family = get_owned_family(request, family_id)
    end = to or date.today()
    start = from_ or default_series_start(end)
    points = family_value_series(family, from_=start, to=end, granularity=granularity)
    return {
        "family_id": family.id,
        "start": start,
        "end": end,
        "granularity": granularity,
        "points": points,
    }


@router.get("/{family_id}/valuation-status", response=ValuationStatusOut)
def family_valuation_status(request, family_id: int):
    """Combined readiness — ready only when every member's day-wise valuation is."""
    family = get_owned_family(request, family_id)
    return build_family_valuation_status(family)
