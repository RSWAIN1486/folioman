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
def test_chart_drilldown_and_bulk_corrections(client, make_investor):
    statement = payload(make_investor().id)
    statement["entries"][-1]["date"] = "2026-10-31"
    result = client.post(IMPORT, statement, content_type="application/json").json()
    account = f"/api/cash-flow/accounts/{result['account_id']}"
    path = account + "/transactions"

    def rows(bar, month="2026-10-01"):
        response = client.get(path, {"month": month, "bar": bar})
        assert response.status_code == 200
        return response.json()

    def edit(ids, action):
        return client.patch(path, {"ids": ids, "action": action}, content_type="application/json")

    def october():
        return client.get(account + "/overview").json()[-1]

    november_income = rows("income", "2026-11-01")
    assert [row["date"] for row in november_income] == ["2026-10-31"]
    spend = rows("spending")
    ids = [row["id"] for row in spend[:2]]
    moved = sum(abs(Decimal(row["amount"])) for row in spend[:2])
    assert edit([*ids, 999999], "exclude").status_code == 404
    assert not rows("excluded")
    assert edit(ids, "invested").status_code == 204
    assert Decimal(october()["invested"]) == 3000 + moved
    assert edit(ids, "exclude").status_code == 204
    assert {row["id"] for row in rows("excluded")} == set(ids)
    assert client.post(IMPORT, statement, content_type="application/json").status_code == 200
    assert {row["id"] for row in rows("excluded")} == set(ids)
    assert edit(ids, "include").status_code == 204
    assert {row["id"] for row in rows("invested")} >= set(ids)
    assert edit(ids, "reset").status_code == 204
    assert {row["id"] for row in rows("spending")} >= set(ids)
    total = sum(
        abs(Decimal(row["amount"])) * (1 if row["bucket"] == "income" else -1)
        for row in rows("left")
    )
    assert total == Decimal(october()["left_over"])
    assert BankTransaction.objects.count() == 7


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
def test_reimport_replaces_only_covered_dates(client, make_investor):
    statement = payload(make_investor().id)
    assert client.post(IMPORT, statement, content_type="application/json").status_code == 200
    rows = statement["entries"]
    corrected = [
        {**rows[1], "amount": "-450.32", "balance": "21549.68"},
        {**rows[3], "balance": "21349.65"},
    ]
    updated = {**statement, "entries": corrected}
    result = client.post(IMPORT, updated, content_type="application/json").json()
    assert (result["imported"], result["skipped"], result["removed"]) == (2, 0, 3)
    assert list(BankTransaction.objects.order_by("date").values_list("amount", flat=True)) == [
        20000,
        Decimal("-450.32"),
        Decimal("-200.03"),
        -2000,
        10,
        20000,
    ]
    result = client.post(IMPORT, updated, content_type="application/json").json()
    assert (result["imported"], result["skipped"], result["removed"]) == (0, 2, 0)


@pytest.mark.django_db
def test_clear_selected_posting_months_keeps_notes_and_other_accounts(client, make_investor):
    statement = payload(make_investor().id)
    statement["notes"] = "Transactions with AN EXAMPLE STORE are expenses."
    statement["entries"].append(
        dict(date="2026-12-01", amount="1", balance="36310.65", description="CREDIT")
    )
    other = {**statement, "account_number": "000000009876"}
    account_id = client.post(IMPORT, statement, content_type="application/json").json()[
        "account_id"
    ]
    other_id = client.post(IMPORT, other, content_type="application/json").json()["account_id"]
    path = f"/api/cash-flow/accounts/{account_id}/clear-months"
    assert (
        client.post(path, {"months": ["2026-11-02"]}, content_type="application/json").status_code
        == 422
    )
    months = {"months": ["2026-10-01", "2026-12-01", "2026-10-01"]}
    result = client.post(path, months, content_type="application/json")
    assert result.json() == {"removed": 7}
    assert BankTransaction.objects.filter(account_id=account_id).get().date.month == 11
    assert BankTransaction.objects.filter(account_id=other_id).count() == 8
    assert BankAccount.objects.get(pk=account_id).import_notes_encrypted
    assert client.post(path, months, content_type="application/json").json() == {"removed": 0}
    outsider = get_user_model().objects.create_user(username="other_cash_flow_owner")
    BankAccount.objects.filter(pk=other_id).update(investor=make_investor(owned_by=outsider))
    response = client.post(
        f"/api/cash-flow/accounts/{other_id}/clear-months", months, content_type="application/json"
    )
    assert response.status_code == 404
    assert BankTransaction.objects.filter(account_id=other_id).count() == 8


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
