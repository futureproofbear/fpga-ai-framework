# templates

Boilerplate build scripts, IP wrappers, and testbench harness skeletons, added here once they've
proven out on a real project (not authored speculatively ahead of need).

Harness files to copy into an application repo (see the README, "Executable checks"):

| File | Copy to | What |
|---|---|---|
| `stages.toml` | `stages.toml` | stage graph bind -> lint -> synth -> impl -> timing -> bitstream -> release |
| `banks.toml`, `pins.csv` | `board/` | the board's bank table: pin -> bank, bank type, VCCO, P/N pairs |
| `ports.txt` | `board/` | top-level port list, clock ports marked |
| `timing.toml` | `board/` | timing gate thresholds |
| `waivers.toml` | `board/` | reasoned log-scan waivers |
| `lesson.md` | PR body | a lesson proposed back to this framework after a repair |
