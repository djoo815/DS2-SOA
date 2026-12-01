"""
TuniSkill-DID stateful cyclic LangGraph agent (Plan-and-Solve pipeline + self-correction loop + human gates).

  intake ─► code_audit ─► ml_verification ─► market_alignment ─┬─► socratic_questions ─► mentor_gate ─┬─► mint_credential ─► END
               ▲                                (MCP tools)     │                         (interrupt)    └─► reject ─► END
               │                                                ├─► request_resubmission ─► await_resubmission (interrupt) ─┐
               └────────────────────────── self-correction cycle ◄──────────────────────────────────────────────────────┘
                                                                └─► reject (too many attempts) ─► END

State is checkpointed (PostgresSaver on PostgreSQL, InMemorySaver on SQLite tests), so a run can pause for days
at an interrupt (student fixing their code, mentor approval) and resume exactly where it stopped.
"""
import asyncio
import io
import json
import operator
import os
import sys
import uuid
import zipfile
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from typing import Annotated, TypedDict
from urllib.parse import quote

from django.conf import settings
from django.db import connection
from django.utils import timezone
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT))

from agent.skill_context import skill_catalog, skill_instructions  # noqa: E402
from agent.skills.tunisovereign_skills import (  # noqa: E402
    DarjaDialectParserSkill,
    JobMarketSkillGapAnalyzerSkill,
    PythonASTArchitectureAuditorSkill,
    W3CVerifiableCredentialMinterSkill,
)

MAX_ARCHIVE_FILES = 300
MAX_FILE_BYTES = 200_000


class SkillAgentState(TypedDict, total=False):
    thread_id: str
    project_code: str
    darja_input: str
    parsed_intent: dict
    audit_report: dict
    detected_skills: list
    anomaly_report: dict
    metrics: dict
    market_alignment: dict
    eligibility: dict
    attempts: int
    feedback: list
    socratic_questions: list
    mentor_decision: dict
    zk_receipt: dict
    status: str
    final_explanation: str
    node_trace: Annotated[list, operator.add]
    mcp_tools_invoked: Annotated[list, operator.add]
    skills_executed: Annotated[list, operator.add]


# ---------------------------------------------------------------- helpers
def _step(state, node, **detail):
    from backend.tunisovereign_core.notifications import broadcast

    entry = {"node": node, "at": datetime.now(dt_timezone.utc).isoformat(), **detail}
    broadcast("agent_step", {"thread_id": state["thread_id"], **entry})
    return [entry]


def _project(code):
    from backend.tunisovereign_core.models import StudentProject

    return StudentProject.objects.select_related("university", "owner").get(project_code=code)


def read_archive(project) -> dict:
    """Python sources of the uploaded .zip (size-limited; nothing is executed)."""
    if not project.source_archive:
        return {}
    files = {}
    with project.source_archive.open("rb") as fh, zipfile.ZipFile(io.BytesIO(fh.read())) as zf:
        for info in zf.infolist()[:MAX_ARCHIVE_FILES]:
            if info.filename.endswith(".py") and info.file_size <= MAX_FILE_BYTES:
                files[info.filename] = zf.read(info).decode("utf-8", errors="replace")
    return files


def get_chat_model():
    """Groq (free tier) if GROQ_API_KEY is set, else local Ollama if OLLAMA_MODEL is set, else None."""
    if settings.GROQ_API_KEY:
        from langchain_groq import ChatGroq

        return ChatGroq(model=settings.GROQ_MODEL, api_key=settings.GROQ_API_KEY, temperature=0.3)
    if settings.OLLAMA_MODEL:
        from langchain_ollama import ChatOllama

        return ChatOllama(model=settings.OLLAMA_MODEL, base_url=settings.OLLAMA_BASE_URL, temperature=0.3)
    return None


def _ask_llm(system: str, user: str):
    """Returns (lines, source). Falls back to None when no LLM is configured or the provider fails."""
    model = get_chat_model()
    if model is None:
        return None, "no-llm-configured"
    try:
        text = model.invoke([("system", system), ("human", user)]).content
    except Exception as exc:  # network / quota errors from the external provider
        return None, f"llm-error: {type(exc).__name__}"
    lines = [ln.strip(" -•*0123456789.)").strip() for ln in text.splitlines()]
    return [ln for ln in lines if ln][:3], type(model).__name__


def _system_prompt(skill_name: str) -> str:
    return (
        "You are the TuniSkill-DID agent auditing Tunisian students' projects.\n"
        f"Available skills:\n{skill_catalog()}\n\n"
        f"Detailed instructions for the skill used now:\n{skill_instructions(skill_name)}"
    )


def _mcp_env() -> dict:
    """The MCP subprocess must read the same database as this process (including the test DB)."""
    env = dict(os.environ)
    db = connection.settings_dict
    if db["ENGINE"].endswith("sqlite3"):
        env["SQLITE_PATH"] = str(db["NAME"])
        env.pop("POSTGRES_HOST", None)
    else:
        env["POSTGRES_DB"] = db["NAME"]
    return env


async def _mcp_calls(calls):
    """Runs a list of ("resource", uri) / ("tool", name, args) / ("prompt", name, args) in one MCP session."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from pydantic import AnyUrl

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_server.tunisovereign_mcp"], cwd=str(ROOT), env=_mcp_env()
    )
    results = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            for call in calls:
                if call[0] == "resource":
                    res = await session.read_resource(AnyUrl(call[1]))
                    results.append(json.loads(res.contents[0].text))
                elif call[0] == "tool":
                    res = await session.call_tool(call[1], call[2])
                    if res.isError:
                        raise RuntimeError(f"MCP tool {call[1]} failed: {res.content[0].text}")
                    results.append(json.loads(res.content[0].text))
                else:
                    res = await session.get_prompt(call[1], call[2])
                    results.append(res.messages[0].content.text)
    return results


def call_mcp(calls):
    return asyncio.run(_mcp_calls(calls))


def _get_web3():
    from web3 import Web3

    return Web3(Web3.HTTPProvider(settings.WEB3_RPC_URL))


# ---------------------------------------------------------------- nodes
def intake(state):
    parsed = DarjaDialectParserSkill().execute(state.get("darja_input", ""))
    return {
        "parsed_intent": parsed,
        "attempts": state.get("attempts", 0),
        "status": "RUNNING",
        "skills_executed": [DarjaDialectParserSkill.skill_name],
        "node_trace": _step(state, "intake", intent=parsed["intent"], market=parsed["target_market"]),
    }


def code_audit(state):
    from backend.tunisovereign_core.models import StudentProject

    project = _project(state["project_code"])
    files = read_archive(project)
    auditor = PythonASTArchitectureAuditorSkill()
    references = {}
    for other in StudentProject.objects.exclude(pk=project.pk).exclude(source_archive=""):
        references[other.project_code] = auditor.execute(read_archive(other))["fingerprint"]
    audit = auditor.execute(files, references)
    audit.pop("fingerprint")
    skills = JobMarketSkillGapAnalyzerSkill().execute(files)["detected_skills"]
    return {
        "audit_report": audit,
        "detected_skills": skills,
        "skills_executed": [auditor.skill_name, JobMarketSkillGapAnalyzerSkill.skill_name],
        "node_trace": _step(state, "code_audit", files=audit["files_analyzed"],
                            findings=audit["high_severity_count"], similarity=audit["max_similarity_pct"]),
    }


def ml_verification(state):
    from backend.tunisovereign_core.ml_anomaly import default_engine
    from backend.tunisovereign_core.models import AnomalyAndForecastEvent

    project = _project(state["project_code"])
    audit = state["audit_report"]
    history = list(project.readings.filter(metric_type="TEST_PASS").order_by("timestamp").values_list("value", flat=True))
    latest = {}
    for metric in ("COMPLEXITY", "AST_SIMILARITY", "SECURITY"):
        reading = project.readings.filter(metric_type=metric).order_by("-timestamp").first()
        latest[metric] = reading.value if reading else 0.0
    # Sandbox metrics (gRPC) combined with what the static audit just found.
    metrics = {
        "TEST_PASS": history[-1] if history else 0.0,
        "COMPLEXITY": audit["avg_complexity"] or latest["COMPLEXITY"],
        "AST_SIMILARITY": max(latest["AST_SIMILARITY"], audit["max_similarity_pct"]),
        "SECURITY": max(latest["SECURITY"], float(audit["high_severity_count"])),
    }
    report = default_engine.analyze(metrics, history or [0.0])
    already_recorded = project.anomalies.filter(  # e.g. by the gRPC stream that triggered this run
        anomaly_type=report["anomaly_type"], detected_at__gte=timezone.now() - timedelta(minutes=10)).exists()
    if report["is_anomaly"] and not already_recorded:
        AnomalyAndForecastEvent.objects.create(
            project=project, anomaly_type=report["anomaly_type"], severity=report["severity"],
            isolation_forest_score=report["isolation_forest_score"], z_score=report["z_score"],
            forecasted_test_pass_next=report["forecasted_test_pass_next"],
        )
    return {
        "metrics": metrics,
        "anomaly_report": report,
        "node_trace": _step(state, "ml_verification", severity=report["severity"], anomaly=report["anomaly_type"]),
    }


def market_alignment(state):
    project = _project(state["project_code"])
    m = state["metrics"]
    region = state["parsed_intent"]["target_market"]
    policy, market, alignment, eligibility = call_mcp([
        ("resource", f"skillgraph://university/{quote(project.university.name)}/credential-policy"),
        ("resource", f"skillgraph://market/{region}/competencies"),
        ("tool", "align_competencies_with_job_market", {"student_skills": state["detected_skills"], "region": region}),
        ("tool", "compute_credential_eligibility", {
            "test_pass_pct": m["TEST_PASS"], "security_findings": int(m["SECURITY"]),
            "max_similarity_pct": m["AST_SIMILARITY"], "threshold": project.university.min_competency_threshold,
        }),
    ])
    alignment["market_snapshot"] = market
    alignment["policy"] = policy
    return {
        "market_alignment": alignment,
        "eligibility": eligibility,
        "mcp_tools_invoked": ["resource:credential-policy", "resource:market-competencies",
                              "align_competencies_with_job_market", "compute_credential_eligibility"],
        "node_trace": _step(state, "market_alignment", eligible=eligibility["eligible"],
                            coverage=alignment["coverage_score"], missing=alignment["missing_skills"][:3]),
    }


def route_after_policy(state):
    if state["eligibility"]["eligible"] and state["anomaly_report"]["severity"] != "CRITICAL":
        return "socratic_questions"
    if state["attempts"] < settings.AGENT_MAX_ATTEMPTS - 1:
        return "request_resubmission"
    return "reject"


def request_resubmission(state):
    from backend.tunisovereign_core.notifications import notify_n8n

    reasons = list(state["eligibility"]["reasons"])
    if state["anomaly_report"]["severity"] == "CRITICAL" and not reasons:
        reasons.append(f"Critical anomaly detected: {state['anomaly_report']['anomaly_type']}")
    findings = [f"{f['type']} in {f['file']} line {f['line']}" for f in state["audit_report"]["findings"]]
    llm_lines, source = _ask_llm(
        _system_prompt(PythonASTArchitectureAuditorSkill.skill_name),
        "Write 3 short, concrete fixes in French for a student whose submission was refused for: "
        + "; ".join(reasons + findings),
    )
    feedback = llm_lines or reasons + [f"Corriger : {f}" for f in findings]
    project = _project(state["project_code"])
    notify_n8n("RESUBMISSION_REQUESTED", {"thread_id": state["thread_id"], "project_code": project.project_code,
                                          "student": project.owner.username, "feedback": feedback})
    return {
        "feedback": feedback,
        "attempts": state["attempts"] + 1,
        "status": "AWAITING_RESUBMISSION",
        "final_explanation": "Resubmission requested: " + " | ".join(reasons),
        "node_trace": _step(state, "request_resubmission", attempt=state["attempts"] + 1, llm=source),
    }


def await_resubmission(state):
    interrupt({"type": "resubmission", "feedback": state["feedback"]})  # pauses here until the student resubmits
    return {"status": "RUNNING", "node_trace": _step(state, "await_resubmission", resumed=True)}


def socratic_questions(state):
    from backend.tunisovereign_core.notifications import notify_n8n

    audit, missing = state["audit_report"], state["market_alignment"]["missing_skills"]
    prompt = call_mcp([("prompt", "socratic_oral_defense_prompt", {
        "audit_summary": json.dumps({k: audit[k] for k in ("classes", "functions", "avg_complexity",
                                                            "max_complexity", "findings")}),
        "missing_skills": ", ".join(missing[:5]) or "none",
    })])[0]
    llm_lines, source = _ask_llm(_system_prompt(PythonASTArchitectureAuditorSkill.skill_name), prompt)
    if not llm_lines:
        llm_lines = [
            f"Ta fonction la plus complexe a une complexité cyclomatique de {audit['max_complexity']} : "
            "comment la découperais-tu et comment la testerais-tu ?",
            f"Ton projet utilise {', '.join(state['detected_skills']) or 'Python'} : pourquoi ces choix "
            "et quelle alternative as-tu écartée ?",
            f"Le marché demande aussi {missing[0] if missing else 'Docker'} : comment l'intégrerais-tu "
            "dans ce projet ?",
        ]
    project = _project(state["project_code"])
    notify_n8n("MENTOR_APPROVAL_NEEDED", {"thread_id": state["thread_id"], "project_code": project.project_code,
                                          "student": project.owner.username, "questions": llm_lines})
    return {
        "socratic_questions": llm_lines,
        "mcp_tools_invoked": ["prompt:socratic_oral_defense_prompt"],
        "status": "AWAITING_MENTOR",
        "final_explanation": "Eligible: awaiting mentor approval after the oral-defense questions.",
        "node_trace": _step(state, "socratic_questions", llm=source),
    }


def mentor_gate(state):
    decision = interrupt({"type": "mentor_approval", "questions": state["socratic_questions"]})
    return {"mentor_decision": decision, "node_trace": _step(state, "mentor_gate", approved=decision["approved"])}


def route_after_mentor(state):
    return "mint_credential" if state["mentor_decision"]["approved"] else "reject"


def mint_credential(state):
    from eth_account import Account

    from backend.tunisovereign_core.models import AgentLoopExecution, OnChainZKReceipt
    from backend.tunisovereign_core.notifications import broadcast, notify_n8n
    from contracts.web3_zk_client import anchor_commitment

    project = _project(state["project_code"])
    w3 = _get_web3()
    chain = hex(w3.eth.chain_id)
    issuer_did = f"did:ethr:{chain}:{Account.from_key(settings.AGENT_PRIVATE_KEY).address}"
    owner = project.owner
    subject_did = (f"did:ethr:{chain}:{owner.wallet_address}" if owner.wallet_address
                   else f"did:web:tuniskill.tn:students:{owner.username}")
    score = state["eligibility"]["score"]
    skill = project.tech_stack or "Python"  # the declared stack, now verified by the audit and the mentor

    def anchor_fn(commitment, university, thread_id, score, threshold):
        return anchor_commitment(w3, settings.CONTRACT_ADDRESS, settings.AGENT_PRIVATE_KEY,
                                 commitment, university, thread_id, score, threshold)

    minted = W3CVerifiableCredentialMinterSkill().execute(
        subject_did=subject_did, issuer_did=issuer_did, university=project.university.name, skill=skill,
        level="Advanced" if score >= 95 else "Intermediate", score=score,
        threshold=state["eligibility"]["threshold"], thread_id=state["thread_id"], anchor_fn=anchor_fn,
    )
    receipt = minted["receipt"]
    OnChainZKReceipt.objects.create(
        agent_execution=AgentLoopExecution.objects.get(thread_id=state["thread_id"]),
        zk_commitment_hash=minted["commitment"], tx_hash=receipt["tx_hash"], block_number=receipt["block_number"],
        network_name=receipt["network"][:48], verifiable_credential=minted["credential"],
        issuer_did=issuer_did, subject_did=subject_did,
        public_inputs_json={"university": project.university.name, "score": score,
                            "threshold": state["eligibility"]["threshold"]},
    )
    project.is_credential_active = True
    project.save(update_fields=["is_credential_active"])
    event = {"thread_id": state["thread_id"], "project_code": project.project_code, "student": owner.username,
             "tx_hash": receipt["tx_hash"], "commitment": minted["commitment"], "skill": skill}
    notify_n8n("CREDENTIAL_MINTED", event)
    broadcast("credential_minted", event)
    return {
        "zk_receipt": {"commitment": minted["commitment"], **receipt},
        "status": "CREDENTIAL_MINTED",
        "skills_executed": [W3CVerifiableCredentialMinterSkill.skill_name],
        "final_explanation": (f"Credential '{skill}' minted for {project.project_code} (score {score}%). "
                              f"Commitment {minted['commitment'][:18]}... anchored in tx {receipt['tx_hash'][:18]}..."),
        "node_trace": _step(state, "mint_credential", tx_hash=receipt["tx_hash"]),
    }


def reject(state):
    from backend.tunisovereign_core.notifications import notify_n8n

    why = ("Mentor rejected: " + state["mentor_decision"].get("comment", "")) if state.get("mentor_decision") \
        else "Maximum attempts reached: " + " | ".join(state["eligibility"]["reasons"])
    notify_n8n("CREDENTIAL_REJECTED", {"thread_id": state["thread_id"], "project_code": state["project_code"],
                                       "reason": why})
    return {"status": "REJECTED", "final_explanation": why, "node_trace": _step(state, "reject", reason=why)}


# ---------------------------------------------------------------- graph
def build_graph():
    g = StateGraph(SkillAgentState)
    for name, fn in [("intake", intake), ("code_audit", code_audit), ("ml_verification", ml_verification),
                     ("market_alignment", market_alignment), ("request_resubmission", request_resubmission),
                     ("await_resubmission", await_resubmission), ("socratic_questions", socratic_questions),
                     ("mentor_gate", mentor_gate), ("mint_credential", mint_credential), ("reject", reject)]:
        g.add_node(name, fn)
    g.add_edge(START, "intake")
    g.add_edge("intake", "code_audit")
    g.add_edge("code_audit", "ml_verification")
    g.add_edge("ml_verification", "market_alignment")
    g.add_conditional_edges("market_alignment", route_after_policy,
                            ["socratic_questions", "request_resubmission", "reject"])
    g.add_edge("request_resubmission", "await_resubmission")
    g.add_edge("await_resubmission", "code_audit")  # the self-correction cycle
    g.add_edge("socratic_questions", "mentor_gate")
    g.add_conditional_edges("mentor_gate", route_after_mentor, ["mint_credential", "reject"])
    g.add_edge("mint_credential", END)
    g.add_edge("reject", END)
    return g


def _make_checkpointer():
    db = connection.settings_dict
    if db["ENGINE"].endswith("postgresql"):
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            conninfo=f"host={db['HOST']} port={db['PORT']} dbname={db['NAME']} user={db['USER']} password={db['PASSWORD']}",
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}, open=True,
        )
        saver = PostgresSaver(pool)
        saver.setup()
        return saver
    from langgraph.checkpoint.memory import InMemorySaver

    return InMemorySaver()


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph().compile(checkpointer=_make_checkpointer())
    return _GRAPH


def _config(thread_id):
    return {"configurable": {"thread_id": thread_id}}


def _sync_execution(thread_id):
    """Copies the checkpointed state into the AgentLoopExecution row (read by REST / GraphQL / dashboard)."""
    from backend.tunisovereign_core.models import AgentLoopExecution

    values = get_graph().get_state(_config(thread_id)).values
    execution = AgentLoopExecution.objects.get(thread_id=thread_id)
    execution.parsed_intent_json = values.get("parsed_intent", {})
    execution.mcp_tools_invoked = values.get("mcp_tools_invoked", [])
    execution.skills_executed = values.get("skills_executed", [])
    execution.node_trace = values.get("node_trace", [])
    execution.socratic_questions = values.get("socratic_questions", [])
    execution.final_recommendation = values.get("final_explanation", "")
    execution.confidence_score = values.get("market_alignment", {}).get("coverage_score", 0.0)
    execution.status = values.get("status", execution.status)
    execution.save()
    return execution


def start_agent_loop(project_code, darja_input, trigger_source, thread_id=None):
    from backend.tunisovereign_core.models import AgentLoopExecution

    thread_id = thread_id or f"tuniskill-{project_code}-{uuid.uuid4().hex[:8]}"
    AgentLoopExecution.objects.create(project=_project(project_code), thread_id=thread_id,
                                      trigger_source=trigger_source, darja_transcript=darja_input)
    get_graph().invoke({"thread_id": thread_id, "project_code": project_code, "darja_input": darja_input},
                       _config(thread_id))
    return _sync_execution(thread_id)


def resume_agent_loop(thread_id, payload: dict):
    get_graph().invoke(Command(resume=payload), _config(thread_id))
    return _sync_execution(thread_id)
