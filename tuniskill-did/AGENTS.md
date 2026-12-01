# AGENTS.md — TuniSkill-DID (DS2 2026–2027, Track 6)

Context for AI coding agents and for the platform's own LangGraph agent. Read this first; open a skill's
`SKILL.md` only when you need that skill (progressive context: see `agent/skill_context.py`).

## What the platform does
Audits Tunisian students' Python projects, measures their gap with EU / Tunisian job-market demand, asks
Socratic oral-defense questions, and — after a human mentor approves — mints a W3C Verifiable Credential
whose salted commitment is anchored on `TuniSovereignLedger.sol`.

## Map
| Layer | Where |
|---|---|
| Django 6 models, JWT (4 roles), REST | `backend/tunisovereign_core/models.py`, `api_rest.py`, `authentication.py` |
| GraphQL + DataLoaders | `backend/tunisovereign_core/schema_graphql.py` |
| gRPC (proto3) | `protos/tunisovereign.proto`, `grpc_service/server.py` (stubs generated, do not edit) |
| Sandbox simulator | `simulator/tunisian_simulator.py` |
| ML (IsolationForest + z-score + forecast) | `backend/tunisovereign_core/ml_anomaly.py`, triggered by `signals.py` |
| LangGraph agent | `agent/langgraph_agent.py` |
| FastMCP server (SkillGraphMCP) | `mcp_server/tunisovereign_mcp.py` (stdio, spawned by the agent) |
| Skills | `agent/skills/tunisovereign_skills.py` + `agent/skills/*/SKILL.md` |
| Blockchain | `contracts/TuniSovereignLedger.sol`, `contracts/web3_zk_client.py`, `contracts/build/` |
| WebSockets / n8n events | `backend/tunisovereign_core/consumers.py`, `notifications.py`, `workflows/*.json` |
| Dashboard | `dashboard/streamlit_command_center.py` |

## Skills (level-1 catalog)
- **DarjaDialectParserSkill**: Darja / Arabizi / French message → intent, market (EU/TN), project code.
- **PythonASTArchitectureAuditorSkill**: static AST audit (complexity, secrets, SQL injection, eval) + plagiarism fingerprint.
- **JobMarketSkillGapAnalyzerSkill**: imports → market skills; coverage / gap against demand.
- **W3CVerifiableCredentialMinterSkill**: W3C VC + salted SHA-256 commitment, anchored on-chain.

## Non-negotiable rules
1. **Never execute student code.** Analyse it statically with `ast` only.
2. **Nothing personal on-chain.** Only the commitment, university, thread id and public score/threshold.
3. **n8n only at the boundaries** (scheduled open-data sync, Telegram in, alerts out). gRPC ingestion,
   agent reasoning, MCP calls and Web3 signing stay in Python.
4. The agent must call MCP **through the protocol** (`call_mcp`), never by importing the server's functions.
5. Secrets come from the environment (`.env`), never from code. The Anvil key in `.env.example` is a public test key.
6. Every behaviour change ships with a test in `tests/`.

## Commands
```bash
python -m pytest -q                                   # 61 tests on SQLite; the 12 blockchain tests need Anvil (PATH or ANVIL_BIN)
POSTGRES_HOST=localhost python -m pytest -q           # same suite on PostgreSQL (uses PostgresSaver)
python manage.py migrate && python manage.py deploy_contract && python manage.py seed_demo
python -m grpc_tools.protoc -I./protos --python_out=./grpc_service --grpc_python_out=./grpc_service ./protos/tunisovereign.proto
SOLC_BIN=solc python contracts/compile_contract.py    # only after editing the .sol file
```
