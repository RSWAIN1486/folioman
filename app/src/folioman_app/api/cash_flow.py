from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from pydantic import Field

from folioman_app.api.auth import get_owned_investor
from folioman_app.models import BankAccount, BankTransaction
from folioman_app.security.keys import get_fernet
from folioman_app.services.cash_flow import (
    INCOME,
    SPENDING,
    Category,
    category_matches_direction,
    classify,
    entry_fingerprint,
    fingerprint,
    reconciles,
)

router = Router(tags=["cash-flow"])


class BankEntryIn(Schema):
    date: date
    amount: Decimal = Field(max_digits=16, decimal_places=2)
    balance: Decimal = Field(max_digits=16, decimal_places=2)
    description: str = Field(max_length=1000)


class BankImportIn(Schema):
    investor_id: int
    account_number: str = Field(pattern=r"^[0-9]{12}$")
    entries: list[BankEntryIn] = Field(min_length=1, max_length=3000)


class BankImportOut(Schema):
    account_id: int
    imported: int
    skipped: int


class BankAccountOut(Schema):
    id: int
    investor_id: int
    investor_name: str
    last_four: str

    @staticmethod
    def resolve_investor_name(account):
        return account.investor.name


class BankEntryOut(Schema):
    id: int
    date: date
    amount: Decimal
    category: Category
    description: str


class MonthlyCashFlow(Schema):
    month: date | None
    months: list[date]
    income: Decimal
    spending: Decimal
    invested: Decimal
    cash_change: Decimal
    uncategorized_count: int
    uncategorized_in: Decimal
    uncategorized_out: Decimal
    spending_by_category: dict[str, Decimal]
    entries: list[BankEntryOut]


class BankCategoryIn(Schema):
    category: Category


def _accounts(request):
    return BankAccount.objects.filter(investor__owned_by=request.auth)


@router.get("/accounts", response=list[BankAccountOut])
def list_bank_accounts(request):
    return list(_accounts(request).select_related("investor").order_by("investor__name", "id"))


@router.post("/import", response=BankImportOut)
def import_statement(request, payload: BankImportIn):
    investor = get_owned_investor(request, payload.investor_id)
    if any(entry.amount == 0 for entry in payload.entries) or not reconciles(payload.entries):
        raise HttpError(422, "The rows do not reconcile in statement order. Nothing was imported.")

    keys = [entry_fingerprint(entry) for entry in payload.entries]
    if len(set(keys)) != len(keys):
        raise HttpError(422, "The statement contains indistinguishable rows. Nothing was imported.")

    account_key = fingerprint("account", str(request.auth.pk), payload.account_number)
    encrypt = get_fernet().encrypt
    with transaction.atomic():
        # Serialize imports for the same login, including when the account is new.
        type(request.auth).objects.select_for_update().get(pk=request.auth.pk)
        if _accounts(request).filter(fingerprint=account_key).exclude(investor=investor).exists():
            raise HttpError(409, "This bank account is already linked to another investor.")
        account, _ = BankAccount.objects.get_or_create(
            investor=investor,
            fingerprint=account_key,
            defaults={"last_four": payload.account_number[-4:]},
        )
        existing = set(
            account.entries.filter(fingerprint__in=keys).values_list("fingerprint", flat=True)
        )
        new_entries = [
            BankTransaction(
                account=account,
                date=entry.date,
                amount=entry.amount,
                balance=entry.balance,
                description_encrypted=encrypt(
                    entry.description.replace(payload.account_number, "[account]").encode()
                ),
                category=classify(entry.description, entry.amount),
                fingerprint=key,
            )
            for entry, key in zip(payload.entries, keys, strict=True)
            if key not in existing
        ]
        BankTransaction.objects.bulk_create(new_entries, batch_size=300)
    return {"account_id": account.pk, "imported": len(new_entries), "skipped": len(existing)}


@router.get("/accounts/{account_id}/monthly", response=MonthlyCashFlow)
def monthly_cash_flow(request, account_id: int, month: date | None = None):
    account = get_object_or_404(_accounts(request), pk=account_id)
    months = list(
        account.entries.annotate(month=TruncMonth("date"))
        .order_by("-month")
        .values_list("month", flat=True)
        .distinct()
    )
    month = month.replace(day=1) if month else (months[0] if months else None)
    entries = (
        list(
            account.entries.filter(date__year=month.year, date__month=month.month).order_by(
                "-date", "-id"
            )
        )
        if month
        else []
    )
    totals: dict[str, Decimal] = defaultdict(Decimal)
    uncategorized_in = uncategorized_out = Decimal(0)
    uncategorized_count = 0
    decrypt = get_fernet().decrypt
    rows = []
    for entry in entries:
        totals[entry.category] += entry.amount
        if entry.category == "uncategorized":
            uncategorized_count += 1
            if entry.amount > 0:
                uncategorized_in += entry.amount
            else:
                uncategorized_out -= entry.amount
        rows.append(
            {
                "id": entry.pk,
                "date": entry.date,
                "amount": entry.amount,
                "category": entry.category,
                "description": decrypt(bytes(entry.description_encrypted)).decode(),
            }
        )
    spending_by_category = {key: -value for key, value in totals.items() if key in SPENDING}
    return {
        "month": month,
        "months": months,
        "income": sum((totals[key] for key in INCOME), Decimal(0)),
        "spending": sum(spending_by_category.values(), Decimal(0)),
        "invested": -totals["investment"],
        "cash_change": sum(totals.values(), Decimal(0)),
        "uncategorized_count": uncategorized_count,
        "uncategorized_in": uncategorized_in,
        "uncategorized_out": uncategorized_out,
        "spending_by_category": spending_by_category,
        "entries": rows,
    }


@router.patch("/entries/{entry_id}", response={204: None})
def update_category(request, entry_id: int, payload: BankCategoryIn):
    entry = get_object_or_404(
        BankTransaction, pk=entry_id, account__investor__owned_by=request.auth
    )
    if not category_matches_direction(payload.category, entry.amount):
        raise HttpError(422, "That category does not match the direction of the transaction.")
    entry.category = payload.category
    entry.save(update_fields=["category", "updated_at"])
    return Status(204, None)
