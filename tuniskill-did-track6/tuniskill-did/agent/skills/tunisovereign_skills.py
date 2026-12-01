"""
Modular Agent Skills for TuniSkill-DID (Track 6). Each skill is a small, pure, unit-tested class;
its SKILL.md (agent/skills/<skill_name>/SKILL.md) tells the agent when and how to use it.

  1. DarjaDialectParserSkill            Darja / Arabizi / French message -> structured intent
  2. PythonASTArchitectureAuditorSkill  static AST audit: complexity, secrets, SQL injection, eval, plagiarism fingerprint
  3. JobMarketSkillGapAnalyzerSkill     skills detected in the code + gap vs. job-market demand
  4. W3CVerifiableCredentialMinterSkill W3C VC + salted SHA-256 commitment, anchored through an injected function
"""
import ast
import hashlib
import re
import secrets
from datetime import datetime, timezone


class BaseAgentSkill:
    skill_name = "BaseAgentSkill"

    def execute(self, *args, **kwargs) -> dict:
        raise NotImplementedError


# ---------------------------------------------------------------------------------------------
class DarjaDialectParserSkill(BaseAgentSkill):
    """Rule-based parser for Tunisian Darja (Arabic script, Arabizi with digits 3/7/9, French mix)."""

    skill_name = "DarjaDialectParserSkill"
    INTENT_KEYWORDS = {
        "SKILL_GAP": ["ynaqesni", "yna9esni", "na9es", "naqes", "manque", "gap", "ينقصني", "ناقص"],
        "CREDENTIAL_STATUS": ["chahada", "cha7ada", "certificat", "diplome", "diplôme", "شهادة"],
        "AUDIT_PROJECT": ["chouf", "thabet", "verifi", "vérifi", "audit", "projet", "projet mte3i", "شوف", "مشروع"],
    }
    EU_KEYWORDS = ["europe", "europa", "orouba", "fransa", "france", "almania", "allemagne", "germany",
                   "italie", "remote", "barra", "أوروبا", "برا"]
    URGENT_KEYWORDS = ["urgent", "fissa3", "taw", "deadline", "ghodwa", "توا"]
    PROJECT_CODE = re.compile(r"\b[A-Z]{3}-[A-Z]{3}-\d{3}\b")

    def execute(self, raw_text: str) -> dict:
        text = raw_text.lower()
        intent = "AUDIT_PROJECT"  # default: a submission message asks for an audit
        for name, words in self.INTENT_KEYWORDS.items():
            if any(w in text for w in words):
                intent = name
                break
        code = self.PROJECT_CODE.search(raw_text.upper())
        has_arabic = bool(re.search(r"[؀-ۿ]", raw_text))
        has_arabizi = bool(re.search(r"[a-z]+[379][a-z]*", text))
        return {
            "skill": self.skill_name,
            "intent": intent,
            "target_market": "EU" if any(w in text for w in self.EU_KEYWORDS) else "TN",
            "project_code": code.group(0) if code else "",
            "urgent": any(w in text for w in self.URGENT_KEYWORDS),
            "script": "arabic" if has_arabic else ("arabizi" if has_arabizi else "latin"),
        }


# ---------------------------------------------------------------------------------------------
class PythonASTArchitectureAuditorSkill(BaseAgentSkill):
    """Static audit of Python sources with the `ast` module (the student's code is never executed)."""

    skill_name = "PythonASTArchitectureAuditorSkill"
    SECRET_NAME = re.compile(r"(password|passwd|secret|api_key|apikey|token|private_key)", re.I)
    BRANCH_NODES = (ast.If, ast.For, ast.While, ast.Try, ast.ExceptHandler, ast.BoolOp, ast.IfExp,
                    ast.comprehension, ast.With, ast.AsyncFor, ast.AsyncWith, ast.Match)
    SQL_METHODS = {"execute", "executemany", "raw", "extra"}

    def execute(self, files: dict, reference_fingerprints=None) -> dict:
        """`files`: {path: source}. `reference_fingerprints`: {project_code: [hashes]} of other submissions."""
        findings, complexities, fingerprint = [], [], set()
        n_functions = n_classes = 0
        syntax_errors = []
        for path, source in sorted(files.items()):
            try:
                tree = ast.parse(source)
            except SyntaxError as exc:
                syntax_errors.append(f"{path}:{exc.lineno}")
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    n_classes += 1
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    n_functions += 1
                    complexities.append(1 + sum(isinstance(n, self.BRANCH_NODES) for n in ast.walk(node)))
                    fingerprint |= self._fingerprint(node)
                findings += self._check_node(node, path)

        max_similarity, most_similar = 0.0, ""
        for code, ref in (reference_fingerprints or {}).items():
            ref = set(ref)
            if fingerprint and ref:
                sim = 100.0 * len(fingerprint & ref) / len(fingerprint | ref)
                if sim > max_similarity:
                    max_similarity, most_similar = sim, code
        return {
            "skill": self.skill_name,
            "files_analyzed": len(files) - len(syntax_errors),
            "syntax_errors": syntax_errors,
            "classes": n_classes,
            "functions": n_functions,
            "avg_complexity": round(sum(complexities) / len(complexities), 2) if complexities else 0.0,
            "max_complexity": max(complexities, default=0),
            "findings": findings,
            "high_severity_count": len(findings),
            "fingerprint": sorted(fingerprint),
            "max_similarity_pct": round(max_similarity, 2),
            "most_similar_project": most_similar,
        }

    def _check_node(self, node, path):
        found = []
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            value = node.value.value
            for target in node.targets:
                name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")
                if isinstance(value, str) and value and self.SECRET_NAME.search(name or ""):
                    found.append({"type": "HARDCODED_SECRET", "file": path, "line": node.lineno,
                                  "detail": f"'{name}' is assigned a literal string"})
        if isinstance(node, ast.Call):
            func_name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if func_name in self.SQL_METHODS and node.args and self._is_dynamic_string(node.args[0]):
                found.append({"type": "SQL_INJECTION", "file": path, "line": node.lineno,
                              "detail": f"{func_name}() receives a dynamically built SQL string"})
            if func_name in {"eval", "exec"} and isinstance(node.func, ast.Name):
                found.append({"type": "DANGEROUS_EVAL", "file": path, "line": node.lineno,
                              "detail": f"{func_name}() executes arbitrary code"})
        return found

    @staticmethod
    def _is_dynamic_string(arg):
        if isinstance(arg, ast.JoinedStr):  # f"... {x}"
            return True
        if isinstance(arg, ast.BinOp) and isinstance(arg.op, (ast.Add, ast.Mod)):  # "..." + x / "..." % x
            return True
        return isinstance(arg, ast.Call) and getattr(arg.func, "attr", "") == "format"

    @staticmethod
    def _fingerprint(func_node):
        """Hashed 3-grams of AST node types: renaming variables does not change it."""
        kinds = [type(n).__name__ for n in ast.walk(func_node)]
        return {hashlib.md5("|".join(kinds[i:i + 3]).encode()).hexdigest()[:12] for i in range(len(kinds) - 2)}


# ---------------------------------------------------------------------------------------------
class JobMarketSkillGapAnalyzerSkill(BaseAgentSkill):
    """Maps the libraries a project imports to market skills, then measures the gap with market demand."""

    skill_name = "JobMarketSkillGapAnalyzerSkill"
    IMPORT_TO_SKILL = {
        "django": "Django", "rest_framework": "REST APIs", "strawberry": "GraphQL", "graphene": "GraphQL",
        "grpc": "gRPC", "channels": "WebSockets", "sklearn": "Machine Learning", "torch": "Deep Learning",
        "pandas": "Data Analysis", "numpy": "Data Analysis", "langgraph": "AI Agents", "langchain": "AI Agents",
        "mcp": "AI Agents", "web3": "Blockchain", "pytest": "Automated Testing", "unittest": "Automated Testing",
        "docker": "Docker", "celery": "Task Queues", "fastapi": "REST APIs", "flask": "REST APIs",
        "sqlalchemy": "SQL", "psycopg": "SQL", "psycopg2": "SQL", "streamlit": "Data Visualization",
        "plotly": "Data Visualization", "redis": "Caching",
    }

    def execute(self, files: dict) -> dict:
        skills = set()
        for source in files.values():
            try:
                tree = ast.parse(source)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    roots = [node.module.split(".")[0]]
                else:
                    continue
                skills |= {self.IMPORT_TO_SKILL[r] for r in roots if r in self.IMPORT_TO_SKILL}
        return {"skill": self.skill_name, "detected_skills": sorted(skills)}

    @staticmethod
    def compute_gap(student_skills, market_demand: dict) -> dict:
        """`market_demand`: {skill: demand_score 0..1}. Coverage = demand covered by the student's skills."""
        total = sum(market_demand.values())
        matched = sorted(s for s in market_demand if s in set(student_skills))
        missing = sorted((s for s in market_demand if s not in set(student_skills)),
                         key=lambda s: -market_demand[s])
        covered = sum(market_demand[s] for s in matched)
        return {
            "matched_skills": matched,
            "missing_skills": missing,
            "coverage_score": round(covered / total, 4) if total else 0.0,
        }


# ---------------------------------------------------------------------------------------------
class W3CVerifiableCredentialMinterSkill(BaseAgentSkill):
    """
    Builds a W3C Verifiable Credential and a salted SHA-256 commitment
        C = SHA256(subject_did | skill | level | score | threshold | salt)
    Only C (plus the public threshold/score) goes on-chain; identity stays off-chain.
    """

    skill_name = "W3CVerifiableCredentialMinterSkill"

    @staticmethod
    def commitment(subject_did, skill, level, score, threshold, salt) -> str:
        witness = f"{subject_did}|{skill}|{level}|{int(score)}|{int(threshold)}|{salt}"
        return "0x" + hashlib.sha256(witness.encode()).hexdigest()

    def execute(self, *, subject_did, issuer_did, university, skill, level, score, threshold, thread_id, anchor_fn):
        """`anchor_fn(commitment, university, thread_id, score, threshold) -> receipt dict` (Web3.py client)."""
        if int(score) < int(threshold):
            raise ValueError(f"score {int(score)} < threshold {int(threshold)}: no credential can be minted")
        salt = secrets.token_hex(16)
        commitment = self.commitment(subject_did, skill, level, score, threshold, salt)
        receipt = anchor_fn(commitment, university, thread_id, int(score), int(threshold))
        credential = {
            "@context": ["https://www.w3.org/2018/credentials/v1"],
            "type": ["VerifiableCredential", "TuniSkillCompetencyCredential"],
            "issuer": issuer_did,
            "issuanceDate": datetime.now(timezone.utc).isoformat(),
            "credentialSubject": {
                "id": subject_did, "skill": skill, "level": level,
                "score": int(score), "threshold": int(threshold), "university": university,
            },
            "proof": {
                "type": "TuniSovereignLedgerAnchor2026",
                "commitmentHash": commitment, "salt": salt,
                "txHash": receipt["tx_hash"], "blockNumber": receipt["block_number"],
                "network": receipt["network"],
            },
        }
        return {"skill": self.skill_name, "credential": credential, "commitment": commitment, "receipt": receipt}

    def recompute_commitment(self, credential: dict) -> str:
        subject, proof = credential["credentialSubject"], credential["proof"]
        return self.commitment(subject["id"], subject["skill"], subject["level"],
                               subject["score"], subject["threshold"], proof["salt"])
