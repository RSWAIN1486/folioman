"""Families API: CRUD, demote-on-delete, combined aggregate valuation."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from folioman_app.models import Family, Investor, NAVHistory
from folioman_core.models import SecurityType

pytestmark = pytest.mark.django_db


def _post(client, url, payload):
    return client.post(url, data=payload, content_type="application/json")


def test_create_family_starts_empty(client):
    resp = _post(client, "/api/families/", {"name": "Sharma Family"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Sharma Family"
    assert body["investor_count"] == 0


def test_create_family_with_existing_investors(client, make_family, make_investor):
    old_family = make_family()
    solo = make_investor()
    moving = make_investor(family=old_family)
    staying = make_investor(family=old_family)

    resp = _post(
        client,
        "/api/families/",
        {"name": "New family", "investor_ids": [solo.id, moving.id, moving.id]},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["investor_count"] == 2
    detail = client.get(f"/api/families/{body['id']}").json()
    assert {i["id"] for i in detail["investors"]} == {solo.id, moving.id}
    assert list(old_family.investors.values_list("id", flat=True)) == [staying.id]


def test_create_family_rejects_unknown_or_unowned_members_atomically(
    client, django_user_model, make_family, make_investor
):
    old_family = make_family()
    owned = make_investor(family=old_family)
    other = make_investor(owned_by=django_user_model.objects.create_user(username="other"))

    for unavailable_id in (other.id, other.id + 1):
        resp = _post(
            client,
            "/api/families/",
            {"name": "New family", "investor_ids": [owned.id, unavailable_id]},
        )
        assert resp.status_code == 404

    assert not Family.objects.filter(name="New family").exists()
    owned.refresh_from_db()
    other.refresh_from_db()
    assert owned.family_id == old_family.id
    assert other.family_id is None


def test_duplicate_family_name_does_not_move_members(client, make_family, make_investor):
    existing = make_family()
    solo = make_investor()

    resp = _post(client, "/api/families/", {"name": existing.name, "investor_ids": [solo.id]})

    assert resp.status_code == 409
    solo.refresh_from_db()
    assert solo.family_id is None


def test_family_detail_embeds_investors(client, make_family, make_investor):
    fam = make_family()
    make_investor(family=fam, name="Mr S")
    make_investor(family=fam, name="Mrs S")
    body = client.get(f"/api/families/{fam.id}").json()
    assert body["investor_count"] == 2
    assert {i["name"] for i in body["investors"]} == {"Mr S", "Mrs S"}


def test_delete_family_demotes_investors_to_solo(client, make_family, make_investor):
    fam = make_family()
    ids = [make_investor(family=fam).id for _ in range(3)]
    assert client.delete(f"/api/families/{fam.id}").status_code == 204
    # investors survive, now unaffiliated
    for iid in ids:
        assert Investor.objects.get(id=iid).family_id is None


def test_get_missing_family_404(client):
    assert client.get("/api/families/999999").status_code == 404


def test_family_aggregate_sums_in_inr(
    client, make_family, make_investor, make_security, make_holding, make_folio
):
    fam = make_family()
    inv1 = make_investor(family=fam)
    inv2 = make_investor(family=fam)
    make_folio(investor=inv1)
    make_folio(investor=inv2)
    mf = make_security(security_type=SecurityType.MF.value)
    eq = make_security(
        security_type=SecurityType.EQUITY.value, isin="INE002A01018", symbol="RELIANCE"
    )
    make_holding(investor=inv1, security=mf, units=Decimal("100"), as_of_date=dt.date(2025, 6, 1))
    make_holding(investor=inv2, security=eq, units=Decimal("10"), as_of_date=dt.date(2025, 6, 1))
    NAVHistory.objects.create(security=mf, date=dt.date(2025, 6, 1), nav=Decimal("75"))
    NAVHistory.objects.create(security=eq, date=dt.date(2025, 5, 30), nav=Decimal("2800"))
    NAVHistory.objects.create(security=eq, date=dt.date(2025, 6, 1), nav=Decimal("2850"))

    body = client.get(f"/api/families/{fam.id}/aggregate", {"as_of": "2025-06-01"}).json()
    # 100*75 + 10*2850 = 36,000
    assert Decimal(str(body["total_inr"])) == Decimal("36000")
    assert body["investor_count"] == 2
    assert body["folio_count"] == 2
    assert body["stale_count"] == 0
    mix = {row["security_type"]: Decimal(str(row["value_inr"])) for row in body["asset_mix"]}
    assert mix["mf"] == Decimal("7500")
    assert mix["equity"] == Decimal("28500")
    categories = {row["label"]: Decimal(row["value_inr"]) for row in body["category_mix"]}
    assert categories["Equity"] == Decimal("28500")
    assert Decimal(body["day_change_inr"]) == Decimal("500")
    # top holdings sorted by value desc
    assert body["top_holdings"][0]["security_type"] == "equity"


def test_family_aggregate_without_prices_is_stale(
    client, make_family, make_investor, make_security, make_holding
):
    fam = make_family()
    inv = make_investor(family=fam)
    mf = make_security(security_type=SecurityType.MF.value)
    make_holding(investor=inv, security=mf, units=Decimal("100"), as_of_date=dt.date(2025, 6, 1))
    # no NAVHistory -> no price -> stale, total 0
    body = client.get(f"/api/families/{fam.id}/aggregate", {"as_of": "2025-06-01"}).json()
    assert Decimal(str(body["total_inr"])) == Decimal("0")
    assert body["stale_count"] == 1


def test_family_aggregate_combines_shared_holdings_and_lists_current_owners(
    client, make_family, make_investor, make_security, make_transaction, make_holding
):
    family = make_family()
    first = make_investor(family=family)
    second = make_investor(family=family)
    outsider = make_investor()
    shared = make_security(name="Shared Fund")
    solo = make_security(name="Solo Fund", isin="INF000000002")
    as_of = dt.date(2025, 6, 1)
    NAVHistory.objects.create(security=shared, date=as_of, nav=Decimal("20"))
    NAVHistory.objects.create(security=solo, date=as_of, nav=Decimal("15"))
    make_transaction(investor=first, security=shared, units=Decimal("100"))
    make_transaction(investor=second, security=shared, units=Decimal("50"))
    make_holding(
        investor=first, security=solo, units=Decimal("25"), avg_cost_observed=Decimal("10")
    )
    make_transaction(investor=second, security=solo, units=Decimal("30"))
    make_transaction(
        investor=second, security=solo, units=Decimal("30"), date=as_of, transaction_type="sell"
    )
    make_holding(investor=outsider, security=shared, units=Decimal("999"))

    response = client.get(f"/api/families/{family.id}/aggregate", {"as_of": as_of.isoformat()})
    assert response.status_code == 200
    body = response.json()
    assert body["holdings_count"] == 2
    assert Decimal(body["total_inr"]) == Decimal("3375")
    holdings = {row["name"]: row for row in body["top_holdings"]}
    assert set(holdings["Shared Fund"]["investor_ids"]) == {first.id, second.id}
    assert Decimal(holdings["Shared Fund"]["units"]) == Decimal("150")
    assert Decimal(holdings["Shared Fund"]["invested_inr"]) == Decimal("1500")
    assert holdings["Shared Fund"]["return_pct"] == pytest.approx(1)
    assert holdings["Solo Fund"]["investor_ids"] == [first.id]


def test_family_cash_activity_groups_only_complete_member_cashflows(
    client, make_family, make_investor, make_security, make_transaction, django_user_model
):
    family = make_family()
    first = make_investor(family=family)
    second = make_investor(family=family)
    make_transaction(investor=first, amount=Decimal("500"))
    stock = make_security(security_type=SecurityType.EQUITY.value, symbol="EXAMPLE")
    make_transaction(
        investor=second, security=stock, units=Decimal("3"), nav_or_price=Decimal("10.25")
    )
    make_transaction(investor=first, transaction_type="sell", amount=Decimal("90"))
    make_transaction(investor=second, amount=Decimal("999"), cost_basis_complete=False)
    make_transaction(investor=second, transaction_type="dividend_reinvest", amount=Decimal("999"))
    make_transaction(investor=make_investor(), amount=Decimal("999"))
    other_user = django_user_model.objects.create_user(username="other")
    other_family = make_family(owned_by=other_user)
    make_transaction(
        investor=make_investor(family=other_family, owned_by=other_user), amount=Decimal("999")
    )

    response = client.get(f"/api/families/{family.id}/cash-activity")
    assert response.status_code == 200
    assert [(r["transaction_type"], Decimal(r["amount"]), r["count"]) for r in response.json()] == [
        ("buy", Decimal("530.75"), 2),
        ("sell", Decimal("90"), 1),
    ]
    assert client.get(f"/api/families/{other_family.id}/cash-activity").status_code == 404
