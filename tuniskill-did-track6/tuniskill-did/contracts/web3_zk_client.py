"""
Web3.py client for TuniSovereignLedger.sol: deploys the contract, anchors credential commitments with
real signed transactions, and reads them back for verification.
Works with local Foundry Anvil (ChainID 31337), Polygon Amoy / Arbitrum Sepolia, or eth-tester (tests).
"""
import json
from pathlib import Path

from eth_account import Account
from web3 import Web3

ARTIFACT = Path(__file__).resolve().parent / "build" / "TuniSovereignLedger.json"


def load_artifact() -> dict:
    return json.loads(ARTIFACT.read_text())


def network_name(w3: Web3) -> str:
    names = {31337: "Foundry-Anvil-Local", 80002: "Polygon-Amoy", 421614: "Arbitrum-Sepolia"}
    chain_id = w3.eth.chain_id
    return f"{names.get(chain_id, 'EVM')} (ChainID {chain_id})"


def _send(w3: Web3, private_key: str, tx: dict):
    account = Account.from_key(private_key)
    tx.setdefault("from", account.address)
    tx["nonce"] = w3.eth.get_transaction_count(account.address)
    signed = account.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    return w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)


def deploy_ledger(w3: Web3, private_key: str) -> str:
    art = load_artifact()
    contract = w3.eth.contract(abi=art["abi"], bytecode=art["bytecode"])
    tx = contract.constructor().build_transaction({"from": Account.from_key(private_key).address})
    return _send(w3, private_key, tx).contractAddress


def get_ledger(w3: Web3, address: str):
    return w3.eth.contract(address=Web3.to_checksum_address(address), abi=load_artifact()["abi"])


def anchor_commitment(w3, contract_address, private_key, commitment, university, thread_id, score, threshold) -> dict:
    ledger = get_ledger(w3, contract_address)
    tx = ledger.functions.anchorZKSettlement(
        bytes.fromhex(commitment[2:]), university, thread_id, int(score), int(threshold)
    ).build_transaction({"from": Account.from_key(private_key).address})
    receipt = _send(w3, private_key, tx)
    if receipt.status != 1:
        raise RuntimeError(f"anchorZKSettlement reverted (tx {receipt.transactionHash.hex()})")
    return {
        "tx_hash": "0x" + receipt.transactionHash.hex().removeprefix("0x"),
        "block_number": receipt.blockNumber,
        "network": network_name(w3),
    }


def read_settlement(w3, contract_address, commitment) -> dict:
    """Returns the on-chain record, or {"anchored": False} when the commitment is unknown."""
    s = get_ledger(w3, contract_address).functions.settlements(bytes.fromhex(commitment[2:])).call()
    if s[5] == 0:  # timestamp
        return {"anchored": False}
    return {"anchored": True, "university": s[1], "agent_thread_id": s[2], "achieved_score": s[3],
            "min_threshold": s[4], "timestamp": s[5], "verifier_agent": s[6]}


if __name__ == "__main__":
    import os

    w3 = Web3(Web3.HTTPProvider(os.getenv("WEB3_RPC_URL", "http://localhost:8545")))
    key = os.environ["AGENT_PRIVATE_KEY"]
    address = deploy_ledger(w3, key)
    demo = "0x" + "11" * 32
    print("Deployed at", address, "on", network_name(w3))
    print("Anchor:", anchor_commitment(w3, address, key, demo, "ISG Tunis", "demo-thread", 92, 85))
    print("Read back:", read_settlement(w3, address, demo))
