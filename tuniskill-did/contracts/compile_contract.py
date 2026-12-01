"""
Compiles TuniSovereignLedger.sol with a local `solc` binary (>= 0.8.20) and writes
contracts/build/TuniSovereignLedger.json (abi + bytecode). The artifact is committed, so
Docker and the tests do not need solc; re-run this only after editing the contract.

    SOLC_BIN=/path/to/solc python contracts/compile_contract.py
"""
import json
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    solc = os.getenv("SOLC_BIN", "solc")
    out = subprocess.run(
        [solc, "--combined-json", "abi,bin", "--optimize", str(HERE / "TuniSovereignLedger.sol")],
        check=True, capture_output=True, text=True,
    )
    contracts = json.loads(out.stdout)["contracts"]
    compiled = next(v for k, v in contracts.items() if k.endswith(":TuniSovereignLedger"))
    abi = compiled["abi"] if isinstance(compiled["abi"], list) else json.loads(compiled["abi"])
    version = subprocess.run([solc, "--version"], capture_output=True, text=True).stdout.strip().splitlines()[-1]
    (HERE / "build").mkdir(exist_ok=True)
    (HERE / "build" / "TuniSovereignLedger.json").write_text(
        json.dumps({"contractName": "TuniSovereignLedger", "compiler": version, "abi": abi,
                    "bytecode": "0x" + compiled["bin"]}, indent=2)
    )
    print(f"Wrote contracts/build/TuniSovereignLedger.json ({version})")
