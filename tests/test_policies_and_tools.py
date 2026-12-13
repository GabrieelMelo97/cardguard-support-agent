"""Tests for deterministic financial policies, ACI self-healing errors, tenant isolation & idempotency."""

from cardguard.domain.policies import (
    evaluate_dispute_eligibility,
    evaluate_limit_increase_eligibility,
)
from cardguard.domain.repository import CardGuardRepository
from cardguard.domain.schemas import DisputeReason
from cardguard.tools.aci import CardGuardToolkit, DisputeOpenChargebackArgs


def test_dispute_policy_enforces_90_day_window_and_provisional_credit(isolated_settings) -> None:
    repo = CardGuardRepository(db_path=isolated_settings.database_path)
    repo.seed_demo_data()

    # Recent <= R$ 1500 -> eligible + full provisional credit
    tx_ok = repo.get_transaction("CUST-001", "TX-9001")
    assert tx_ok is not None
    pol_ok = evaluate_dispute_eligibility(tx_ok)
    assert pol_ok.eligible is True
    assert pol_ok.provisional_credit_brl == 890.0

    # High value > R$ 1500 -> eligible, no automatic provisional credit
    tx_high = repo.get_transaction("CUST-001", "TX-9002")
    assert tx_high is not None
    pol_high = evaluate_dispute_eligibility(tx_high)
    assert pol_high.eligible is True
    assert pol_high.provisional_credit_brl == 0.0

    # Older than 90 days -> ineligible
    tx_old = repo.get_transaction("CUST-001", "TX-9003")
    assert tx_old is not None
    pol_old = evaluate_dispute_eligibility(tx_old)
    assert pol_old.eligible is False
    assert pol_old.reason_code == "EXPIRED_DISPUTE_WINDOW"


def test_limit_increase_policy_blocks_overdue_and_caps_ratio(isolated_settings) -> None:
    repo = CardGuardRepository(db_path=isolated_settings.database_path)
    repo.seed_demo_data()

    # Overdue customer denied
    cust2 = repo.get_customer("CUST-002")
    card2 = repo.get_card_by_customer("CUST-002")
    assert cust2 and card2
    res2 = evaluate_limit_increase_eligibility(cust2, card2, 7000.0)
    assert res2.eligible is False
    assert res2.reason_code == "OVERDUE_INVOICE"

    # Good standing customer capped at 1.5x (15000 -> max 22500)
    cust1 = repo.get_customer("CUST-001")
    card1 = repo.get_card_by_customer("CUST-001")
    assert cust1 and card1
    res1 = evaluate_limit_increase_eligibility(cust1, card1, 40000.0)
    assert res1.eligible is True
    assert res1.max_approved_limit_brl == 22500.0


def test_aci_validation_returns_self_healing_error(isolated_settings) -> None:
    repo = CardGuardRepository(db_path=isolated_settings.database_path)
    repo.seed_demo_data()
    toolkit = CardGuardToolkit(repo)

    parsed, err = toolkit.validate_args("billing_get_invoice", {"reference_month": "12/2026"})
    assert parsed is None
    assert err is not None
    assert "YYYY-MM" in err


def test_tenant_isolation_prevents_idor_lookup(isolated_settings) -> None:
    repo = CardGuardRepository(db_path=isolated_settings.database_path)
    repo.seed_demo_data()
    # TX-9101 belongs to CUST-002; CUST-001 must NOT see it
    assert repo.get_transaction("CUST-001", "TX-9101") is None
    assert repo.get_transaction("CUST-002", "TX-9101") is not None


def test_dispute_creation_is_idempotent(isolated_settings) -> None:
    repo = CardGuardRepository(db_path=isolated_settings.database_path)
    repo.seed_demo_data()
    toolkit = CardGuardToolkit(repo)

    args = DisputeOpenChargebackArgs(
        tx_id="TX-9001",
        reason=DisputeReason.UNRECOGNIZED_CHARGE,
        idempotency_key="idem-test-9001",
    )
    first = toolkit.execute("dispute_open_chargeback", "CUST-001", args)
    assert first["ok"] is True
    assert first["idempotent_replay"] is False

    # Re-calling with same idempotency_key directly on repo returns identical dispute
    second, created = repo.create_dispute_idempotent(
        customer_id="CUST-001",
        tx_id="TX-9001",
        reason=DisputeReason.UNRECOGNIZED_CHARGE,
        provisional_credit_brl=890.0,
        idempotency_key="idem-test-9001",
    )
    assert created is False
    assert second.dispute_id == first["dispute_id"]
