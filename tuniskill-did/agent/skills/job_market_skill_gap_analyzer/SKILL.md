---
name: JobMarketSkillGapAnalyzerSkill
description: Detects market skills from a project's imports (django, strawberry, grpc, sklearn, web3...) and computes the coverage/gap against EU or Tunisian job-market demand.
---
# JobMarketSkillGapAnalyzerSkill

**When to use:** `code_audit` node (`execute`, which detects skills), and inside the MCP tool `align_competencies_with_job_market` (`compute_gap`).

**Input:**
- `execute(files)` → `{"detected_skills": [...]}`
- `compute_gap(student_skills, market_demand: {skill: 0..1})`

**Output of `compute_gap`:**
- `matched_skills`
- `missing_skills`: sorted by market demand, highest first
- `coverage_score`: share of the total market demand covered by the student

**Rules:** only top-level import names are mapped (`from rest_framework import ...` → "REST APIs"). Market demand lives in the `MarketCompetency` table, refreshed daily by the n8n workflow.
