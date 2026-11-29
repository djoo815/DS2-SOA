---
name: PythonASTArchitectureAuditorSkill
description: Static AST audit of a student's Python sources (never executed) — complexity, hard-coded secrets, SQL injection, eval/exec, and a rename-proof fingerprint for plagiarism detection.
---
# PythonASTArchitectureAuditorSkill

**When to use:** `code_audit` node, on every submission and resubmission.

**Input:** `execute(files: {path: source}, reference_fingerprints: {project_code: [hashes]})`

**Output:** classes, functions, `avg_complexity`, `max_complexity`, `findings` (type, file, line, detail), `high_severity_count`, `fingerprint`, `max_similarity_pct`, `most_similar_project`, `syntax_errors`.

**High-severity findings**
- `HARDCODED_SECRET`: a variable named password / secret / api_key / token / private_key receives a literal string.
- `SQL_INJECTION`: `execute()` / `raw()` / `extra()` receives an f-string, a `+` / `%` concatenation or `.format()`.
- `DANGEROUS_EVAL`: a call to `eval()` or `exec()`.

**Complexity:** 1 + number of branches (if, loops, try/except, boolean operators, comprehensions, with, match).

**Plagiarism:** Jaccard similarity of hashed 3-grams of AST node types. Renaming variables does not change it; ≥ 80% is treated as plagiarism.

**When generating oral-defense questions:** target the function with the highest complexity and every finding (ask *why* the code is written that way and *how* the student would fix it).
