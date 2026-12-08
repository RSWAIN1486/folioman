from datetime import date

import pytest
from folioman_core.models import SecurityType, TransactionSource, TransactionType


@pytest.mark.django_db
def test_investor_summary_uses_first_verified_acquisition_in_scope(
    client, make_investor, make_security, make_transaction
):
    investor = make_investor()
    fund = make_security(security_type=SecurityType.MF.value)
    stock = make_security(security_type=SecurityType.EQUITY.value, symbol="TEST")

    def record(security, year, **kwargs):
        make_transaction(investor=investor, security=security, date=date(year, 1, 1), **kwargs)

    record(fund, 2017, cost_basis_complete=False)
    record(stock, 2018, source=TransactionSource.CORPORATE_ACTION.value)
    record(fund, 2019, transaction_type=TransactionType.DIVIDEND.value, units=0, amount=10)
    record(fund, 2020)
    record(fund, 2021, transaction_type=TransactionType.SELL.value)
    record(stock, 2022, transaction_type=TransactionType.TRANSFER_IN.value)
    record(fund, 2023)
    path = f"/api/investors/{investor.id}/summary"

    assert client.get(path, {"as_of": "2024-01-01"}).json()["first_invested_on"] == "2020-01-01"
    assert (
        client.get(path, {"as_of": "2022-06-01", "asset": "mf"}).json()["first_invested_on"]
        == "2020-01-01"
    )
    assert (
        client.get(path, {"as_of": "2024-01-01", "asset": "stocks"}).json()["first_invested_on"]
        == "2022-01-01"
    )
    assert client.get(path, {"as_of": "2019-12-31"}).json()["first_invested_on"] is None


@pytest.mark.django_db
def test_snapshot_without_acquisition_has_no_investment_start(client, make_holding):
    holding = make_holding()
    body = client.get(f"/api/investors/{holding.investor_id}/summary").json()
    assert body["first_invested_on"] is None
