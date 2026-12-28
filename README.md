# fpga-ai-framework

A version-controlled, three-tier Claude Code framework for FPGA/SoC development, meant to be
included as a **git submodule** (conventionally at `.framework/`) inside individual application
repositories rather than copy-pasted into each one.

## Why a separate repo

An application repo (RTL, testbenches, board constraints, project-specific docs) and the
methodology/toolchain knowledge that any FPGA project on the same vendor/chip can reuse are
different lifecycles. Keeping the latter in its own repo means:

- **Zero leakage** — an application's `.xdc`/`.pdc` constraints, proprietary RTL, and project specs
  never end up in here, and this framework's content never ends up baked into an application's own
  git history.
- **Bi-directional evolution** — a lesson learned while debugging one application (a Vivado
  timing-closure gotcha, a PolarFire SoC errata workaround) gets committed inside `.framework/` from
  within the application repo and pushed upstream to this repo directly, so the next application
  (on the same vendor/chip) starts with that knowledge already loaded.

## Three tiers

```
.claude/agents/    generic + OEM-specific subagent personas
.claude/skills/    generic + OEM-specific task-scoped procedural skills (SKILL.md)
rules/generic/     Tier 1 -- vendor-agnostic FPGA/SoC engineering methodology
rules/oem/         Tier 2 -- one folder per vendor toolchain (amd_vivado, microchip_libero, ...)
rules/target/      Tier 3 -- one folder per vendor, one sub-folder per chip FAMILY (not board)
templates/         boilerplate build scripts / IP wrappers / TB harnesses, added as they prove out
```

- **Tier 1 (`rules/generic/`, vendor-agnostic `.claude/agents`+`.claude/skills`)** — true for any
  FPGA/SoC project regardless of vendor: reference-first verification, HLS-output distrust,
  value-level verification, kernel-isolation testing, hardware-aware architectural critique.
- **Tier 2 (`rules/oem/<vendor>_<toolchain>/`, OEM-specific agents/skills)** — true for any project
  on that vendor's toolchain, not tied to one exact chip: Vivado / Vitis HLS / Vivado Hardware
  Manager mechanics for AMD-Xilinx; Libero SoC / SmartHLS / SmartDebug / FlashPro6 mechanics for
  Microchip.
- **Tier 3 (`rules/target/<vendor>/<chip_family>/`)** — true only for one chip family/die
  revision, not the toolchain in general and not any one board: Kintex UltraScale's GTH-only
  transceiver architecture, MPFS250T_ES engineering-sample silicon errata.

A board (a specific PCB with a specific set of connectors, clock generators, and populated part)
is deliberately **not** a tier here — board-specific pinouts/bring-up facts belong in the
*application* repo, since a board isn't reusable across projects the way a chip family or a
toolchain is.

## What's in it today

**Design side** (write it right the first time):
- `rules/generic/hdl-style.md` — synthesis/simulation agreement, reset discipline, state machines,
  parameterization, handshake contracts.
- `rules/generic/cdc-guidelines.md` — the four crossing types and the correct structure for each;
  why a timing PASS is not a CDC proof.
- `rules/generic/timing-closure-basics.md` — the build gate, how gates fail silently, reading a
  failing path before changing anything.
- `.claude/agents/generic-rtl-architect.md`, `.claude/agents/generic-tb-specialist.md` — the
  authoring personas.
- `.claude/skills/cdc-checker/` — the CDC audit workflow.
- `rules/generic/fs4-fast-iq.md` — at an IF of exactly fs/4 the down-converter needs no multiplier
  AND the filter's imaginary path collapses to a shift. The second saving is the one routinely
  missed; finding it cut one real design from 172 to 44 DSP, bit-exact.

**Verification / debug side** (find out what actually happened):
- `rules/generic/{reference-first-verification,value-level-verification,hls-output-distrust,
  kernel-isolation-testing}.md` and their paired skills.
- `rules/generic/measurement-validity.md` — a measurement must be able to FAIL before you may
  believe it passed: dead parameter knobs, designs optimised away, comparison against the wrong
  reference, saturated metrics that read as perfect results.
- `.claude/agents/{architectural-critic,fpga-ref-verifier,ingestion-triage,synthesis-repair,
  doc-accuracy}.md`.

**OEM tier** — `rules/oem/amd_vivado/` + `.claude/agents/vivado-*` + `.claude/skills/{vivado-*,
vitis-hls-kernel-authoring}/`; `rules/oem/microchip_libero/` + `.claude/agents/{libero-build,
microchip-*}` + `.claude/skills/{smarthls-kernel-authoring,smartdebug-active-probe,
microchip-iso-test-harness,flashpro6-jtag-recovery}/`.

**Chip-family tier** — `rules/target/amd/kintex_ultrascale/`,
`rules/target/microchip/polarfire_mpfs250t/`.

**Maintenance** — `.claude/agents/framework-curator.md` sweeps a consuming project for reusable
findings that weren't captured in the moment, classifies them against the tier rules below, and
writes the accepted ones in.

**Project workflow** — the `openspec-*` skills and `/opsx:*` commands (generic spec-driven change
management; requires the separate `openspec` CLI).

## Executable checks and the stage graph (harness)

The rules above are also enforced by code, so an agent (or CI) can grade a build instead of trusting it:

```
harness/          vendored runtime (v0.1.0, byte-identical across frameworks; never edit here)
checks/           checkers that emit harness violations (standard library only, Python 3.11+)
  constraints.py  XDC / Libero PDC / SDC against the board's bank table: duplicate pins, I/O standard vs bank
                  VCCO and bank type, differential standards off a P/N pair, unplaced or unstandardised ports,
                  undeclared clocks, empty constraints
  timing.py       Vivado report_timing_summary and Libero SmartTime max/min reports: WNS/TNS/WHS/THS against
                  thresholds, missing/stale/unparsable report = failure, unclocked and unconstrained endpoints
  logscan.py      tool logs classified by tiered rules tables (latches, multiple drivers, loops, missing
                  $readmem files, undeclared clocks, unclassified critical warnings), with reasoned waivers
  artifact.py     bitstream exists and is not older than the timing report that grades it
  tool_gate.py    runs Vivado/Libero/Verilator when installed; skips cleanly when not
  fixers.py       mechanical fixers for `harness repair`
rules/**/*.toml   the facts the checkers use, in their tier: generic I/O standards and log rules,
                  oem/<toolchain> log rules, target/<family> bank types
templates/        stages.toml (bind -> lint -> synth -> impl -> timing -> bitstream -> release), banks.toml,
                  pins.csv, ports.txt, timing.toml, waivers.toml, lesson.md
regress/cases/    regression cases with synthetic fixtures; each `origin` names the rule file it defends
```

In an application repo (framework at `.framework/`): copy the templates into place (`stages.toml` at the root,
the rest under `board/`), set `PYTHONPATH=.framework HARNESS_VAR_FW=.framework HARNESS_VAR_OEM=amd_vivado` (or
`microchip_libero`), then:

```bash
python -m harness brief                  # session start: resume from .harness/checkpoint.json, not chat history
python -m harness run --next --resume    # next stage whose inputs changed or that has not passed (--quick: no tools)
python -m harness repair bind            # bounded mechanical repair, writes .harness/blocker.md when stuck
```

The `harness-flow` skill and the `/harness:next` and `/harness:lesson` commands drive this loop. A lesson learned
in a repair is proposed back to this repo as a pull request (`templates/lesson.md`), never promoted automatically.
In this repo: `python -m pytest -q` and `python -m harness regress` (also run by GitHub Actions).

## Using this in an application repo

```bash
git submodule add <this-repo-url> .framework
```

Then in the application's own `CLAUDE.md`, declare the hardware target and pull in exactly the
rule files that apply — see the template in an application repo's own root `CLAUDE.md` for the
`@.framework/rules/...` include pattern. Symlink the specific agent/skill folders you need from
`.framework/.claude/{agents,skills}/` into the application's own `.claude/{agents,skills}/` so
Claude Code's local skill/agent discovery picks them up.

## Evolving this framework

Work happens in the application repo. When something reusable is learned (not a project-specific
detail), extract it into the right `rules/` tier or add/update a skill inside `.framework/`, then:

```bash
cd .framework
git add -A
git commit -m "..."
git push origin main
```

The application repo's own commit only ever updates the submodule pointer — the knowledge itself
lives here, once, for every application that pulls this framework in next.
