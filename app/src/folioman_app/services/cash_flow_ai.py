"""External models suggest labels; raw bank data stays inside Folioman."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import get_args

import httpx
from pydantic import BaseModel, Field, ValidationError

from folioman_app._env import env
from folioman_app.security.keys import get_fernet
from folioman_app.services.cash_flow import Category

DEFAULT_MODEL = "~z-ai/glm-latest:free"
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
GEMINI_MODELS = {
    DEFAULT_GEMINI_MODEL: "Gemini 4 Hydrogen",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
}
MAX_AI_ROWS = 100

# Only these fixed strings can leave the description field. Names, transfer
# references, arbitrary text and user-entered keywords are never sent.
SIGNALS = {
    "payroll": r"\b(?:SALARY|PAYROLL|WAGES|ARREARS)\b",
    "reimbursement": r"\bREIMB(?:URSE(?:D|MENT[S]?)?)?\b",
    "investment": (
        r"\b(?:MUTUAL(?:\s*FUNDS?)?|SIP|ZERODHA|GROWW|NIPPON|CAMS|KFINTECH|"
        r"MF\s*CENTRAL|BSE\s*STAR)\b"
    ),
    "redemption": r"\b(?:REDEMPTION|REDEEM)\b",
    "card_payment": r"\b(?:CRED(?:\s+CLUB)?|CREDIT\s+CARD\s+(?:PAYMENT|BILL)|BILLDESK\s+CC)\b",
    "rent": r"\bRENT\b",
    "groceries": r"\b(?:BLINKIT|INSTAMART|BIGBASKET|ZEPTO|DMART)\b",
    "dining": r"\b(?:SWIGGY|ZOMATO|RESTAURANT|CAFE)\b",
    "utilities": r"\b(?:ELECTRICITY|BROADBAND|AIRTEL|WATER\s+BILL|GAS\s+BILL)\b",
    "transport": r"\b(?:UBER|OLA|RAPIDO|IRCTC|FASTAG|METRO)\b",
    "shopping": r"\b(?:AMAZON|FLIPKART|MYNTRA|AJIO)\b",
    "health": r"\b(?:PHARMACY|APOLLO\s+PHARMACY|HOSPITAL|CLINIC)\b",
    "entertainment": r"\b(?:NETFLIX|SPOTIFY|BOOKMYSHOW)\b",
    "refund": r"\b(?:REFUND|REVERSAL)\b",
    "interest": r"\b(?:INTEREST\s+PAID|INT[ .-]PD|SAVINGS\s+INTEREST)\b",
    "own_transfer": r"\b(?:SELF\s+TRANSFER|OWN\s+ACCOUNT\s+TRANSFER)\b",
    "bank_fee": r"\b(?:BANK\s+CHARGES|ANNUAL\s+CARD\s+FEE|SMS\s+CHARGES)\b",
    "cash_withdrawal": r"\b(?:ATM|NFS)\b.*\b(?:WDL|WITHDRAWAL|CASH)\b",
    "upi": r"^UPI\b",
    "bank_transfer": r"\b(?:NEFT|IMPS|RTGS)\b",
    "mandate": r"\b(?:NACH|ACH|ECS|AUTOPAY)\b",
}
_SIGNALS = {name: re.compile(pattern, re.I) for name, pattern in SIGNALS.items()}
_MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_PAYROLL_MONTH = re.compile(
    r"\b(JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|"
    r"JUL(?:Y)?|AUG(?:UST)?|SEP(?:TEMBER)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)"
    r"[ /-]+(20\d{2}|\d{2})\b",
    re.I,
)


class Rule(BaseModel):
    keyword: str = Field(min_length=2, max_length=80)
    category: Category


class ModelSuggestion(BaseModel):
    ref: int
    category: Category
    confidence: str
    salary_month: str | None = None


class ModelResult(BaseModel):
    suggestions: list[ModelSuggestion] = Field(max_length=MAX_AI_ROWS)


class CashFlowAIError(Exception):
    pass


def ai_config() -> tuple[str, str]:
    return (
        env.str("OPENROUTER_API_KEY", "").strip(),
        env.str("FOLIOMAN_CASH_FLOW_AI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
    )


def gemini_config() -> tuple[str, str]:
    return (
        env.str("GEMINI_API_KEY", "").strip(),
        env.str("FOLIOMAN_CASH_FLOW_GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
        or DEFAULT_GEMINI_MODEL,
    )


def review_provider() -> str:
    configured = env.str("FOLIOMAN_CASH_FLOW_AI_PROVIDER", "").strip().lower()
    return configured or ("gemini" if gemini_config()[0] else "openrouter")


def review_model(gemini_model: str | None = None) -> tuple[str, str, bool]:
    provider = review_provider()
    if provider not in {"gemini", "openrouter"}:
        return provider, "", False
    key, model = gemini_config() if provider == "gemini" else ai_config()
    return provider, (gemini_model or model) if provider == "gemini" else model, bool(key)


def read_rules(account) -> list[dict]:
    if not account.category_rules_encrypted:
        return []
    return json.loads(get_fernet().decrypt(bytes(account.category_rules_encrypted)))


def nearby_salary_month(posted: date) -> date | None:
    """Return the first of the month within three calendar days of posting."""
    if posted.day <= 4:
        return posted.replace(day=1)
    following = (posted.replace(day=28) + timedelta(days=4)).replace(day=1)
    return following if (following - posted).days <= 3 else None


def valid_salary_month(month: date, posted: date) -> bool:
    gap = (posted.year - month.year) * 12 + posted.month - month.month
    return month.day == 1 and (0 <= gap <= 12 or month == nearby_salary_month(posted))


def payer_key(description: str) -> str | None:
    match = re.match(r"^(?:NEFT|RTGS|IMPS)-[^-]+-([^-]+)-", description, re.I)
    return " ".join(match[1].casefold().split()) if match else None


def signals(description: str, amount: Decimal, posted: date) -> dict:
    evidence = [name for name, pattern in _SIGNALS.items() if pattern.search(description)]
    size = abs(amount)
    result = {
        "direction": "credit" if amount > 0 else "debit",
        "posted_month": posted.strftime("%Y-%m"),
        "month_part": "early" if posted.day <= 7 else "late" if posted.day >= 24 else "mid",
        "amount_band": (
            "under_500"
            if size < 500
            else "500_to_5000"
            if size < 5000
            else "5000_to_25000"
            if size < 25000
            else "25000_to_100000"
            if size < 100000
            else "over_100000"
        ),
        "signals": evidence,
    }
    if amount > 0 and "payroll" in evidence:
        matches = list(_PAYROLL_MONTH.finditer(description))
        if len(matches) == 1:
            name, year = matches[0].groups()
            year_number = int(year) + (2000 if len(year) == 2 else 0)
            month = date(year_number, _MONTHS.index(name[:3].upper()) + 1, 1)
            if valid_salary_month(month, posted):
                result["explicit_salary_month"] = month.strftime("%Y-%m")
    return result


_INSTRUCTIONS = """Categorize imported Indian bank transactions for household bookkeeping.
Input contains only approved labels and approximate bands, not real transaction text.
Return JSON in this shape, with no other text:
{"suggestions":[{"ref":1,"category":"salary","confidence":"high","salary_month":null}]}
Return only high-confidence categories for target refs. Omit ambiguous rows.
Do not infer purpose from UPI, transfer rail, amount, or a recurring counterparty alone.
Separate salary/interest from refunds, investment proceeds and own transfers. A mandate
alone is not evidence of an investment. Rent is housing; card settlements and cash withdrawals
are not household spending. The 'card_payment' hint on a debit is strong evidence, not a purchase.
If both grocery and dining signals appear, prefer groceries.
For salary, use YYYY-MM for the earned month only when explicitly stated or strongly supported
by nearby payroll context for the same payer. Multiple deposits in one bank month can cover
different earned months. Never assume the earned month equals the deposit month or invent
a split across months. Leave salary_month null when uncertain.
Allowed categories: """ + ", ".join(get_args(Category))


_GEMINI_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ref": {"type": "integer"},
                    "category": {"type": "string", "enum": list(get_args(Category))},
                    "confidence": {"type": "string", "enum": ["high"]},
                    "salary_month": {"type": ["string", "null"]},
                },
                "required": ["ref", "category", "confidence", "salary_month"],
            },
        },
    },
    "required": ["suggestions"],
}


def suggest_with_gemini(
    targets: list[dict],
    payroll_context: list[dict],
    *,
    import_notes: str = "",
    gemini_model: str | None = None,
) -> list[ModelSuggestion]:
    key, model = gemini_config()
    model = gemini_model or model
    if not key:
        raise CashFlowAIError("Set GEMINI_API_KEY on your Folioman server to use Gemini.")
    if not re.fullmatch(r"gemini-[a-zA-Z0-9.-]+", model):
        raise CashFlowAIError("Use a valid Gemini model ID in FOLIOMAN_CASH_FLOW_GEMINI_MODEL.")
    try:
        response = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key},
            json={
                "systemInstruction": {"parts": [{"text": _INSTRUCTIONS}]},
                "contents": [
                    {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "targets": targets,
                                        "nearby_payroll": payroll_context,
                                        **_import_context(import_notes),
                                    }
                                )
                            }
                        ]
                    }
                ],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": _GEMINI_SCHEMA,
                    "thinkingConfig": {
                        "thinkingLevel": "HIGH" if model == DEFAULT_GEMINI_MODEL else "LOW"
                    },
                    "maxOutputTokens": 16384 if model == DEFAULT_GEMINI_MODEL else 5000,
                },
            },
            timeout=httpx.Timeout(75, connect=8),
        )
        if response.status_code == 429:
            raise CashFlowAIError(
                "Gemini quota or rate limit reached. Check AI Studio billing or retry later."
            )
        if response.status_code in {401, 403}:
            raise CashFlowAIError("Gemini rejected the API key or project access.")
        if response.status_code == 404:
            raise CashFlowAIError("This Gemini model is not available to your project.")
        response.raise_for_status()
        candidate = response.json()["candidates"][0]
        if candidate.get("finishReason") != "STOP":
            raise CashFlowAIError("Gemini did not finish the review. No AI labels were returned.")
        content = "".join(
            part.get("text", "")
            for part in candidate["content"]["parts"]
            if not part.get("thought")
        )
        return ModelResult.model_validate_json(content).suggestions
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise CashFlowAIError("Gemini did not return usable suggestions. Try again later.") from exc


def _import_context(notes: str) -> dict:
    if not notes:
        return {}
    return {
        "import_notes": notes,
        "task": (
            "Identify investment debits and salary credits only. "
            "matched_note_lines lists note lines whose transaction phrase matched locally. "
            "Use matched notes and signals together. If a payer also sends reimbursements, "
            "look for payroll evidence or a consistent recurring amount near the first of "
            "different months; timing or a payer match alone is insufficient. "
            "Exclude reimbursements and refunds. The app assigns the earned month locally."
        ),
    }


def suggest_categories(
    targets: list[dict],
    payroll_context: list[dict],
    *,
    import_notes: str = "",
    gemini_model: str | None = None,
) -> list[ModelSuggestion]:
    provider = review_provider()
    if provider == "gemini":
        return suggest_with_gemini(
            targets, payroll_context, import_notes=import_notes, gemini_model=gemini_model
        )
    if provider == "openrouter":
        return suggest_with_openrouter(targets, payroll_context, import_notes=import_notes)
    raise CashFlowAIError("Set FOLIOMAN_CASH_FLOW_AI_PROVIDER to gemini or openrouter.")


def suggest_with_openrouter(
    targets: list[dict], payroll_context: list[dict], *, import_notes: str = ""
) -> list[ModelSuggestion]:
    key, model = ai_config()
    if not key:
        raise CashFlowAIError("Set OPENROUTER_API_KEY on your Folioman server to use AI.")
    try:
        response = httpx.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "X-Title": "Folioman Cash Flow"},
            json={
                "model": model,
                "provider": {"zdr": True, "data_collection": "deny"},
                "messages": [
                    {"role": "system", "content": _INSTRUCTIONS},
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "targets": targets,
                                "nearby_payroll": payroll_context,
                                **_import_context(import_notes),
                            }
                        ),
                    },
                ],
                "response_format": {"type": "json_object"},
                "reasoning": {"enabled": False},
                "max_tokens": 5000,
            },
            timeout=httpx.Timeout(75, connect=8),
        )
        if response.status_code == 429:
            raise CashFlowAIError("OpenRouter is rate-limiting this model. Try again later.")
        if response.status_code == 404:
            raise CashFlowAIError(
                "No eligible OpenRouter endpoint is available with privacy routing."
            )
        if response.status_code in {401, 403}:
            raise CashFlowAIError("OpenRouter rejected the API key or model access.")
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return ModelResult.model_validate_json(content).suggestions
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, ValidationError) as exc:
        raise CashFlowAIError(
            "OpenRouter did not return usable suggestions. Try again later."
        ) from exc
