from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from django.db import transaction
from django.db.models import Q, Sum
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from pydantic import Field

from folioman_app.api.auth import get_owned_investor
from folioman_app.models import BankAccount, BankTransaction, CashFlowPreference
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
from folioman_app.services.cash_flow_ai import (
    GEMINI_MODELS,
    MAX_AI_ROWS,
    CashFlowAIError,
    Rule,
    gemini_config,
    payer_key,
    read_rules,
    review_model,
    signals,
    valid_salary_month,
)
from folioman_app.services.cash_flow_ai import (
    suggest_categories as suggest_with_ai,
)
from folioman_app.services.cash_flow_import import (
    review_import,
    salary_assignments,
)

router = Router(tags=["cash-flow"])


class BankEntryIn(Schema):
    date: date
    amount: Decimal = Field(max_digits=16, decimal_places=2)
    balance: Decimal = Field(max_digits=16, decimal_places=2)
    description: str = Field(max_length=1000)


class BankImportAccount(Schema):
    investor_id: int
    account_number: str = Field(pattern=r"^[0-9]{12}$")


class BankImportIn(BankImportAccount):
    entries: list[BankEntryIn] = Field(min_length=1, max_length=3000)
    notes: str | None = Field(default=None, max_length=2000)


class BankImportOut(Schema):
    account_id: int
    imported: int
    skipped: int
    removed: int
    warning: str = ""


class BankImportNotes(Schema):
    notes: str


class ClearCashFlowMonthsIn(Schema):
    months: list[date] = Field(min_length=1, max_length=120)


class ClearCashFlowMonthsOut(Schema):
    removed: int


class CashFlowModelIn(Schema):
    model: str | None = Field(default=None, max_length=64)


class CashFlowModelOut(CashFlowModelIn):
    server_model: str
    provider: str
    enabled: bool
    options: dict[str, str]


def _selected_gemini_model(request) -> str | None:
    return (
        CashFlowPreference.objects.filter(user=request.auth)
        .values_list("gemini_model", flat=True)
        .first()
    ) or None


def _model_settings(model):
    provider, _, enabled = review_model(model)
    return {
        "model": model,
        "server_model": gemini_config()[1],
        "provider": provider,
        "enabled": enabled,
        "options": GEMINI_MODELS,
    }


@router.get("/model-settings", response=CashFlowModelOut)
def cash_flow_model_settings(request):
    return _model_settings(_selected_gemini_model(request))


@router.put("/model-settings", response=CashFlowModelOut)
def save_cash_flow_model_settings(request, payload: CashFlowModelIn):
    if payload.model is not None and payload.model not in GEMINI_MODELS:
        raise HttpError(422, "Choose a supported Cash Flow Gemini model.")
    CashFlowPreference.objects.update_or_create(
        user=request.auth, defaults={"gemini_model": payload.model or ""}
    )
    return _model_settings(payload.model)


class CashFlowHighlightSettings(Schema):
    threshold: int = Field(ge=0, le=100_000_000)


def _highlight_threshold(request) -> int:
    threshold = (
        CashFlowPreference.objects.filter(user=request.auth)
        .values_list("highlight_threshold", flat=True)
        .first()
    )
    return threshold if threshold is not None else 10_000


@router.get("/highlight-settings", response=CashFlowHighlightSettings)
def cash_flow_highlight_settings(request):
    return {"threshold": _highlight_threshold(request)}


@router.put("/highlight-settings", response=CashFlowHighlightSettings)
def save_cash_flow_highlight_settings(request, payload: CashFlowHighlightSettings):
    CashFlowPreference.objects.update_or_create(
        user=request.auth, defaults={"highlight_threshold": payload.threshold}
    )
    return payload


CashFlowBucket = Literal["income", "spending", "invested"]
CashFlowBar = Literal["income", "spending", "invested", "left", "excluded"]


class CashFlowTagRule(Schema):
    bucket: CashFlowBucket
    keyword: str = Field(min_length=1, max_length=80)
    tag: str = Field(min_length=1, max_length=60)


class CashFlowTagRules(Schema):
    rules: list[CashFlowTagRule] = Field(max_length=100)


def _tag_rules(request):
    data = (
        CashFlowPreference.objects.filter(user=request.auth)
        .values_list("tag_rules_encrypted", flat=True)
        .first()
    )
    return json.loads(get_fernet().decrypt(bytes(data))) if data else []


@router.get("/tag-rules", response=CashFlowTagRules)
def get_cash_flow_tag_rules(request):
    return {"rules": _tag_rules(request)}


@router.put("/tag-rules", response=CashFlowTagRules)
def save_cash_flow_tag_rules(request, payload: CashFlowTagRules):
    rules = []
    seen = set()
    for rule in payload.rules:
        keyword = " ".join(rule.keyword.split())
        tag = " ".join(rule.tag.split())
        words = tuple(_tag_words(keyword))
        key = (rule.bucket, words)
        if not words or not tag or key in seen:
            raise HttpError(422, "Give each rule a tag and a unique keyword within its category.")
        seen.add(key)
        rules.append({"bucket": rule.bucket, "keyword": keyword, "tag": tag})
    CashFlowPreference.objects.update_or_create(
        user=request.auth,
        defaults={"tag_rules_encrypted": get_fernet().encrypt(json.dumps(rules).encode())},
    )
    return {"rules": rules}


_GENERIC_TAG_WORDS = {
    "bank",
    "bill",
    "card",
    "credit",
    "debit",
    "deposit",
    "fund",
    "investment",
    "mutual",
    "payment",
    "refund",
    "reimbursement",
    "rent",
    "salary",
    "transfer",
}


def _tag_words(text):
    return re.findall(r"[^\W_]+", text.casefold())


def _match_tag(description, rules):
    words = _tag_words(description)
    text = " " + " ".join(words) + " "
    fallback = ""
    for keyword, tag in rules:
        if not keyword:
            continue
        if " " + " ".join(keyword) + " " in text:
            return tag
        first = keyword[0]
        if (
            not fallback
            and len(keyword) > 1
            and len(first) >= 4
            and first.isalpha()
            and first not in _GENERIC_TAG_WORDS
            and first in words
        ):
            fallback = tag
    return fallback


def _tag_matcher(request):
    rules = defaultdict(list)
    for rule in _tag_rules(request):
        rules[rule["bucket"]].append((_tag_words(rule["keyword"]), rule["tag"]))
    return rules


def _effective_tag(row, bucket, rules, decrypt, description=None):
    if row.cash_flow_tag_encrypted:
        return decrypt(bytes(row.cash_flow_tag_encrypted)).decode()
    if not rules.get(bucket):
        return ""
    if description is None:
        description = decrypt(bytes(row.description_encrypted)).decode()
    return _match_tag(description, rules[bucket])


class CashFlowHighlight(Schema):
    tag: str
    amount: Decimal


class MonthlyOverviewRow(Schema):
    month: date
    first_posted: date | None
    last_posted: date | None
    income: Decimal
    spending: Decimal
    invested: Decimal
    left_over: Decimal
    salary_adjusted: bool
    highlights: dict[CashFlowBucket, list[CashFlowHighlight]]
    excluded_highlights: dict[CashFlowBucket, list[CashFlowHighlight]]


class CashFlowContribution(Schema):
    id: int
    date: date
    amount: Decimal
    description: str
    bucket: CashFlowBucket
    tag: str
    manual_tag: bool


class CashFlowEdit(Schema):
    ids: list[int] = Field(min_length=1, max_length=3000)
    action: Literal["income", "spending", "invested", "exclude", "include", "reset", "tag"]
    tag: str | None = Field(default=None, max_length=60)
    tag_scope: Literal["selected", "all"] = "selected"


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
    salary_month: date | None


class MonthlyCashFlow(Schema):
    month: date | None
    months: list[date]
    income: Decimal
    salary_received: Decimal
    salary_earned: Decimal
    salary_unassigned: Decimal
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
    salary_month: date | None = None


class CashFlowRules(Schema):
    rules: list[Rule] = Field(default_factory=list, max_length=30)


class ReviewSettings(CashFlowRules):
    provider: str
    model: str
    ai_enabled: bool


class BankSuggestion(BankCategoryIn):
    id: int
    source: str


class SuggestedReview(Schema):
    suggestions: list[BankSuggestion]
    remaining: int
    examined: int
    next_after: int | None = None
    warning: str = ""


class ReviewIn(Schema):
    month: date
    after: int = Field(default=0, ge=0)


class BankCategoryUpdate(BankCategoryIn):
    id: int


class ApplyReviewIn(Schema):
    entries: list[BankCategoryUpdate] = Field(min_length=1, max_length=MAX_AI_ROWS)


def _accounts(request):
    return BankAccount.objects.filter(investor__owned_by=request.auth)


@router.get("/accounts", response=list[BankAccountOut])
def list_bank_accounts(request):
    return list(_accounts(request).select_related("investor").order_by("investor__name", "id"))


@router.post("/accounts/{account_id}/clear-months", response=ClearCashFlowMonthsOut)
def clear_cash_flow_months(request, account_id: int, payload: ClearCashFlowMonthsIn):
    if any(month.day != 1 for month in payload.months):
        raise HttpError(422, "Select calendar months to remove.")
    with transaction.atomic():
        # Use the same lock as statement imports.
        type(request.auth).objects.select_for_update().get(pk=request.auth.pk)
        account = get_object_or_404(_accounts(request), pk=account_id)
        dates = Q()
        for month in set(payload.months):
            dates |= Q(date__year=month.year, date__month=month.month)
        removed, _ = account.entries.filter(dates).delete()
    return {"removed": removed}


@router.post("/import-notes", response=BankImportNotes)
def import_notes(request, payload: BankImportAccount):
    investor = get_owned_investor(request, payload.investor_id)
    account = (
        _accounts(request)
        .filter(fingerprint=fingerprint("account", str(request.auth.pk), payload.account_number))
        .first()
    )
    if account and account.investor_id != investor.id:
        raise HttpError(409, "This bank account is already linked to another investor.")
    encrypted = account.import_notes_encrypted if account else None
    return {"notes": get_fernet().decrypt(bytes(encrypted)).decode() if encrypted else ""}


def _cash_flow_rows(account, *, include_tags=False, include_descriptions=False):
    fields = ["cash_flow_tag_encrypted"] if include_tags else []
    if include_descriptions:
        fields.append("description_encrypted")
    rows = list(
        account.entries.order_by("date", "id").only(
            "date",
            "amount",
            "category",
            "salary_month",
            "import_investment",
            "cash_flow_bucket",
            "cash_flow_excluded",
            *fields,
        )
    )
    posting_months = {row.date.replace(day=1) for row in rows}
    salaries = [
        row
        for row in rows
        if row.amount > 0
        and row.category == "salary"
        and not row.cash_flow_excluded
        and row.cash_flow_bucket in {"", "income"}
    ]
    earned_by_id = {
        salaries[index].id: earned
        for index, earned in salary_assignments(salaries, posting_months).items()
    }
    for row in rows:
        bucket = row.cash_flow_bucket
        if not bucket:
            if row.amount > 0:
                bucket = "income"
            elif row.import_investment is True or (
                row.import_investment is None and row.category == "investment"
            ):
                bucket = "invested"
            else:
                bucket = "spending"
        posted = row.date.replace(day=1)
        yield row, bucket, earned_by_id.get(row.id, posted), posted


@router.get("/accounts/{account_id}/transactions", response=list[CashFlowContribution])
def cash_flow_transactions(
    request, account_id: int, month: date, bar: CashFlowBar, end_month: date | None = None
):
    account = get_object_or_404(_accounts(request), pk=account_id)
    month = month.replace(day=1)
    end_month = end_month.replace(day=1) if end_month else month
    if end_month < month:
        raise HttpError(422, "The end month must not precede the start month.")
    matches = {}
    for row, bucket, earned, posted in _cash_flow_rows(account):
        if row.cash_flow_excluded:
            if bar == "excluded" and month <= posted <= end_month:
                matches[row.id] = bucket
        elif month <= earned <= end_month and bar in {bucket, "left"}:
            matches[row.id] = bucket
    decrypt = get_fernet().decrypt
    rules = _tag_matcher(request)
    contributions = []
    for row in account.entries.filter(id__in=matches).order_by("-date", "-id"):
        description = decrypt(bytes(row.description_encrypted)).decode()
        bucket = matches[row.id]
        contributions.append(
            {
                "id": row.id,
                "date": row.date,
                "amount": row.amount,
                "description": description,
                "bucket": bucket,
                "tag": _effective_tag(row, bucket, rules, decrypt, description),
                "manual_tag": bool(row.cash_flow_tag_encrypted),
            }
        )
    return contributions


@router.patch("/accounts/{account_id}/transactions", response={204: None})
def edit_cash_flow_transactions(request, account_id: int, payload: CashFlowEdit):
    ids = set(payload.ids)
    with transaction.atomic():
        type(request.auth).objects.select_for_update().get(pk=request.auth.pk)
        account = get_object_or_404(_accounts(request), pk=account_id)
        entries = account.entries.filter(id__in=ids)
        if entries.count() != len(ids):
            raise HttpError(404, "One or more transactions were not found in this account.")
        if payload.action == "tag":
            if payload.tag is None:
                raise HttpError(422, "Enter a tag, or send an empty tag to clear it.")
            label = " ".join(payload.tag.split())
            if label and payload.tag_scope == "all":
                # Tags are encrypted per row, so equality is checked after decryption.
                decrypt = get_fernet().decrypt
                previous_tags = {
                    decrypt(bytes(tag)).decode()
                    for tag in entries.exclude(cash_flow_tag_encrypted=None).values_list(
                        "cash_flow_tag_encrypted", flat=True
                    )
                } - {label}
                if previous_tags:
                    tagged = account.entries.exclude(cash_flow_tag_encrypted=None).exclude(
                        id__in=ids
                    )
                    ids.update(
                        entry_id
                        for entry_id, tag in tagged.values_list(
                            "id", "cash_flow_tag_encrypted"
                        ).iterator()
                        if decrypt(bytes(tag)).decode() in previous_tags
                    )
                    entries = account.entries.filter(id__in=ids)
            entries.update(
                cash_flow_tag_encrypted=get_fernet().encrypt(label.encode()) if label else None
            )
        elif payload.action in {"exclude", "include"}:
            entries.update(cash_flow_excluded=payload.action == "exclude")
        else:
            entries.update(
                cash_flow_bucket="" if payload.action == "reset" else payload.action,
                cash_flow_excluded=False,
            )
    return Status(204, None)


def _format_highlights(buckets):
    return {
        bucket: [
            {"tag": tag, "amount": amount}
            for tag, amount in sorted(tags.items(), key=lambda pair: (-pair[1], pair[0]))
        ]
        for bucket, tags in buckets.items()
    }


@router.get("/accounts/{account_id}/overview", response=list[MonthlyOverviewRow])
def account_overview(request, account_id: int):
    account = get_object_or_404(_accounts(request), pk=account_id)
    threshold = _highlight_threshold(request)
    decrypt = get_fernet().decrypt
    rules = _tag_matcher(request)
    by_month = defaultdict(
        lambda: dict(
            first_posted=None,
            last_posted=None,
            income=Decimal(0),
            spending=Decimal(0),
            invested=Decimal(0),
            salary_adjusted=False,
            highlights=defaultdict(lambda: defaultdict(Decimal)),
            excluded_highlights=defaultdict(lambda: defaultdict(Decimal)),
        )
    )
    for entry, bucket, earned, posted in _cash_flow_rows(
        account, include_tags=True, include_descriptions=bool(rules)
    ):
        source = by_month[posted]
        if source["first_posted"] is None:
            source["first_posted"] = entry.date
        source["last_posted"] = entry.date
        if entry.cash_flow_excluded:
            tag = _effective_tag(entry, bucket, rules, decrypt) or (
                "Excluded payment" if entry.amount < 0 else "Excluded credit"
            )
            source["excluded_highlights"][bucket][tag] += abs(entry.amount)
            continue
        target = by_month[earned]
        target[bucket] += abs(entry.amount)
        if abs(entry.amount) >= threshold:
            tag = _effective_tag(entry, bucket, rules, decrypt)
            if tag:
                target["highlights"][bucket][tag] += abs(entry.amount)
        if posted != earned:
            source["salary_adjusted"] = target["salary_adjusted"] = True
    return [
        {
            **row,
            "month": month,
            "left_over": row["income"] - row["spending"] - row["invested"],
            "highlights": _format_highlights(row["highlights"]),
            "excluded_highlights": _format_highlights(row["excluded_highlights"]),
        }
        for month, row in sorted(by_month.items(), reverse=True)
    ]


@router.get("/accounts/{account_id}/review-settings", response=ReviewSettings)
def review_settings(request, account_id: int):
    account = get_object_or_404(_accounts(request), pk=account_id)
    provider, model, enabled = review_model(_selected_gemini_model(request))
    return {
        "rules": read_rules(account),
        "provider": provider,
        "model": model,
        "ai_enabled": enabled,
    }


@router.put("/accounts/{account_id}/review-settings", response={204: None})
def save_review_settings(request, account_id: int, payload: CashFlowRules):
    account = get_object_or_404(_accounts(request), pk=account_id)
    rules = []
    for rule in payload.rules:
        keyword = " ".join(rule.keyword.split())
        if len(keyword) < 2 or rule.category == "uncategorized":
            raise HttpError(422, "Each rule needs a keyword and a category.")
        rules.append({"keyword": keyword, "category": rule.category})
    account.category_rules_encrypted = get_fernet().encrypt(json.dumps(rules).encode())
    account.save(update_fields=["category_rules_encrypted", "updated_at"])
    return Status(204, None)


@router.post("/accounts/{account_id}/suggest", response=SuggestedReview)
def suggest_categories(request, account_id: int, payload: ReviewIn):
    account = get_object_or_404(_accounts(request), pk=account_id)
    month = payload.month.replace(day=1)
    queryset = account.entries.filter(
        date__year=month.year,
        date__month=month.month,
        category_confirmed=False,
        pk__gt=payload.after,
    ).order_by("id")
    candidates = list(queryset[: MAX_AI_ROWS + 1])
    remaining = max(0, queryset.count() - MAX_AI_ROWS) if len(candidates) > MAX_AI_ROWS else 0
    candidates = candidates[:MAX_AI_ROWS]
    decrypt = get_fernet().decrypt
    rules = read_rules(account)
    suggestions = []
    targets = {}
    descriptions = {}
    payer_aliases = {}

    def feature(entry):
        description = decrypt(bytes(entry.description_encrypted)).decode()
        result = signals(description, entry.amount, entry.date)
        # Treat the source segment as an opaque, per-request alias, never as prompt text.
        if entry.amount > 0:
            payer = payer_key(description)
            if payer:
                result["payer"] = payer_aliases.setdefault(payer, len(payer_aliases) + 1)
        return description, result

    for ref, entry in enumerate(candidates, start=1):
        description, features = feature(entry)
        # Protect historical manual labels that differ from the original importer.
        if entry.category != classify(description, entry.amount):
            continue
        normalized = " ".join(description.casefold().split())
        match = next(
            (
                rule
                for rule in rules
                if rule["keyword"].casefold() in normalized
                and category_matches_direction(rule["category"], entry.amount)
            ),
            None,
        )
        if match:
            suggestions.append(
                {
                    "id": entry.pk,
                    "category": match["category"],
                    "source": "keyword",
                    "salary_month": _explicit_month(features)
                    if match["category"] == "salary"
                    else None,
                }
            )
        else:
            targets[ref] = entry
            descriptions[ref] = {"ref": ref, **features}

    warning = ""
    if targets:
        nearby = []
        credited = (
            account.entries.filter(
                date__range=(month - timedelta(days=92), month + timedelta(days=122)), amount__gt=0
            )
            .exclude(pk__in=[entry.pk for entry in candidates])
            .order_by("-date", "-id")[:200]
        )
        for entry in credited:
            _, item = feature(entry)
            if entry.category == "salary" or "payroll" in item["signals"]:
                item["known_salary"] = entry.category == "salary"
                if entry.salary_month:
                    item["recorded_salary_month"] = entry.salary_month.strftime("%Y-%m")
                nearby.append(item)
        try:
            model = _selected_gemini_model(request)
            kwargs = {"gemini_model": model} if model else {}
            model_suggestions = suggest_with_ai(list(descriptions.values()), nearby[:30], **kwargs)
        except CashFlowAIError as exc:
            warning = str(exc)
        else:
            seen = set()
            for proposed in model_suggestions:
                entry = targets.get(proposed.ref)
                if (
                    entry is None
                    or proposed.ref in seen
                    or proposed.category == "uncategorized"
                    or proposed.confidence != "high"
                    or not category_matches_direction(proposed.category, entry.amount)
                ):
                    continue
                seen.add(proposed.ref)
                earned = None
                if proposed.category == "salary":
                    earned = _explicit_month(descriptions[proposed.ref])
                    if not earned and proposed.salary_month:
                        try:
                            guess = date.fromisoformat(proposed.salary_month + "-01")
                        except ValueError:
                            pass
                        else:
                            if valid_salary_month(guess, entry.date):
                                earned = guess
                suggestions.append(
                    {
                        "id": entry.pk,
                        "category": proposed.category,
                        "salary_month": earned,
                        "source": "ai",
                    }
                )
    return {
        "suggestions": suggestions,
        "remaining": remaining,
        "examined": len(candidates),
        "next_after": candidates[-1].pk if remaining else None,
        "warning": warning,
    }


def _explicit_month(features):
    month = features.get("explicit_salary_month")
    return date.fromisoformat(month + "-01") if month else None


def _set_category(entry, change):
    if not category_matches_direction(change.category, entry.amount):
        raise HttpError(422, "That category does not match the direction of the transaction.")
    if change.salary_month and (
        change.category != "salary" or not valid_salary_month(change.salary_month, entry.date)
    ):
        raise HttpError(422, "Choose a salary month within the last year or three days early.")
    entry.category = change.category
    entry.salary_month = change.salary_month if change.category == "salary" else None
    entry.category_confirmed = True
    entry.save(update_fields=["category", "salary_month", "category_confirmed", "updated_at"])


@router.post("/accounts/{account_id}/apply-review", response={204: None})
def apply_review(request, account_id: int, payload: ApplyReviewIn):
    account = get_object_or_404(_accounts(request), pk=account_id)
    ids = {change.id for change in payload.entries}
    if len(ids) != len(payload.entries):
        raise HttpError(422, "A transaction is included more than once.")
    with transaction.atomic():
        rows = account.entries.select_for_update().filter(pk__in=ids).order_by("id").in_bulk()
        if rows.keys() != ids:
            raise HttpError(404, "A transaction could not be found in this account.")
        if any(entry.category_confirmed for entry in rows.values()):
            raise HttpError(
                409, "A transaction was already reviewed. Refresh and run the review again."
            )
        for change in payload.entries:
            _set_category(rows[change.id], change)
    return Status(204, None)


@router.post("/import", response=BankImportOut)
def import_statement(request, payload: BankImportIn):
    investor = get_owned_investor(request, payload.investor_id)
    if any(entry.amount == 0 for entry in payload.entries) or not reconciles(payload.entries):
        raise HttpError(422, "The rows do not reconcile in statement order. Nothing was imported.")

    keys = [entry_fingerprint(entry) for entry in payload.entries]
    if len(set(keys)) != len(keys):
        raise HttpError(422, "The statement contains indistinguishable rows. Nothing was imported.")

    account_key = fingerprint("account", str(request.auth.pk), payload.account_number)
    if _accounts(request).filter(fingerprint=account_key).exclude(investor=investor).exists():
        raise HttpError(409, "This bank account is already linked to another investor.")
    notes = payload.notes.strip() if payload.notes is not None else None
    saved = _accounts(request).filter(fingerprint=account_key).first()
    review_notes = notes
    if review_notes is None and saved and saved.import_notes_encrypted:
        review_notes = get_fernet().decrypt(bytes(saved.import_notes_encrypted)).decode()
    if review_notes and re.search(
        r"\d{8,}|[\w.+-]+@[\w.-]+|\b[A-Z]{5}\d{4}[A-Z]\b", review_notes, re.I
    ):
        raise HttpError(422, "Remove PANs, account numbers, UPI IDs and emails from import notes.")
    gemini_model = _selected_gemini_model(request)
    overrides, salaries, warning = review_import(payload.entries, review_notes or "", gemini_model)
    categories = [
        "salary" if i in salaries else classify(entry.description, entry.amount)
        for i, entry in enumerate(payload.entries)
    ]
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
        covered = account.entries.filter(
            date__range=(payload.entries[0].date, payload.entries[-1].date)
        )
        removed, _ = covered.exclude(fingerprint__in=keys).delete()
        existing = {row.fingerprint: row for row in covered}
        if notes is not None:
            account.import_notes_encrypted = encrypt(notes.encode()) if notes else None
            account.save(update_fields=["import_notes_encrypted", "updated_at"])
        updated = []
        for i, (entry, key) in enumerate(zip(payload.entries, keys, strict=True)):
            row = existing.get(key)
            if row is None:
                continue
            # If the AI was unavailable, retain a previous payroll classification.
            keep_salary = warning and row.category == "salary" and categories[i] != "salary"
            if not row.category_confirmed and not keep_salary:
                row.category = categories[i]
                row.salary_month = (
                    _explicit_month(signals(entry.description, entry.amount, entry.date))
                    if categories[i] == "salary"
                    else None
                )
            if entry.amount < 0 and (i in overrides or not warning):
                row.import_investment = overrides.get(i)
            updated.append(row)
        account.entries.bulk_update(
            updated, ["import_investment", "salary_month", "category"], batch_size=300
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
                category=categories[i],
                salary_month=(
                    _explicit_month(signals(entry.description, entry.amount, entry.date))
                    if categories[i] == "salary"
                    else None
                ),
                import_investment=overrides.get(i),
                fingerprint=key,
            )
            for i, (entry, key) in enumerate(zip(payload.entries, keys, strict=True))
            if key not in existing
        ]
        BankTransaction.objects.bulk_create(new_entries, batch_size=300)
    return {
        "account_id": account.pk,
        "imported": len(new_entries),
        "skipped": len(existing),
        "removed": removed,
        "warning": warning,
    }


@router.get("/accounts/{account_id}/monthly", response=MonthlyCashFlow)
def monthly_cash_flow(request, account_id: int, month: date | None = None):
    account = get_object_or_404(_accounts(request), pk=account_id)
    posted_months = list(
        account.entries.annotate(month=TruncMonth("date"))
        .order_by("-month")
        .values_list("month", flat=True)
        .distinct()
    )
    earned_months = (
        account.entries.exclude(salary_month=None).values_list("salary_month", flat=True).distinct()
    )
    months = sorted(set(posted_months).union(earned_months), reverse=True)
    month = month.replace(day=1) if month else (posted_months[0] if posted_months else None)
    entries = (
        list(
            account.entries.filter(
                Q(date__year=month.year, date__month=month.month) | Q(salary_month=month)
            ).order_by("-date", "-id")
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
        posted_here = entry.date.replace(day=1) == month
        if posted_here:
            totals[entry.category] += entry.amount
        if posted_here and entry.category == "uncategorized":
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
                "salary_month": entry.salary_month,
                "description": decrypt(bytes(entry.description_encrypted)).decode(),
            }
        )
    spending_by_category = {key: -value for key, value in totals.items() if key in SPENDING}
    return {
        "month": month,
        "months": months,
        "income": sum((totals[key] for key in INCOME), Decimal(0)),
        "salary_received": totals["salary"],
        "salary_earned": (
            account.entries.filter(category="salary", salary_month=month).aggregate(
                total=Sum("amount")
            )["total"]
            or Decimal(0)
        )
        if month
        else Decimal(0),
        "salary_unassigned": sum(
            (
                entry.amount
                for entry in entries
                if entry.category == "salary" and not entry.salary_month
            ),
            Decimal(0),
        ),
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
    with transaction.atomic():
        entry = get_object_or_404(
            BankTransaction.objects.select_for_update(),
            pk=entry_id,
            account__investor__owned_by=request.auth,
        )
        _set_category(entry, payload)
    return Status(204, None)
