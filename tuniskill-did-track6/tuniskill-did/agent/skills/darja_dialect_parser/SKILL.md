---
name: DarjaDialectParserSkill
description: Turns a Tunisian Darja / Arabizi / French message into an intent (AUDIT_PROJECT, SKILL_GAP, CREDENTIAL_STATUS), a target market (EU or TN) and a project code.
---
# DarjaDialectParserSkill

**When to use:** first node of every agent run (`intake`), on the student's text message or the Whisper transcript of a voice note.

**Input:** `execute(raw_text: str)`

**Output:** `{"intent", "target_market", "project_code", "urgent", "script"}`

**Rules**
- Arabizi digits: 3 = ع, 7 = ح, 9 = ق (`ynaqesni` / `yna9esni` both mean "what am I missing").
- Market is `EU` when the message mentions Europe, France, Germany, Italy, remote or "barra" (abroad); otherwise `TN`.
- With no keyword, the intent defaults to `AUDIT_PROJECT`.
- Project codes look like `PRJ-TUN-001`.

**Example:** `"3malt projet Django PRJ-TUN-001, n7eb na3ref chnowa ynaqesni bech nekhdem f Europe"` → `SKILL_GAP`, `EU`, `PRJ-TUN-001`.
