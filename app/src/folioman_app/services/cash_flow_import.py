"""Use import notes without disclosing transaction narrations."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from folioman_app.services.cash_flow_ai import (
    MAX_AI_ROWS,
    CashFlowAIError,
    nearby_salary_month,
    review_model,
    signals,
    suggest_categories,
)

_RULE = re.compile(
    r"^(?:transactions?\s+with\s+)?(.+?)\s*(?:\s+(?:is|are)\s+|=|->|:)\s*(.+)$",
    re.I,
)
_PAYROLL = re.compile(r"\b(?:salary|payroll|wages)\b", re.I)
_REIMBURSEMENT = re.compile(r"\breimburse\w*\b", re.I)
_NON_SALARY = {"refund", "reimbursement", "interest", "own_transfer", "redemption"}


def note_rules(notes: str) -> tuple[tuple[int, re.Pattern, str], ...]:
    rules = []
    for i, line in enumerate(notes.splitlines(), start=1):
        match = _RULE.match(line.strip())
        if match:
            phrase, purpose = match.groups()
            phrase = " ".join(phrase.strip(" \"'.…").casefold().split())
            if len(phrase) >= 2:
                rules.append((i, re.compile(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"), purpose))
    return tuple(rules)


def notes_matching(description: str, rules) -> dict[int, str]:
    text = " ".join(description.casefold().split())
    return {i: purpose for i, pattern, purpose in rules if pattern.search(text)}


def salary_assignments(entries, covered_months) -> dict[int, date]:
    """Apply explicit months, then the first-of-month window, then infer clear gaps."""
    by_month = defaultdict(list)
    occupied = set()
    assigned = {}
    for index, entry in enumerate(entries):
        posted = entry.date.replace(day=1)
        nearby = nearby_salary_month(entry.date)
        earned = entry.salary_month or (nearby if nearby != posted else None)
        if earned:
            occupied.add(earned)
            assigned[index] = earned
        else:
            occupied.add(posted)
            by_month[posted].append((index, entry))
    candidates = defaultdict(list)
    for month, deposits in by_month.items():
        if len(deposits) != 2:
            continue
        previous = date(month.year - (month.month == 1), (month.month - 2) % 12 + 1, 1)
        following = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
        gaps = [m for m in (previous, following) if m in covered_months and m not in occupied]
        if len(gaps) == 1:
            gap = gaps[0]
            index, deposit = deposits[0] if gap == previous else deposits[-1]
            if nearby_salary_month(deposit.date) is None:
                candidates[gap].append(index)
    for gap, options in candidates.items():
        if len(options) == 1:
            assigned[options[0]] = gap
    return assigned


def salary_adjustments(entries, covered_months) -> dict[date, Decimal]:
    entries = list(entries)
    changes = defaultdict(Decimal)
    for index, earned in salary_assignments(entries, covered_months).items():
        entry = entries[index]
        changes[entry.date.replace(day=1)] -= entry.amount
        changes[earned] += entry.amount
    return dict(changes)


def review_import(
    entries, notes: str, gemini_model: str | None = None
) -> tuple[dict[int, bool], set[int], str]:
    if not notes:
        return {}, set(), ""
    overrides = {}
    salaries = set()
    credits = []
    amount_aliases = {}
    groups = defaultdict(list)
    rules = note_rules(notes)
    for ref, entry in enumerate(entries):
        matches = notes_matching(entry.description, rules)
        facts = signals(entry.description, entry.amount, entry.date)
        if entry.amount > 0:
            payroll_matches = {i: p for i, p in matches.items() if _PAYROLL.search(p)}
            if not payroll_matches or _NON_SALARY.intersection(facts["signals"]):
                continue
            if not any(_REIMBURSEMENT.search(p) for p in matches.values()):
                salaries.add(ref)
            nearby = nearby_salary_month(entry.date)
            alias_key = (tuple(payroll_matches), entry.amount)
            credits.append(
                (
                    ref,
                    {
                        **facts,
                        "matched_note_lines": tuple(matches),
                        "nearby_salary_month": nearby.strftime("%Y-%m") if nearby else None,
                        "amount_alias": amount_aliases.setdefault(
                            alias_key, len(amount_aliases) + 1
                        ),
                    },
                )
            )
            continue
        # Use unambiguous matching notes even when no AI endpoint is available.
        for purpose in matches.values():
            if re.search(r"\b(?:spending|expenses?|not (?:an? )?investment)\b", purpose, re.I):
                overrides[ref] = False
            elif re.search(r"\b(?:investments?|mutual funds?|SIP)\b", purpose, re.I):
                overrides[ref] = True
        if matches or "investment" in facts["signals"]:
            groups[(tuple(matches), tuple(facts["signals"]), facts["amount_band"])].append(ref)

    if not credits and not groups:
        return overrides, salaries, ""
    if not review_model(gemini_model)[2]:
        return overrides, salaries, "AI unavailable. Used matching notes and default rules."

    review_rows = [([ref], facts) for ref, facts in credits]
    review_rows.extend(
        (
            refs,
            {
                "direction": "debit",
                "signals": sig,
                "amount_band": band,
                "matched_note_lines": lines,
            },
        )
        for (lines, sig, band), refs in groups.items()
    )
    batch = review_rows[:MAX_AI_ROWS]
    targets = [{"ref": i, **facts} for i, (_, facts) in enumerate(batch, 1)]
    # Keep explicit matches in the context even when the local rule has taken precedence.
    try:
        labels = suggest_categories(targets, [], import_notes=notes, gemini_model=gemini_model)
    except CashFlowAIError as exc:
        return overrides, salaries, f"{exc} Used matching notes and default rules."
    for label in labels:
        if label.confidence != "high" or not 1 <= label.ref <= len(batch):
            continue
        refs, facts = batch[label.ref - 1]
        if label.category == "salary" and facts["direction"] == "credit":
            salaries.update(refs)
        if label.category == "investment" and facts["direction"] == "debit":
            for ref in refs:
                overrides.setdefault(ref, True)
    warning = (
        "Some transactions used default rules instead of AI."
        if len(review_rows) > len(batch)
        else ""
    )
    return overrides, salaries, warning
