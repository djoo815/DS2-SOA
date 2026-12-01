---
name: W3CVerifiableCredentialMinterSkill
description: Builds a W3C Verifiable Credential and a salted SHA-256 commitment, then anchors only the commitment on TuniSovereignLedger.sol through an injected Web3.py function.
---
# W3CVerifiableCredentialMinterSkill

**When to use:** `mint_credential` node, only after the mentor approved (human gate).

**Input:**
```
execute(subject_did, issuer_did, university, skill, level, score, threshold, thread_id, anchor_fn)
```

**Commitment:** `C = SHA256(subject_did | skill | level | score | threshold | salt)`, with a fresh 16-byte random salt per credential.

**Privacy:** only `C`, the university, the thread id and the public score/threshold go on-chain. The DID and the student's name stay in the off-chain VC.

**Verification:** whoever holds the VC (an employer) calls `recompute_commitment(vc)` and checks that `C` is anchored with `read_settlement`. Changing any field breaks the match.

**Refuses** to mint when `score < threshold`. The smart contract enforces the same rule.
