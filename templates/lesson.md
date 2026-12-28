<!-- Lesson proposal for fpga-ai-framework. One finding per file. Proposed after a successful `harness repair` (or a
     fix made by hand) by the harness-flow skill / `/harness:lesson`; it reaches the framework only as a pull request
     that a person reviews. Nothing is promoted automatically. Delete these comments when filling it in. -->

# Lesson: <what to do, in one line>

- **Tier:** generic | oem/<vendor>_<toolchain> | target/<vendor>/<family>
  <!-- the NARROWEST tier that is still true (CLAUDE.md "Contribution discipline"). True only for this board or
       this project's architecture? Then it is not framework material: keep it in the application repo. -->
- **Home:** rules/<tier>/<existing file>.md, section "<...>"  <!-- update, don't duplicate; grep first -->
- **Check:** <data file or checker that changes, e.g. rules/oem/amd_vivado/log_rules.toml rule log.xyz; or none>
- **Regression case:** regress/cases/<id>/ (synthetic fixture) <!-- or "none, because ..." -->

## What to do

<one short paragraph: the rule as it should read in the tier file>

## Mechanism

<why the tool or silicon behaves this way; a rule earns its place by the mechanism, not the symptom>

## Evidence

- Violation before: `<id>`: <message, sanitised>
- Fix: <what changed; harness repair round / `.harness/ops.jsonl` op_id, or "by hand">
- After: <gate result>; tool and version: <e.g. Vivado 2023.2>
- How sure: measured | observed | reference  <!-- reference = vendor document, cite it -->

## Sanitised

- [ ] No project, product, customer or instrument names; no board names, net names, pin numbers or bank VCCOs
      of the application board; no figures derived from confidential documents (paraphrase, never quote).
- [ ] `python -m harness boundary --design .framework --terms <terms file kept OUTSIDE the framework tree>`
      reports no hits.
