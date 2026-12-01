"""Real contract deployment + signed transactions on Foundry Anvil."""
import pytest
from web3.exceptions import ContractLogicError

from contracts.web3_zk_client import anchor_commitment, read_settlement


@pytest.fixture
def ledger(chain, settings):
    return chain, settings.AGENT_PRIVATE_KEY, settings.CONTRACT_ADDRESS


def test_anchor_then_read_back(ledger):
    w3, key, address = ledger
    commitment = "0x" + "aa" * 32
    receipt = anchor_commitment(w3, address, key, commitment, "ISG Tunis", "thread-1", 92, 85)
    assert receipt["tx_hash"].startswith("0x") and len(receipt["tx_hash"]) == 66
    assert "Anvil" in receipt["network"]
    record = read_settlement(w3, address, commitment)
    assert record["anchored"] is True
    assert (record["university"], record["achieved_score"], record["min_threshold"]) == ("ISG Tunis", 92, 85)


def test_contract_rejects_score_below_threshold(ledger):
    w3, key, address = ledger
    with pytest.raises(ContractLogicError, match="Score below competency threshold"):
        anchor_commitment(w3, address, key, "0x" + "bb" * 32, "ISG Tunis", "t", 70, 85)


def test_contract_rejects_duplicate_commitment(ledger):
    w3, key, address = ledger
    commitment = "0x" + "cc" * 32
    anchor_commitment(w3, address, key, commitment, "ISG Tunis", "t", 90, 85)
    with pytest.raises(ContractLogicError, match="Commitment already anchored"):
        anchor_commitment(w3, address, key, commitment, "ISG Tunis", "t", 90, 85)


def test_unknown_commitment_is_not_anchored(ledger):
    w3, _, address = ledger
    assert read_settlement(w3, address, "0x" + "dd" * 32) == {"anchored": False}
