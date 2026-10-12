# AMD/Xilinx Vivado toolchain gotchas (UltraScale/UltraScale+ family)

Hard-won Vivado TOOLCHAIN peculiarities that generalize across the UltraScale/UltraScale+ family
(any part) using this toolchain. Excludes anything specific to one exact chip family's architecture
— that belongs in `rules/target/amd/<family>/`. If a symptom looks impossible, check here before
assuming RTL/firmware is wrong.

## Bitstream vs. timing

- **`write_bitstream` does NOT refuse a timing-failing design by default.** Unlike a toolchain that
  blocks export outright, Vivado will happily write a bitstream with negative WNS/WHS unless the
  build script itself parses `report_timing_summary` and gates on it. "write_bitstream completed" is
  not evidence of a correct design. See `.claude/agents/vivado-build.md` for the full gate.
- A clean timing report does not imply a clean design: also check `report_drc` — unplaced/unrouted
  logic or an unconstrained clock can coexist with a timing summary that has nothing to report
  (because it never saw those paths at all).

## Constraints ordering and CDC

- A constraint (physical or timing) added to the project after the implementation run it was meant
  to affect does not retroactively apply — re-run implementation.
- A domain-crossing path with no `set_false_path`/`set_max_delay -datapath_only` is, by Vivado's
  default treatment, evaluated as if it needed to close synchronously — this can produce either a
  spurious failure on a path that never needed to be timed together, or (if it happens to have
  enough margin) a silent PASS on a crossing that has no real synchronizer at all. Timing MET only
  proves the constrained paths closed; it is not a CDC-correctness proof.

## IP / synthesis caching

- An XCI-managed IP, or a source file swapped outside Vivado's own change tracking, can be reused
  across `launch_runs` without re-synthesizing. If an edit doesn't seem to reach the netlist,
  `reset_run` the affected run rather than assuming synthesis is broken.
- Out-of-context (OOC) IP synthesis runs independently of the top-level run — an OOC IP's own
  synthesis settings/constraints can silently diverge from what the top-level expects it to be if
  the IP is regenerated with different parameters and the OOC run isn't re-triggered.
- **A block design's cells are OOC too — the top-level synthesis report is near-empty.** With the
  default OOC-per-IP setting, every BD cell (including RTL module references) is a black box during
  `synth_1`, so `report_utilization` on the top-level synthesis reads 0 LUT / 0 BRAM / 0 DSP for a
  design that is in fact large. Real utilization and timing first appear after `opt_design` in
  `impl_1`. A constraint file that names cells inside those cells must be implementation-only
  (`USED_IN_SYNTHESIS false`), since the cells do not exist at top-level synthesis.

## Licensing: node-locked FLEXid (USB dongle) on Windows

- **FlexNet reads a FLEXid 9 dongle through `C:\Windows\System32\haspsrm_win64.dll`, not through
  the Sentinel driver alone.** With the Sentinel runtime installed and the key enumerated and lit
  (`aksusb` bound, `hasplms` running, the key visible to the Sentinel service), a missing
  `haspsrm_win64.dll` makes FlexNet silently report no FLEXid: `lmutil lmhostid -flexid` prints
  `""` and every checkout fails `-9,57` "Invalid host" — Vivado reports `[Common 17-345] A valid
  license was not found`. Every FlexNet client on the machine (other vendors' tools included) fails
  the same way, which points away from Vivado's own settings. Diagnosis that found it: a Process
  Monitor trace of `lmhostid -flexid` shows `CreateFile ...\System32\haspsrm_win64.dll NAME NOT
  FOUND`. Verified 2026-10 on Vivado 2023.2 (FlexNet 11.17 `lmutil`), Windows 11 25H2, Sentinel
  Runtime 10.33 (`aksusb` 8.3): copying a Flexera-signed `haspsrm_win64.dll` (Sentinel LDK 7.50)
  into System32 made `lmhostid -flexid` return the dongle's ID and `synth_design` check out.
- **The dongle's FLEXid is its Sentinel HASP ID in hex.** The Sentinel admin service
  (`http://localhost:1947`, data at `/_int_/tab_dev.html`) lists a FLEXid 9 key as a "Sentinel HL
  Pro" with a decimal HASP ID; that ID in hex is the `FLEXID=9-xxxxxxxx` in the licence file. That
  proves the hardware and driver are fine before anyone reinstalls drivers.
- **Vivado's bundled `ids_lite/ISE/bin/nt64/FLEXId_Dongle_Driver_Installer.exe` (2019) does not
  supply `haspsrm_win64.dll`** (its payload has the older `haspds_windows.dll`, a Sentinel runtime
  and WibuKey drivers) and can finish "successfully" without installing anything when a newer
  Sentinel runtime is present. The DLL comes from Flexera's `FLEXID9_Windows_*_x64` package, which
  Flexera distributes through software vendors (ask AMD licensing, or copy it from a machine where
  `lmhostid -flexid` works). Do not uninstall the Sentinel runtime to "fix" this: it removes
  `aksusb.sys` and the key goes dark.
- **`install_drivers.cmd` (cable drivers) reports "Must have admin privileges" when the real failure
  is that it cannot find its own helper `.exe`.** It `cd`s into its subfolders and calls bare names
  like `check_windrvr6.exe`, which `cmd` will not resolve from the current directory when the
  environment sets `NoDefaultCurrentDirectoryInExePath` (some agent/automation shells do). Clear
  that variable for the call.

## Debug cores (ILA/VIO)

- Inserting `mark_debug`/an ILA/VIO requires a full re-synthesis + re-implementation — it is not a
  post-bitstream, read-only operation. The resulting `.ltx` probes file is tied to that ONE
  implementation run; pairing it with a `.bit` from a different run gives plausible-looking garbage.
  See `.claude/skills/vivado-ila-vio-probe/`.
- Debug cores consume fabric resources and can perturb timing (or, rarely, whether a race condition
  reproduces at all) — note explicitly if a symptom changes once debug cores are added.

## JTAG / Hardware Manager

- Only one `hw_server`/Hardware Manager session (or `vivado_lab`) can own a given JTAG cable/target
  at a time; a held cable commonly surfaces as "unable to open target" rather than a clear
  "already in use." See `.claude/skills/vivado-jtag-recovery/`.

## Batch-mode / Tcl console output

- Vivado's own console output in batch mode can be lost on abnormal process exit. A build script
  that needs a durable log should append progress markers to a file with explicit flushing, rather
  than relying solely on captured stdout.
- **Run every build in the BACKGROUND, redirected to a log — never as a blocking foreground call.**
  Even a trivial design on a large part (a handful of LUTs on an XCKU115) takes many minutes: Vivado
  spends most of that loading the device database and running the full opt/place/route flow, so
  build time tracks the PART's size far more than the DESIGN's. An agent/tool call with a typical
  1–2 minute timeout will be killed mid-synthesis. Launch it detached, then poll the log for the
  script's own progress markers. (Killing a synthesis/implementation run is safe — no board or JTAG
  cable is involved. Killing a `program_hw_devices` is NOT; see `vivado-jtag-recovery`.)

## `synth_design` parameter overrides and `$readmemh`

- **`-generic` only binds to parameters declared on the TOP module.** A
  parameter declared on a submodule and not plumbed up through the top is
  silently ignored — no warning, no error, and every configuration in a sweep
  then synthesises identically. That result is indistinguishable from a genuine
  "this parameter makes no difference" finding. **Confirm the binding in the
  synthesis log** (`Parameter <NAME> bound to: <value>`) before believing a
  parameter sweep. See `rules/generic/measurement-validity.md`.
- **`$readmemh` in synthesis resolves relative to the tool's search path, not
  the source file.** Pass `-include_dirs <dir>` to `synth_design` (or use an
  absolute path in the RTL). When the file is not found, synthesis does **not**
  fail — the memory initialises to X, constant propagation folds the datapath
  away, and the design synthesises to near-zero resources. A resource report of
  0 DSP / 0 LUT for a real datapath means this, not an efficient design.
- **In a project-mode build, a `.hex` added with `add_files` is FILE_TYPE `Unknown` and is NOT used.**
  It sits in `sources_1` but is not handed to synthesis, and in particular not to the out-of-context
  run of a block-design module reference (`create_bd_cell -type module`). Each `$readmemh` then logs
  `CRITICAL WARNING: [Synth 8-4445] could not open $readmem data file` and the build carries on, timing
  closes and the bitstream works — with zero-filled ROMs. A datapath that is only partly
  ROM-dependent does not collapse to zero resources; it produces plausible, wrong output. Verified
  2026-10 (Vivado 2023.2, xcku115): twiddle and halfband ROMs zero-filled gave a matched-filter
  output with |corr| 0.2 against the model, while xsim (which finds the files in its work directory)
  was exact. Fix that worked: `set_property FILE_TYPE {Memory File} [get_files $hexfiles]`, after which
  the OOC run logs `INFO: [Synth 8-3876] $readmem data file '<f>' is read successfully` for each one.
  Gate on positive evidence: promote the warning (`set_msg_config -id {Synth 8-4445} -new_severity
  ERROR`), and after synthesis require the expected count of Synth 8-3876 lines across every
  `*synth*/runme.log`, OOC runs included. The top-level `synth_1` log alone shows neither message,
  because the module is a black box there.

## IP configuration limits are validated, and they bite late

- IP parameters are range-checked at `set_property` time, so an unbuildable
  configuration is rejected with a clear error — but only once you attempt it.
  Read the limits out of the product guide *before* designing around an IP.
  Concrete example hit here: **FIR Compiler (PG149) caps Input Sampling
  Frequency at 371 MHz**, which rules out super-sample-rate configurations above
  that regardless of how many parallel paths the device could support:
  ```
  ERROR: [IP_Flow 19-3488] Validation failed for parameter
  'Input Sampling Frequency (MHz)(Sample_Frequency)' ...
  Value '<requested>' is out of the range (0.000001,371.0)
  ```
  So a design ingesting several hundred MSps or more cannot use this IP at that
  stage, however the parallelism is arranged.
- **An IP cannot exploit structure it has not been told about.** A generic FIR
  fed complex data filters both components fully; it has no way to know that one
  component is identically zero by construction (e.g. after an fs/4 mixer, where
  even samples are purely real and odd purely imaginary). Structural savings that
  depend on knowing *why* the data looks the way it does have to be expressed by
  the integrator — either by restructuring what is handed to the IP, or by
  implementing that stage directly.

## XPM for clock-domain-crossing structures

- Prefer `xpm_fifo_async` / `xpm_cdc_*` over a hand-written Gray-pointer FIFO or
  synchroniser. A CDC structure is the case where a hand-rolled implementation
  fails *subtly*: a missing synchroniser stage or a non-Gray-coded pointer
  produces a design that simulates clean, meets timing, and corrupts data
  intermittently on hardware. The XPM macros carry the synchronisers and their
  constraints with them.
- Simulating an XPM design needs the library and the global module:
  `xelab <top> glbl -L xpm` (compile `<install>/data/verilog/src/glbl.v` first).
  Without `glbl` elaboration fails with `'glbl' is not declared` pointing into
  the XPM source, which reads as an XPM bug and is not one.

## Power estimation from simulation activity (SAIF)

- **An RTL-simulation SAIF matches only a sliver of a DSP/BRAM-heavy netlist.** Registers are absorbed into
  DSP48E2 and BRAM primitives, counters are replicated, and encrypted IP cores log only their ports, so the
  RTL names mostly do not survive synthesis. Verified 2026-10 (Vivado 2023.2, xcku115, a datapath with 17
  xfft cores): a SAIF of the full real-data bench matched 6,928 of 580,156 routed nets (1 %), and
  `report_power` stays at Low confidence. Check "Design Nets Matched" before quoting a simulation-based
  power figure; with a low match the result is still a vectorless estimate steered by a few nets. A
  post-synthesis functional/timing simulation SAIF should match far more nets -- *not yet tried here.*
- **Zeroing register activity can hold register-driven resets asserted.** Setting the switching activity
  of a block's registers to 0 for an "idle" point also freezes active-low resets driven from registers,
  and `report_power` then models the logic as held in reset (Power 33-332 warnings). Re-apply
  `set_switching_activity -deassert_resets` as the LAST activity command before each `report_power`.
- **The vectorless default is 12.5 % toggling everywhere, continuously.** For a pipeline that runs in
  bursts it overstates the average; book processing as energy per job on top of an idle point instead.

## Asking what a part actually contains

- **Resource counts live on the PART object and need no design open.** `get_parts <part>` works
  seconds after Vivado starts, and `list_property [get_parts <part>]` enumerates everything it
  knows. Verified on `xcku115-flvb2104-2-e` (Vivado 2023.2, `-mode batch`): `DSP = 5520`,
  `BLOCK_RAMS = 2160`, `SLICES = 82920`, `FLIPFLOPS = 1326720`, `LUT_ELEMENTS = 663360`,
  `MMCM = 24`, `SLRS = 2`, `AVAILABLE_IOBS = 702`, `IDCODE = 0x0390d093`, the part's full legal
  `IO_STANDARDS` list, and `COMPATIBLE_PARTS` (every other device that fits the same footprint —
  the authoritative answer to "what else could this board have been populated with"). Reach for
  this BEFORE `link_design` + `get_sites`, which loads the entire device database and takes minutes
  on a large part.
- **Transceiver properties are named after the PRIMITIVE generation, and absence is the answer.**
  The same part reports `GB_TRANSCEIVERS = 64` and `GTHE3_TRANSCEIVERS = 64` and carries NO `GTY*`
  property whatsoever — a part with zero of a transceiver type simply has no property for it, so
  `list_property` is the fastest way to establish which types physically exist on a part.
- **A wildcard `SITE_TYPE` count is not a resource count.** `get_sites -filter {SITE_TYPE =~ *GTH*}`
  returns 80 on this part, but that is 64 `GTHE3_CHANNEL` sites PLUS 16 `GTHE3_COMMON` sites — one
  COMMON (the quad's shared PLL/refclk block) per quad of four channels. Quoting 80 as "80
  transceivers" overstates the part by 25%. The same trap applies to any wildcard over a site type
  that has a per-group companion site. Filter on the exact type you mean
  (`{SITE_TYPE == GTHE3_CHANNEL}`), or use the part property.

## Block-RAM inference silently falls back to LUTRAM

- **A DSP48E2 that absorbs the RAM's output register makes block RAM infeasible, and `ram_style`
  does not save you.** A synchronous-read memory feeding a multiplier: synthesis pulled the RAM's
  read register into the DSP's B-input pipeline (B1/B2, two stages), leaving the memory with an
  asynchronous read, which block RAM cannot implement. Vivado then built it in LUTRAM -- **ignoring
  `(* ram_style = "block" *)`** and emitting only a warning (`Synth 8-6849`). Measured (UltraScale,
  a 32-bank x 512 x 32 line buffer feeding 64 DSPs): 10,240 LUTRAM and 19.6k LUT total; one more
  register stage on the multiplier input, so the DSP can take its two stages without stealing the
  RAM's, brought it back to 16 RAMB36-eq and 7.2k LUT.
- **Gate:** promote `Synth 8-6849` (and `Synth 8-4445`) to errors in the synthesis script
  (`set_msg_config -id {Synth 8-6849} -new_severity ERROR`) and check the utilisation report's
  LUTRAM count against the expected value, so a fallback cannot pass as a smaller-than-expected
  design.

## xsim on Windows: plusargs containing `=` do not arrive

- **`xsim.bat` is a cmd batch file, and cmd splits batch arguments at `=`** (as well as at spaces,
  `,` and `;`). `-testplusarg CTRL=kri` reaches xsim as two tokens, `$value$plusargs("CTRL=%s")`
  never matches, and the bench silently runs its default case. Observed: every negative-control
  run "passed" because none of the controls had been applied.
- **Fix and gate:** pass bench settings through a file the bench reads (`$fopen` / `$fscanf`),
  or use plusargs without `=`; and make the bench **echo the setting it actually applied** and the
  script **refuse when the echo does not match the request** (see
  `rules/generic/measurement-validity.md`, "the knob was not connected").

See also: `.claude/agents/vivado-build.md` (the timing-gate discipline), `.claude/skills/
vitis-hls-kernel-authoring/` (Vitis HLS pragma reference), `.claude/skills/vivado-ila-vio-probe/`
and `.claude/skills/vivado-iso-test-harness/` (the debug workflows these quirks most often bite),
`.claude/skills/vivado-jtag-recovery/` (cable recovery). Chip-family-specific architecture facts
(transceiver types, DSP/BRAM/UltraRAM presence) are intentionally NOT covered here — see
`rules/target/amd/<family>/`.
