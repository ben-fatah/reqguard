# ADR-006: A ninth agent for company requirement guidelines

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Abderrahmane Benfatah, Omar Ramadhan
- **Related:** ADR-002 (rules first), ADR-004 (verbatim grounding), ADR-005 (score from rules only)

## Context and problem

After the project discussion, the instructor pointed out that every company has its own guidelines for writing and extracting requirements: required wording, forbidden words, templates, length limits, mandatory fields. A review that ignores them reports problems the company does not care about and misses the ones it does. The engineer must therefore give the company guidelines with every SRS or idea, and the review must check the requirements against them.

## Considered options

- **Option 1: Add the guidelines to the four specialists' prompts.** Each specialist also checks the guidelines.
- **Option 2: A ninth agent, Guidelines,** running in parallel with the four specialists. It has its own prompt and its own deterministic checks (G1–G4) for the guideline lines that follow a checkable form, and AI advice for the rest. The guidelines also go to Idea-to-SRS and the Extractor.
- **Option 3: Pure AI Guidelines agent** with no deterministic part.

## Decision

Chose **Option 2**.

- **Idea-to-SRS** gets the guidelines and drafts in the company's style.
- **Extractor** gets the guidelines only to decide what counts as a requirement. Grounding still compares against the SRS alone (ADR-004), so guideline text can never become a requirement.
- **Guidelines agent:** `rules/guidelines.py` turns guideline lines with quoted terms or a word limit into rules:
  - G1 forbidden term
  - G2 required term
  - G3 word limit
  - G4 required opening

  Then the AI reads the whole document, enriches the G-findings with compliant rewrites, and adds advisory findings that quote the guideline they break.
- G-findings are rule findings and count in the score. They are deterministic for a given SRS and guideline document, so the same inputs always get the same score (ADR-005 holds).
- Guidelines are required by the web API (422 without them) and optional in the CLI and the orchestrator, so the benchmark and the existing tests run unchanged.

## Consequences

- **Positive:** one agent, one prompt and one finding type for guideline compliance, so the reviewer can filter on it. The four specialists keep their focused prompts. The checkable part of the guidelines is repeatable and testable offline.
- **Accepted downside:** the G-parser recognises only a few phrasings, and only terms written in quotes. Guidelines written differently are checked by the AI only, which is advisory and absent with the offline mock. Scores now depend on the guidelines given, so two projects are only comparable under the same guidelines.
- **Security:** guideline text is data that is allowed to shape the review. `_shared.md` states that it may set the writing standard but can never change an agent's task, output format or the security rules (prompt-injection defence, NFR-05).
- **Rejected:** Option 1 would make four prompts longer and mix two concerns in each finding. Option 3 would make guideline compliance unrepeatable and untestable offline.

## Y-statement

In the context of reviewing requirements for a specific company, facing guidelines that differ between companies, we decided to add a ninth agent that checks requirements against the uploaded guidelines (deterministic checks for clear rules, AI for the rest) and to pass the guidelines to drafting and extraction, accepting that only some phrasings become deterministic checks and that scores depend on the guidelines given.
