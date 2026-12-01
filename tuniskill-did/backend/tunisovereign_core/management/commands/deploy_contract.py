"""
Deploys TuniSovereignLedger.sol (compiled artifact) to WEB3_RPC_URL unless CONTRACT_ADDRESS already has code.
On a fresh Anvil, the first deployment from account #0 always lands at 0x5FbDB2315678afecb367f032d93F642f64180aa3.
"""
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from web3 import Web3

from backend.tunisovereign_core.models import University
from contracts.web3_zk_client import deploy_ledger, network_name


class Command(BaseCommand):
    help = "Deploys the TuniSovereignLedger contract if needed."

    def handle(self, *args, **options):
        w3 = Web3(Web3.HTTPProvider(settings.WEB3_RPC_URL))
        for _ in range(30):
            if w3.is_connected():
                break
            time.sleep(1)
        else:
            raise CommandError(f"No EVM node reachable at {settings.WEB3_RPC_URL}")

        address = settings.CONTRACT_ADDRESS
        if address and w3.eth.get_code(Web3.to_checksum_address(address)):
            self.stdout.write(f"TuniSovereignLedger already deployed at {address} on {network_name(w3)}")
        else:
            deployed = deploy_ledger(w3, settings.AGENT_PRIVATE_KEY)
            if address and deployed.lower() != address.lower():
                raise CommandError(f"Deployed at {deployed} but CONTRACT_ADDRESS={address}: update your .env")
            address = deployed
            self.stdout.write(self.style.SUCCESS(f"TuniSovereignLedger deployed at {address} on {network_name(w3)}"))
        University.objects.update(contract_address=address)
