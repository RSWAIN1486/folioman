from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from folioman_app.models import BankAccount, BankTransaction

IMPORT = "/api/cash-flow/import"


def payload(investor_id):
    transactions = [
        ("2026-10-01", "20000.00", "22000.00", "SALARY"),
        ("2026-10-02", "-500.32", "21499.68", "BIGBASKET"),
        ("2026-10-03", "-3000.00", "18499.68", "MUTUAL FUND PURCHASE"),
        ("2026-10-04", "-200.03", "18299.65", "UPI/personal-reference/000000001234"),
        ("2026-10-05", "-2000.00", "16299.65", "CREDIT CARD PAYMENT"),
        ("2026-10-06", "10.00", "16309.65", "REFUND"),
        ("2026-11-01", "20000.00", "36309.65", "SALARY"),
    ]
    return {
        "investor_id": investor_id,
        "account_number": "000000001234",
        "entries": [
            {"date": when, "amount": amount, "balance": balance, "description": description}
            for when, amount, balance, description in transactions
        ],
    }


@pytest.mark.django_db
def test_import_monthly_review_and_overlapping_reimport(client, make_investor):
    investor = make_investor()
    statement = payload(investor.id)
    response = client.post(IMPORT, statement, content_type="application/json")
    assert response.status_code == 200
    account_id = response.json()["account_id"]
    assert response.json()["imported"] == 7
    assert BankAccount.objects.get().last_four == "1234"
    assert BankAccount.objects.get().fingerprint != statement["account_number"]
    path = f"/api/cash-flow/accounts/{account_id}/monthly"
    body = client.get(path, {"month": "2026-10-01"}).json()
    assert body["months"] == ["2026-11-01", "2026-10-01"]
    assert client.get(path).json()["month"] == "2026-11-01"
    assert Decimal(body["income"]) == 20000
    assert Decimal(body["spending"]) == Decimal("500.32")
    assert Decimal(body["invested"]) == 3000
    assert Decimal(body["cash_change"]) == Decimal("14309.65")
    assert Decimal(body["uncategorized_out"]) == Decimal("200.03")
    assert body["uncategorized_count"] == 1
    row = next(entry for entry in body["entries"] if entry["category"] == "uncategorized")
    assert row["description"] == "UPI/personal-reference/[account]"
    assert (
        b"personal-reference" not in BankTransaction.objects.get(id=row["id"]).description_encrypted
    )
    entry_path = f"/api/cash-flow/entries/{row['id']}"
    assert (
        client.patch(
            entry_path, {"category": "salary"}, content_type="application/json"
        ).status_code
        == 422
    )
    assert (
        client.patch(
            entry_path, {"category": "transport"}, content_type="application/json"
        ).status_code
        == 204
    )
    statement["entries"] = statement["entries"][1:5]
    response = client.post(IMPORT, statement, content_type="application/json").json()
    assert (response["imported"], response["skipped"]) == (0, 4)
    body = client.get(path, {"month": "2026-10-01"}).json()
    assert body["uncategorized_count"] == 0
    assert Decimal(body["spending"]) == Decimal("700.35")


@pytest.mark.django_db
def test_cash_flow_is_scoped_and_rejects_broken_balance_chains(client, make_investor):
    outsider = get_user_model().objects.create_user(username="other-advisor")
    other_investor = make_investor(owned_by=outsider)
    assert (
        client.post(IMPORT, payload(other_investor.id), content_type="application/json").status_code
        == 404
    )
    account = BankAccount.objects.create(
        investor=other_investor, fingerprint="other", last_four="1234"
    )
    row = BankTransaction.objects.create(
        account=account,
        date="2026-10-01",
        amount=10,
        balance=10,
        description_encrypted=b"not-visible",
        category="salary",
        fingerprint="other",
    )
    assert client.get("/api/cash-flow/accounts").json() == []
    assert client.get(f"/api/cash-flow/accounts/{account.pk}/monthly").status_code == 404
    assert (
        client.patch(
            f"/api/cash-flow/entries/{row.pk}",
            {"category": "transfer"},
            content_type="application/json",
        ).status_code
        == 404
    )
    investor = make_investor()
    statement = payload(investor.id)
    statement["entries"][1]["balance"] = "10.00"
    assert client.post(IMPORT, statement, content_type="application/json").status_code == 422
    assert not investor.bank_accounts.exists()


@pytest.mark.django_db
def test_bank_account_cannot_be_linked_to_two_investors(client, make_investor):
    assert (
        client.post(
            IMPORT, payload(make_investor().id), content_type="application/json"
        ).status_code
        == 200
    )
    assert (
        client.post(
            IMPORT, payload(make_investor().id), content_type="application/json"
        ).status_code
        == 409
    )
    assert BankAccount.objects.count() == 1
