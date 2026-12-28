---
name: harness-flow
description: >-
  Drive an FPGA application repo through its stage graph (bind -> lint -> synth -> impl -> timing -> bitstream ->
  release) with the vendored harness runtime: resume from the checkpoint instead of chat history, run the next
  stage, read structured violations, repair mechanically within budgets, write a blocker when stuck, and propose a
  sanitised lesson afterwards. Use at the start of every session in an application repo that has stages.toml,
  and whenever asked to build, check constraints, gate timing, or "carry on". Triggers: "harness", "next stage",
  "resume", "where were we", "run the gates", "repair", "stages.toml".
---

# harness-flow

The checkpoint (`.harness/checkpoint.json`) is the memory of the design, not the conversation. Read it first, act
on what it says, and record decisions in it.

Setup (once per application repo): `templates/stages.toml`, `templates/banks.toml`, `templates/ports.txt`,
`templates/timing.toml` and `templates/waivers.toml` copied and adapted (see the framework README, "Executable
checks"). Environment: `PYTHONPATH=.framework`, `HARNESS_VAR_FW=.framework`, `HARNESS_VAR_OEM=amd_vivado` (or
`microchip_libero`).

## Step 1 — resume

```bash
python -m harness brief
```
It prints the stage reached, failing gates with their top violations, open questions and recent decisions. Do not
reconstruct state from chat history or memory; if the brief and your recollection disagree, the brief wins.
Answer or escalate the open questions before running anything they block.

## Step 2 — run the next stage

```bash
python -m harness run --next --resume          # add --quick where Vivado/Libero/Verilator are not installed
```
`--resume` skips stages that passed with unchanged inputs; a stage whose inputs changed is `stale` and runs again.
A passing tool gate with an info `tool.absent` is not a pass of the stage: the evidence gates (log scan, timing
report, artifact age) still need real outputs.

## Step 3 — on a failing stage

1. Read `.harness/violations/<stage>.<gate>.json` (or the brief). Each violation has an id, a location
   (file:line, port, pin) and a `rule_source`/criterion naming the rule in `rules/` that it enforces.
2. Mechanical fixes first, within budgets:
   ```bash
   python -m harness repair <stage> --dry-run                       # see what it would apply
   python -m harness repair <stage> --max-iter 5 --budget-s 1800    # defaults; do not raise them on your own
   ```
   Only fixes marked `mechanical` with confidence >= 0.7 and a registered `[[fixer]]` are applied, each logged in
   `.harness/ops.jsonl`, and only inside the fix's `touches`.
3. If repair stops without green it writes `.harness/blocker.md`. Read it. Fix the rest by hand only where the
   rule is unambiguous (e.g. a typo'd pin); a judgement call (which I/O standard the board really needs, whether a
   timing path is a false path) is a question for the owner:
   ```bash
   python -m harness note question "Bank 64 is 1.8 V but led needs 3.3 V: move the pin or change the standard?" --stage bind --owner <owner>
   ```
4. Record each decision with what was rejected and why:
   ```bash
   python -m harness note decision "Pipelined the CIC output stage" --stage timing --rejected "floorplan pblock" --why "logic-bound path, 9 levels"
   ```
5. Re-run the stage (`python -m harness run <stage>`). A timing failure routes back to `impl` (`on_fail`).

Never weaken a gate to get green: no waiver for latches or multiple drivers, no `set_false_path` on a path that
must close, no raised threshold in `timing.toml` without an owner decision noted in the checkpoint.

## Step 4 — propose a lesson (after a successful repair or a hand fix)

If the failure taught something reusable, fill in `.framework/templates/lesson.md` (tier, home file, mechanism,
evidence, sanitised check) and follow `/harness:lesson`. It ends in a pull request on the framework for a person
to review. Never commit a lesson to the framework's default branch, and never promote one automatically.

See also: `.framework/harness/README.md` (commands and files), `.framework/checks/*.py` (what each checker
catches), `rules/generic/timing-closure-basics.md` (why gates require positive evidence).
