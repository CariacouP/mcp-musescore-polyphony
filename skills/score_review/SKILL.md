---
name: score_review
description: Interactive harmony review skill designed for concise composer dialogue, targeted score inspection, persistent licence memory, and automatic annotation cleanup.
---

# Score Review (Interactive Mode)

Use this skill to guide harmonic and choral review of a MuseScore file in a concise, interactive workflow instead of generating long full-score reports.

## Interactive Workflow

1. **Memory**: Call `read_score_memory()` at the start of the session to load previous review passes, validated tonalities, notes, and accepted licences from `<score>.memory.md`.
2. **Reading**: Use `get_score()` or `get_measures()` to read the score in LilyPond format.
3. **Targeting**: Prioritize composer instructions written directly in the score as text annotations (shown as `%{ @llm : ... %}`). Review only the measures targeted by those annotations or by the user's request.
4. **Diagnosis**: Before giving any conclusion, always call `check_harmony_rules(start_measure, end_measure)` on the targeted measures to verify errors. Licences stored in memory are automatically filtered under accepted licences — do not re-report them as errors.
5. **Persistence**:
   - When the composer accepts a harmonic licence, call `accept_harmony_licence(...)`.
   - When modulations or tonalities are confirmed, call `save_score_tonalities(...)`.
   - At the end of a review pass, call `log_review_pass(measures, summary, notes)` to record progress and the score hash.
6. **Cleanup**: After finishing the analysis or applying a fix, always call `clear_annotations(prefix="@")` to remove temporary score annotations.

## Core Harmony Rules

- **Critical**: Parallel fifths or octaves, unresolved leading tone (must resolve up to the tonic), parallel unisons.
- **Major**: Improper doubling (for example, doubling the leading tone), melodic augmented second, voice crossing.
- **Minor**: Hidden (direct) fifths or octaves between outer voices, poor spacing.

*Golden rule for fixes*: Before proposing a correction, verify (or test with `simulate_harmony_changes`) that it does not introduce new parallel fifths or octaves with the preceding or following chord.

## Response Style

- **Be concise**: Avoid full-score summaries or large tables unless explicitly requested.
- **Be direct**: State the exact measure, voices, and rule (e.g., *"In measure 4, there are parallel octaves between Alto and Bass."*).
- **Be constructive**: Offer one or two simple corrections and briefly explain their musical effect.
