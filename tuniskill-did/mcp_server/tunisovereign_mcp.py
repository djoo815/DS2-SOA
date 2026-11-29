"""
SkillGraphMCP: custom Python FastMCP server for TuniSkill-DID (Track 6), run over stdio.

Resources
  skillgraph://market/{region}/competencies            job-market demand per skill (EU / TN), refreshed by n8n
  skillgraph://university/{university}/credential-policy  thresholds a submission must meet
Tools
  align_competencies_with_job_market(student_skills, region)
  compute_credential_eligibility(test_pass_pct, security_findings, max_similarity_pct, threshold)
Prompt
  socratic_oral_defense_prompt(audit_summary, missing_skills)

    python -m mcp_server.tunisovereign_mcp      # stdio transport (spawned by the LangGraph agent)
"""
import os
import sys
from urllib.parse import unquote

import django
from asgiref.sync import sync_to_async

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from mcp.server.fastmcp import FastMCP  # noqa: E402

from agent.skills.tunisovereign_skills import JobMarketSkillGapAnalyzerSkill  # noqa: E402
from backend.tunisovereign_core.models import MarketCompetency, University  # noqa: E402

PLAGIARISM_SIMILARITY_PCT = 80.0
MAX_HIGH_SEVERITY_FINDINGS = 0

mcp = FastMCP("SkillGraphMCP")


def _market(region: str) -> dict:
    rows = MarketCompetency.objects.filter(region=region.upper()).values_list("skill", "demand_score")
    return dict(rows)


@mcp.resource("skillgraph://market/{region}/competencies")
async def market_competencies(region: str) -> dict:
    """Share of job offers asking for each skill in the EU remote market or Tunisian tech hubs."""
    return await sync_to_async(_market)(region)


@mcp.resource("skillgraph://university/{university}/credential-policy")
async def credential_policy(university: str) -> dict:
    """Thresholds a submission must satisfy before a credential can be minted."""
    uni = await sync_to_async(University.objects.get)(name=unquote(university))
    return {
        "university": uni.name,
        "governorate": uni.governorate,
        "min_test_pass_pct": uni.min_competency_threshold,
        "max_similarity_pct": PLAGIARISM_SIMILARITY_PCT,
        "max_high_severity_findings": MAX_HIGH_SEVERITY_FINDINGS,
    }


@mcp.tool()
async def align_competencies_with_job_market(student_skills: list[str], region: str) -> dict:
    """Compares the student's detected skills with market demand; missing skills are sorted by demand."""
    market = await sync_to_async(_market)(region)
    return {"region": region.upper(), "market_skills": len(market),
            **JobMarketSkillGapAnalyzerSkill.compute_gap(student_skills, market)}


@mcp.tool()
def compute_credential_eligibility(
    test_pass_pct: float, security_findings: int, max_similarity_pct: float, threshold: float
) -> dict:
    """Deterministic policy check: tests, security and originality must all pass."""
    reasons = []
    if test_pass_pct < threshold:
        reasons.append(f"Test pass rate {test_pass_pct:.1f}% < required {threshold:.0f}%")
    if security_findings > MAX_HIGH_SEVERITY_FINDINGS:
        reasons.append(f"{security_findings} high-severity security finding(s)")
    if max_similarity_pct >= PLAGIARISM_SIMILARITY_PCT:
        reasons.append(f"AST similarity {max_similarity_pct:.0f}% >= {PLAGIARISM_SIMILARITY_PCT:.0f}% (plagiarism)")
    return {"eligible": not reasons, "reasons": reasons, "score": round(test_pass_pct), "threshold": round(threshold)}


@mcp.prompt()
def socratic_oral_defense_prompt(audit_summary: str, missing_skills: str) -> str:
    """Template used by the agent's LLM to generate oral-defense questions."""
    return (
        "You are a demanding but kind Tunisian university examiner. Based on this static audit of a student's "
        f"Python project:\n{audit_summary}\nand these skills the job market wants but the project lacks: "
        f"{missing_skills}\nwrite exactly 3 Socratic oral-defense questions in French that check the student "
        "really understands their own code. One question per line, no numbering, no preamble."
    )


if __name__ == "__main__":
    mcp.run()
