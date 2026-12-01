"""Real contract deployment + transactions on an in-memory EVM (eth-tester / py-evm)."""
import pytest
from eth_account import Account
from eth_tester.exceptions import TransactionFailed
from web3 import EthereumTesterProvider, Web3
from web3.exceptions import ContractLogicError

from contracts.web3_zk_client import anchor_commitment, deploy_ledger, read_settlement

# eth-tester raises TransactionFailed, Anvil raises ContractLogicError: the revert reason is what matters.
REVERTED = (ContractLogicError, TransactionFailed)


@pytest.fixture
def chain():
    w3 = Web3(EthereumTesterProvider())
    agent = Account.create()
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": agent.address, "value": w3.to_wei(10, "ether")})
    key = "0x" + agent.key.hex().removeprefix("0x")
    return w3, key, deploy_ledger(w3, key)


def test_anchor_then_read_back(chain):
    w3, key, address = chain
    commitment = "0x" + "aa" * 32
    receipt = anchor_commitment(w3, address, key, commitment, "ISG Tunis", "thread-1", 92, 85)
    assert receipt["tx_hash"].startswith("0x") and len(receipt["tx_hash"]) == 66
    record = read_settlement(w3, address, commitment)
    assert record["anchored"] is True
    assert (record["university"], record["achieved_score"], record["min_threshold"]) == ("ISG Tunis", 92, 85)


def test_contract_rejects_score_below_threshold(chain):
    w3, key, address = chain
    with pytest.raises(REVERTED, match="Score below competency threshold"):
        anchor_commitment(w3, address, key, "0x" + "bb" * 32, "ISG Tunis", "t", 70, 85)


def test_contract_rejects_duplicate_commitment(chain):
    w3, key, address = chain
    commitment = "0x" + "cc" * 32
    anchor_commitment(w3, address, key, commitment, "ISG Tunis", "t", 90, 85)
    with pytest.raises(REVERTED, match="Commitment already anchored"):
        anchor_commitment(w3, address, key, commitment, "ISG Tunis", "t", 90, 85)


def test_unknown_commitment_is_not_anchored(chain):
    w3, _, address = chain
    assert read_settlement(w3, address, "0x" + "dd" * 32) == {"anchored": False}
