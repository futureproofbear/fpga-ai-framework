---
name: "Harness: Next"
description: Resume from the checkpoint and run the next stage of the FPGA stage graph
category: Workflow
tags: [workflow, harness, fpga]
---

Resume the design from its checkpoint and advance one stage. Follow `.claude/skills/harness-flow/SKILL.md`.

1. `python -m harness brief` — read it fully; it replaces chat history. Stop and ask if an open question blocks the
   next stage.
2. `python -m harness run --next --resume` (add `--quick` when the vendor tools are not installed on this machine).
3. On failure: read the violations, run `python -m harness repair <stage> --dry-run`, then
   `python -m harness repair <stage>` within the default budgets (`--max-iter 5 --budget-s 1800`).
4. If still failing, read `.harness/blocker.md`, fix only what the rule makes unambiguous, and record the rest
   with `python -m harness note question ... --owner ...`. Record each decision with `harness note decision`.
5. Report: stage reached, gates run with their result, violations left, decisions and questions recorded.
6. After a successful repair or hand fix that taught something reusable, offer `/harness:lesson`.
