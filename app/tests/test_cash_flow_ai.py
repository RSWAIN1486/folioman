import json
from datetime import date
from decimal import Decimal
from json import loads

import httpx
import pytest
from folioman_app.api import cash_flow as api
from folioman_app.models import BankTransaction
from folioman_app.services import cash_flow_ai
from folioman_app.services.cash_flow_ai import ModelSuggestion

ROOT = "/api/cash-flow"


@pytest.mark.django_db
def test_simple_overview_and_saved_notes(client, make_investor, monkeypatch):
    from folioman_app.services import cash_flow_import

    owner = make_investor()
    account = {"investor_id": owner.id, "account_number": "000000001234"}
    statement = {
        **account,
        "entries": [
            {"date": "2026-11-28", "amount": "-10", "balance": "90", "description": "ATM"},
            {"date": "2026-12-05", "amount": "100", "balance": "190", "description": "SALARY"},
            {
                "date": "2026-12-15",
                "amount": "-40",
                "balance": "150",
                "description": "UPI/FUND ALPHA/private@upi",
            },
            {"date": "2026-12-28", "amount": "110", "balance": "260", "description": "SALARY"},
            {"date": "2026-12-29", "amount": "5", "balance": "265", "description": "REFUND"},
            {"date": "2026-12-30", "amount": "-15", "balance": "250", "description": "CRED"},
        ],
    }
    no_ai = client.post(ROOT + "/import", statement, content_type="application/json").json()
    assert no_ai["imported"] == 6
    assert no_ai["warning"] == ""
    path = f"{ROOT}/accounts/{no_ai['account_id']}/overview"
    dec, nov = client.get(path).json()
    assert Decimal(nov["income"]) == 100
    assert Decimal(dec["income"]) == 115
    assert Decimal(dec["spending"]) == 55
    assert Decimal(dec["left_over"]) == 60
    assert nov["salary_adjusted"] and dec["salary_adjusted"]
    assert "entries" not in nov

    notes = "Transactions with FUND ALPHA are investments"
    monkeypatch.setattr(cash_flow_import, "review_model", lambda *_: ("gemini", "test", True))

    def fake(targets, context, *, import_notes, gemini_model):
        assert import_notes == notes
        assert len(targets) == 1
        assert targets[0]["matched_note_lines"] == (1,)
        assert "private@upi" not in str(targets)
        assert context == []
        return []

    monkeypatch.setattr(cash_flow_import, "suggest_categories", fake)
    response = client.post(
        ROOT + "/import", {**statement, "notes": notes}, content_type="application/json"
    ).json()
    assert (response["imported"], response["skipped"]) == (0, 6)
    assert client.post(ROOT + "/import-notes", account, content_type="application/json").json() == {
        "notes": notes
    }
    other_owner = {**account, "investor_id": make_investor().id}
    assert (
        client.post(
            ROOT + "/import-notes", other_owner, content_type="application/json"
        ).status_code
        == 409
    )
    dec = client.get(path).json()[0]
    assert Decimal(dec["invested"]) == 40
    assert Decimal(dec["spending"]) == 15
    assert Decimal(dec["left_over"]) == 60
    assert not BankTransaction.objects.exclude(salary_month=None).exists()
    assert BankTransaction.objects.count() == 6


def test_salary_inference_handles_following_gaps_without_guessing_between_two():
    from types import SimpleNamespace

    from folioman_app.services.cash_flow_import import salary_adjustments

    nov, dec, jan = date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)
    entries = [
        SimpleNamespace(date=date(2026, 12, day), amount=Decimal(amount), salary_month=None)
        for day, amount in [(3, 100), (28, 110)]
    ]
    assert salary_adjustments(entries, {dec, jan}) == {dec: -110, jan: 110}
    assert salary_adjustments(entries, {nov, dec, jan}) == {}
    assert salary_adjustments(entries, {dec}) == {}
    entries[0].salary_month = nov
    assert salary_adjustments(entries, {dec}) == {dec: -100, nov: 100}


@pytest.mark.django_db
def test_hydrogen_import_receives_payroll_notes_and_moves_early_salary(
    client, make_investor, monkeypatch
):
    notes = (
        "Transactions with EXAMPLE EMPLOYER .. are my salary or reimbursements. "
        "Salary can post within 3 days either way of the first."
    )
    monkeypatch.setattr(cash_flow_ai, "gemini_config", lambda: ("test-key", "gemini-3.8-flash"))
    monkeypatch.setattr(cash_flow_ai, "review_provider", lambda: "gemini")
    assert (
        client.put(
            ROOT + "/model-settings",
            {"model": "gemini-4-hydrogen"},
            content_type="application/json",
        ).status_code
        == 200
    )
    assert client.get(ROOT + "/model-settings").json()["model"] == "gemini-4-hydrogen"

    def fake_post(url, *, headers, json, timeout):
        assert url.endswith("/gemini-4-hydrogen:generateContent")
        assert json["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "HIGH"}
        req = loads(json["contents"][0]["parts"][0]["text"])
        assert req["import_notes"] == notes
        assert len(req["targets"]) == 1
        assert req["targets"][0]["matched_note_lines"] == [1]
        assert req["targets"][0]["nearby_salary_month"] == "2026-12"
        assert "987654321" not in str(req)
        assert "82741.19" not in str(req)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"suggestions":[{"ref":1,"category":"salary","confidence":"high",'
                                        '"salary_month":null}]}'
                                    )
                                }
                            ]
                        },
                    }
                ]
            },
        )

    monkeypatch.setattr(cash_flow_ai.httpx, "post", fake_post)
    entries = [
        ("2026-11-30", "82741.19", "82741.19", "NEFT-987654321-EXAMPLE EMPLOYER-TRANSFER"),
        ("2026-11-30", "1000", "83741.19", "EXAMPLE EMPLOYER REIMBURSEMENT"),
        ("2026-12-01", "-10", "83731.19", "SPENDING"),
    ]
    result = client.post(
        ROOT + "/import",
        {
            "investor_id": make_investor().id,
            "account_number": "000000001234",
            "notes": notes,
            "entries": [
                dict(date=when, amount=amount, balance=balance, description=description)
                for when, amount, balance, description in entries
            ],
        },
        content_type="application/json",
    ).json()
    assert not result["warning"]
    dec, nov = client.get(f"{ROOT}/accounts/{result['account_id']}/overview").json()
    assert Decimal(dec["income"]) == Decimal("82741.19")
    assert Decimal(dec["left_over"]) == Decimal("82731.19")
    assert Decimal(nov["income"]) == 1000


@pytest.mark.parametrize(
    ("posted", "expected"),
    [
        (date(2026, 12, 28), None),
        (date(2026, 12, 29), date(2027, 1, 1)),
        (date(2027, 1, 4), date(2027, 1, 1)),
        (date(2027, 1, 5), None),
    ],
)
def test_payroll_window(posted, expected):
    assert cash_flow_ai.nearby_salary_month(posted) == expected


@pytest.mark.django_db
def test_early_november_salary_stays_in_november_and_late_salary_moves_to_december(
    client, make_investor
):
    entries = [
        ("2026-10-01", 100, 100, "SALARY"),
        ("2026-11-02", 110, 210, "SALARY"),
        ("2026-11-30", 120, 330, "SALARY"),
        ("2026-12-17", 5, 335, "OTHER CREDIT"),
    ]
    payload = {
        "investor_id": make_investor().id,
        "account_number": "000000001234",
        "entries": [
            dict(date=when, amount=str(amount), balance=str(balance), description=description)
            for when, amount, balance, description in entries
        ],
    }
    result = client.post(ROOT + "/import", payload, content_type="application/json")
    assert result.status_code == 200
    months = client.get(f"{ROOT}/accounts/{result.json()['account_id']}/overview").json()
    assert [(row["month"], Decimal(row["income"])) for row in months] == [
        ("2026-12-01", 125),
        ("2026-11-01", 110),
        ("2026-10-01", 100),
    ]


@pytest.fixture
def bank(client, make_investor):
    rows = [
        ("2026-12-03", "25000", "25000", "NEFT-987654321-PRIVATE EMPLOYER-SALARY NOV 2026"),
        ("2026-12-30", "25000", "50000", "NEFT-123456789-PRIVATE EMPLOYER-SALARY DEC 2026"),
        ("2026-12-31", "-3000", "47000", "UPI/PRIVATE LANDLORD/private@upi"),
        ("2026-12-31", "-100", "46900", "UPI/UNKNOWN/111122223333"),
    ]
    response = client.post(
        ROOT + "/import",
        {
            "investor_id": make_investor().id,
            "account_number": "000000001234",
            "entries": [
                {"date": when, "amount": amount, "balance": balance, "description": description}
                for when, amount, balance, description in rows
            ],
        },
        content_type="application/json",
    )
    assert response.status_code == 200
    return f"{ROOT}/accounts/{response.json()['account_id']}"


@pytest.mark.django_db
def test_review_keeps_private_data_local_and_separates_salary_months(client, bank, monkeypatch):
    response = client.put(
        bank + "/review-settings",
        {"rules": [{"keyword": "private landlord", "category": "housing"}]},
        content_type="application/json",
    )
    assert response.status_code == 204

    def fake_model(targets, context):
        wire = json.dumps([targets, context])
        assert not any(
            secret in wire.lower() for secret in ("private", "@upi", "987654321", "111122223333")
        )
        assert all("amount" not in row and "date" not in row for row in targets)
        assert targets[0]["payer"] == targets[1]["payer"]
        assert targets[0]["explicit_salary_month"] == "2026-11"
        return [
            ModelSuggestion(ref=1, category="salary", confidence="high", salary_month="2026-12"),
            ModelSuggestion(ref=2, category="salary", confidence="high", salary_month="2026-12"),
            ModelSuggestion(ref=4, category="shopping", confidence="low"),
            ModelSuggestion(ref=4, category="salary", confidence="high"),
            ModelSuggestion(ref=42, category="salary", confidence="high"),
        ]

    monkeypatch.setattr(api, "suggest_with_ai", fake_model)
    review = client.post(
        bank + "/suggest", {"month": "2026-12-01"}, content_type="application/json"
    )
    assert review.status_code == 200
    proposed = review.json()["suggestions"]
    assert len(proposed) == 3
    assert sum(item["source"] == "keyword" for item in proposed) == 1
    assert not BankTransaction.objects.filter(category_confirmed=True).exists()
    response = client.post(
        bank + "/apply-review", {"entries": proposed}, content_type="application/json"
    )
    assert response.status_code == 204
    dec = client.get(bank + "/monthly", {"month": "2026-12-01"}).json()
    nov = client.get(bank + "/monthly", {"month": "2026-11-01"}).json()
    assert Decimal(dec["income"]) == Decimal("50000")
    assert Decimal(dec["salary_earned"]) == Decimal("25000")
    assert Decimal(dec["cash_change"]) == Decimal("46900")
    assert Decimal(dec["spending"]) == Decimal("3000")
    assert dec["uncategorized_count"] == 1
    assert Decimal(nov["income"]) == Decimal(0)
    assert Decimal(nov["salary_earned"]) == Decimal("25000")
    assert Decimal(nov["cash_change"]) == Decimal(0)
    assert len(nov["entries"]) == 1
    response = client.post(
        bank + "/apply-review", {"entries": proposed}, content_type="application/json"
    )
    assert response.status_code == 409


@pytest.mark.django_db
def test_provider_failure_keeps_keyword_suggestions_and_changes_nothing(client, bank, monkeypatch):
    client.put(
        bank + "/review-settings",
        {"rules": [{"keyword": "private landlord", "category": "housing"}]},
        content_type="application/json",
    )

    def unavailable(*_args):
        raise cash_flow_ai.CashFlowAIError("Model rate limited.")

    monkeypatch.setattr(api, "suggest_with_ai", unavailable)
    result = client.post(
        bank + "/suggest", {"month": "2026-12-01"}, content_type="application/json"
    ).json()
    assert result["warning"] == "Model rate limited."
    assert len(result["suggestions"]) == 1
    assert result["suggestions"][0]["source"] == "keyword"
    assert not BankTransaction.objects.filter(category_confirmed=True).exists()


def test_openrouter_request_uses_one_model_and_enforces_privacy(monkeypatch):
    monkeypatch.setattr(cash_flow_ai, "ai_config", lambda: ("test-key", cash_flow_ai.DEFAULT_MODEL))

    def fake_post(url, *, headers, json, timeout):
        assert url == "https://openrouter.ai/api/v1/chat/completions"
        assert headers["Authorization"] == "Bearer test-key"
        assert json["model"] == "~z-ai/glm-latest:free"
        assert "models" not in json
        assert json["provider"] == {"zdr": True, "data_collection": "deny"}
        assert timeout is not None
        return httpx.Response(429)

    monkeypatch.setattr(cash_flow_ai.httpx, "post", fake_post)
    features = cash_flow_ai.signals("UPI/private@upi", Decimal("-125.43"), date(2026, 12, 18))
    with pytest.raises(cash_flow_ai.CashFlowAIError, match="rate-limiting"):
        cash_flow_ai.suggest_with_openrouter([features], [])


def test_gemini_default_routes_structured_requests_without_fallback(monkeypatch):
    monkeypatch.setattr(cash_flow_ai, "gemini_config", lambda: ("test-key", "gemini-3.8-flash"))
    monkeypatch.setattr(cash_flow_ai, "ai_config", lambda: ("other-key", "other-model"))
    monkeypatch.setattr(cash_flow_ai.env, "str", lambda _name, default: default)
    assert cash_flow_ai.review_model() == ("gemini", "gemini-3.8-flash", True)

    def fake_post(url, *, headers, json, timeout):
        assert url == (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-3.8-flash:generateContent"
        )
        assert headers == {"x-goog-api-key": "test-key"}
        assert "private" not in str(json)
        assert json["generationConfig"]["responseMimeType"] == "application/json"
        assert json["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"thought": True, "text": "Do not use this part"},
                                {
                                    "text": (
                                        '{"suggestions":[{"ref":1,"category":"housing",'
                                        '"confidence":"high","salary_month":null}]}'
                                    )
                                },
                            ]
                        },
                    }
                ]
            },
        )

    monkeypatch.setattr(cash_flow_ai.httpx, "post", fake_post)
    features = cash_flow_ai.signals("UPI/private@upi rent", Decimal("-125.43"), date(2026, 12, 18))
    assert cash_flow_ai.suggest_categories([{"ref": 1, **features}], []) == [
        ModelSuggestion(ref=1, category="housing", confidence="high")
    ]

    monkeypatch.setattr(cash_flow_ai.httpx, "post", lambda *_a, **_kw: httpx.Response(429))
    with pytest.raises(cash_flow_ai.CashFlowAIError, match="Gemini quota"):
        cash_flow_ai.suggest_categories([], [])


def test_explicit_openrouter_selection_wins_when_both_keys_exist(monkeypatch):
    monkeypatch.setattr(cash_flow_ai.env, "str", lambda _name, _default: "openrouter")
    monkeypatch.setattr(cash_flow_ai, "gemini_config", lambda: ("test-key", "gemini-3.8-flash"))
    monkeypatch.setattr(cash_flow_ai, "ai_config", lambda: ("other-key", "other-model"))
    assert cash_flow_ai.review_model() == ("openrouter", "other-model", True)
