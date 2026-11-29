"""Unit tests for the 4 modular Agent Skills (pure Python, no DB)."""
import pytest

from agent.skills.tunisovereign_skills import (
    DarjaDialectParserSkill,
    JobMarketSkillGapAnalyzerSkill,
    PythonASTArchitectureAuditorSkill,
    W3CVerifiableCredentialMinterSkill,
)

CLEAN_CODE = '''
from django.db import models
from rest_framework import viewsets

class Order(models.Model):
    total = models.FloatField()

def discount(total, vip):
    if vip and total > 100:
        return total * 0.9
    return total
'''
LEAKY_CODE = '''
import os
API_KEY = "sk-live-123456"

def find_user(cursor, name):
    cursor.execute(f"SELECT * FROM users WHERE name = '{name}'")
    return eval(name)
'''


class TestDarjaDialectParserSkill:
    def test_skill_gap_in_arabizi_targets_europe(self):
        out = DarjaDialectParserSkill().execute(
            "3malt projet Django PRJ-TUN-001, n7eb na3ref chnowa ynaqesni bech nekhdem f Europe"
        )
        assert out["intent"] == "SKILL_GAP"
        assert out["target_market"] == "EU"
        assert out["project_code"] == "PRJ-TUN-001"
        assert out["script"] == "arabizi"

    def test_arabic_script_credential_request_defaults_to_tunisia(self):
        out = DarjaDialectParserSkill().execute("نحب الشهادة متاعي")
        assert out["script"] == "arabic"
        assert out["target_market"] == "TN"

    def test_default_intent_is_audit(self):
        assert DarjaDialectParserSkill().execute("salam")["intent"] == "AUDIT_PROJECT"


class TestPythonASTArchitectureAuditorSkill:
    def test_clean_code_has_no_findings(self):
        out = PythonASTArchitectureAuditorSkill().execute({"app/models.py": CLEAN_CODE})
        assert out["high_severity_count"] == 0
        assert out["classes"] == 1 and out["functions"] == 1
        assert out["max_complexity"] == 3  # 1 + if + and

    def test_detects_secret_sql_injection_and_eval(self):
        out = PythonASTArchitectureAuditorSkill().execute({"app/db.py": LEAKY_CODE})
        assert {f["type"] for f in out["findings"]} == {"HARDCODED_SECRET", "SQL_INJECTION", "DANGEROUS_EVAL"}

    def test_parametrized_sql_is_not_flagged(self):
        code = "def f(c, n):\n    c.execute('SELECT * FROM t WHERE n = %s', [n])\n"
        assert PythonASTArchitectureAuditorSkill().execute({"a.py": code})["high_severity_count"] == 0

    def test_renamed_copy_is_detected_as_plagiarism(self):
        skill = PythonASTArchitectureAuditorSkill()
        original = skill.execute({"a.py": CLEAN_CODE})
        renamed = CLEAN_CODE.replace("discount", "reduction").replace("total", "montant").replace("vip", "fidele")
        out = skill.execute({"b.py": renamed}, reference_fingerprints={"PRJ-X": original["fingerprint"]})
        assert out["max_similarity_pct"] == 100.0
        assert out["most_similar_project"] == "PRJ-X"

    def test_syntax_error_is_reported_not_raised(self):
        out = PythonASTArchitectureAuditorSkill().execute({"broken.py": "def f(:\n"})
        assert out["syntax_errors"] == ["broken.py:1"]


class TestJobMarketSkillGapAnalyzerSkill:
    def test_detects_skills_from_imports(self):
        out = JobMarketSkillGapAnalyzerSkill().execute({"a.py": CLEAN_CODE})
        assert out["detected_skills"] == ["Django", "REST APIs"]

    def test_gap_is_sorted_by_market_demand(self):
        gap = JobMarketSkillGapAnalyzerSkill.compute_gap(
            ["Django"], {"Django": 0.5, "Docker": 0.3, "GraphQL": 0.2}
        )
        assert gap["matched_skills"] == ["Django"]
        assert gap["missing_skills"] == ["Docker", "GraphQL"]
        assert gap["coverage_score"] == 0.5


class TestW3CVerifiableCredentialMinterSkill:
    def _mint(self, score=92, threshold=85):
        calls = []

        def fake_anchor(commitment, university, thread_id, score, threshold):
            calls.append((commitment, university, thread_id, score, threshold))
            return {"tx_hash": "0x" + "ab" * 32, "block_number": 7, "network": "test"}

        out = W3CVerifiableCredentialMinterSkill().execute(
            subject_did="did:ethr:0x7a69:0xabc", issuer_did="did:ethr:0x7a69:0xdef", university="ISG Tunis",
            skill="Django Backend", level="Intermediate", score=score, threshold=threshold,
            thread_id="t-1", anchor_fn=fake_anchor,
        )
        return out, calls

    def test_mints_w3c_credential_and_anchors_only_the_commitment(self):
        out, calls = self._mint()
        vc = out["credential"]
        assert vc["type"][0] == "VerifiableCredential"
        assert vc["@context"][0] == "https://www.w3.org/2018/credentials/v1"
        assert calls == [(out["commitment"], "ISG Tunis", "t-1", 92, 85)]  # no DID / name sent on-chain
        assert vc["proof"]["txHash"] == "0x" + "ab" * 32

    def test_commitment_can_be_recomputed_and_detects_tampering(self):
        out, _ = self._mint()
        skill = W3CVerifiableCredentialMinterSkill()
        assert skill.recompute_commitment(out["credential"]) == out["commitment"]
        out["credential"]["credentialSubject"]["score"] = 99
        assert skill.recompute_commitment(out["credential"]) != out["commitment"]

    def test_refuses_to_mint_below_threshold(self):
        with pytest.raises(ValueError):
            self._mint(score=70)

    def test_each_credential_gets_a_fresh_salt(self):
        a, _ = self._mint()
        b, _ = self._mint()
        assert a["commitment"] != b["commitment"]
