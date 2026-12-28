---
name: "Harness: Lesson"
description: Propose a sanitised, tier-classified lesson to the framework as a pull request for human review
category: Workflow
tags: [workflow, harness, knowledge]
---

Propose one lesson learned in this application repo to the framework (`.framework/`). The result is a pull request
that a person reviews; nothing is promoted automatically and nothing is pushed to the framework's default branch.

1. **Candidate.** Take it from the last successful `harness repair` (`.harness/ops.jsonl`, the `tried` list of the
   repair output) or a hand fix recorded with `harness note decision`. It must trace to a real violation and a
   real fix; do not invent findings.
2. **Classify** with `.framework/CLAUDE.md` ("Contribution discipline") and
   `.claude/agents/framework-curator.md` Step 2: generic, oem/<vendor>_<toolchain>, or target/<vendor>/<family>
   — the narrowest tier that is still true. Board- or project-specific: stop, it stays in the application repo.
3. **Find its home.** Grep `.framework/rules/` and `.framework/.claude/skills/` for the topic; update an existing
   file rather than adding a near-duplicate. If a checker or data file should catch it next time (a new log rule,
   an I/O standard, a timing threshold default), include that change and a synthetic regression case under
   `.framework/regress/cases/<id>/` with `origin` naming the rule file.
4. **Fill in** `.framework/templates/lesson.md` and put it in the PR body (or as `lessons/<date>-<slug>.md` if
   the change is large). Sanitise: no project, customer, board, net or pin names; paraphrase vendor documents.
5. **Check:** `cd .framework && python -m pytest -q && python -m harness regress`, and
   `python -m harness boundary --design .framework --terms <terms file outside the framework tree>`.
6. **Branch and PR** inside `.framework/`: `git switch -c lesson/<slug>`, commit, push the branch, open a draft
   PR. Hand the PR link to the user for review. Do not merge it.
