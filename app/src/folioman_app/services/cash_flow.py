"""Deterministic categorization and statement reconciliation for the cash ledger."""

import hashlib
import hmac
import json
import re
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from folioman_app.security.keys import get_key_bytes

Category = Literal[
    "uncategorized",
    "salary",
    "other_income",
    "investment",
    "investment_proceeds",
    "transfer",
    "card_payment",
    "cash_withdrawal",
    "refund",
    "groceries",
    "dining",
    "housing",
    "utilities",
    "transport",
    "shopping",
    "health",
    "entertainment",
    "bank_fees",
    "other_expense",
]
INCOME = frozenset({"salary", "other_income"})
SPENDING = frozenset(
    {
        "groceries",
        "dining",
        "housing",
        "utilities",
        "transport",
        "shopping",
        "health",
        "entertainment",
        "bank_fees",
        "other_expense",
    }
)


def classify(description: str, amount: Decimal) -> Category:
    text = description.upper()
    if amount > 0:
        if re.search(r"\bREIMB(?:URSE(?:D|MENT[S]?)?)?\b", text):
            return "other_income"
        if re.search(r"\b(?:SALARY|PAYROLL|WAGES)\b", text):
            return "salary"
        if re.search(r"\b(?:INTEREST PAID|INT[ .-]PD|SAVINGS INTEREST)\b", text):
            return "other_income"
        if re.search(r"\b(?:REFUND|REVERSAL)\b", text):
            return "refund"
        if re.search(r"\b(?:MUTUAL FUND|MF REDEMPTION|MF REDEEM)\b", text):
            return "investment_proceeds"
    else:
        if re.search(r"\b(?:MUTUAL\s+FUN(?:DS?)?|SIP INSTALLMENT)\b", text):
            return "investment"
        if re.search(r"\b(?:CREDIT CARD PAYMENT|CREDIT CARD BILL|CC BILL PAYMENT)\b", text):
            return "card_payment"
        if re.search(r"\b(?:ATM|NFS)\b", text) and re.search(r"\b(?:WDL|WITHDRAWAL|CASH)\b", text):
            return "cash_withdrawal"
        if re.search(r"\b(?:BANK CHARGES|ANNUAL CARD FEE|SMS CHARGES)\b", text):
            return "bank_fees"
        if re.search(r"\b(?:SWIGGY|ZOMATO)\b", text) and "INSTAMART" not in text:
            return "dining"
        if re.search(r"\b(?:BIGBASKET|BLINKIT|INSTAMART|ZEPTO)\b", text):
            return "groceries"
    if re.search(r"\b(?:SELF TRANSFER|OWN ACCOUNT TRANSFER)\b", text):
        return "transfer"
    return "uncategorized"


def category_matches_direction(category: Category, amount: Decimal) -> bool:
    if category in INCOME or category in {"refund", "investment_proceeds"}:
        return amount > 0
    if category in SPENDING or category in {"investment", "card_payment", "cash_withdrawal"}:
        return amount < 0
    return True


def fingerprint(scope: str, *parts: str) -> str:
    payload = json.dumps(["cash-flow", scope, *parts], separators=(",", ":")).encode()
    return hmac.new(get_key_bytes(), payload, hashlib.sha256).hexdigest()


def entry_fingerprint(entry) -> str:
    return fingerprint(
        "entry",
        entry.date.isoformat(),
        format(entry.amount, ".2f"),
        format(entry.balance, ".2f"),
        " ".join(entry.description.casefold().split()),
    )


def reconciles(entries) -> bool:
    return all(
        previous.date <= current.date and previous.balance + current.amount == current.balance
        for previous, current in pairwise(entries)
    )
