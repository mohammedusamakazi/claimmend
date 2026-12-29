"""The payer allow-list (D12): only listed payers are processed, decided on the paying insurer."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from claimmend.payers import Payer, PayerAllowList, check_claim, load_allow_list
from synth.visits import generate

DEMO = Path(__file__).resolve().parent.parent / "config" / "payers" / "sa-demo.yaml"


def test_demo_list_loads_and_excludes_payer_x() -> None:
    allow = load_allow_list(DEMO)
    assert {p.license for p in allow.payers} == {"DEMO-INS-A", "DEMO-INS-B", "DEMO-INS-C"}
    assert allow.find("DEMO-INS-X") is None


def test_listed_and_unlisted_claims() -> None:
    allow = load_allow_list(DEMO)
    visits = generate(120)
    decisions = [(v.claim.coverage.payer_license, check_claim(v.claim, allow)) for v in visits]
    assert any(lic == "DEMO-INS-X" for lic, _ in decisions), "synthetic data must include Payer X"
    for license, decision in decisions:
        assert decision.allowed is (license != "DEMO-INS-X")
        assert decision.list_version == allow.version


def test_decision_uses_the_payer_not_the_administrator() -> None:
    allow = load_allow_list(DEMO)
    claim = generate(1)[0].claim.model_copy(deep=True)
    claim.coverage.payer_license = "DEMO-INS-X"  # paid by an unlisted insurer...
    claim.insurer.license = "DEMO-INS-A"  # ...even if the message is routed through a listed one
    assert not check_claim(claim, allow).allowed


def test_missing_payer_is_skipped() -> None:
    allow = load_allow_list(DEMO)
    claim = generate(1)[0].claim.model_copy(deep=True)
    claim.coverage.payer_license = ""
    claim.insurer.license = ""
    decision = check_claim(claim, allow)
    assert not decision.allowed and "no paying insurer" in decision.reason


def test_duplicate_payers_are_rejected() -> None:
    payer = Payer(
        license="P1",
        name="P",
        model="takaful",
        source="doc",
        approved_by="o",
        approved_on=date(2026, 1, 1),
    )
    with pytest.raises(ValidationError):
        PayerAllowList(version=1, country="SA", payers=[payer, payer])


def test_only_cooperative_or_takaful_can_be_listed() -> None:
    with pytest.raises(ValidationError):
        Payer(
            license="P1",
            name="P",
            model="conventional",  # type: ignore[arg-type]
            source="doc",
            approved_by="o",
            approved_on=date(2026, 1, 1),
        )
