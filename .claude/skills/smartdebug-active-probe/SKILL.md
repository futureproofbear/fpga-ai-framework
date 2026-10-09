---
name: smartdebug-active-probe
description: >-
  Produce a Microchip SmartDebug Active-Probe plan (exact net names from the PROGRAMMED design's
  netlist) and a decode table mapping readings to a verdict, then interpret the values the user
  reads back, on a PolarFire SoC / Microchip FPGA design. Use when a fabric kernel/IP stalls and
  JTAG register reads aren't enough. Triggers: "probe the fabric", "smartdebug", "active probe",
  "what nets should I read", "internal signal visibility".
---

# smartdebug-active-probe

Plans, runs and interprets Microchip SmartDebug Active-Probe sessions for an FPGA fabric design.
SmartDebug can be driven **headlessly from a Libero batch session** (below) — no GUI, no user in the
loop. If that is not available, produce an exact probe list for the user to add/read, then decode.

## THE critical rule

The SmartDebug design database MUST match the bitstream actually programmed on the board. Any
project that has accumulated multiple Libero project variants over its history (an older build
alongside a current one, or several experimental branches) will have netlists that DIFFER — nets
that existed under an older architecture (e.g. handshake/status signals from an IP block that has
since been removed) will NOT exist in a currently-programmed different project's fabric. Probing
from the wrong design database returns plausible-looking GARBAGE (it's a real, DC-stable value from
SOME net — just not the one you think you're reading). So:

1. Determine which bitstream/project is programmed right now (ask, or infer from what a JTAG test
   just drove — e.g. a specific status register reading a specific way implies a specific build).
2. Resolve every net name from THAT project's own synthesized netlist (grep the real signal names +
   instance prefixes out of the post-synthesis Verilog — never from memory or a different project's
   netlist).
3. Tell the user to launch SmartDebug FROM THAT project and confirm "design matches device" (no
   mismatch warning) before trusting any reading.

## Running it headlessly (verified Libero SoC 2026.1, MPFS250T_ES, embedded FlashPro6)

From the programmed project, in a Libero batch script (`libero.exe SCRIPT:run.tcl`):

```tcl
open_project -file {<project>.prjx}
set_root -module {<TOP>::work}
run_tool -name {GENERATEDEBUGDATA}                      ;# once per build; else SMARTDEBUG refuses
run_tool -name {SMARTDEBUG} -script {probe.tcl}        ;# SmartDebug Tcl runs against the device
close_project
```

`probe.tcl` (SmartDebug Tcl):

```tcl
select_active_probe -reset true
if {[catch {select_active_probe -name {*inst/reg*}}]} { puts "MISS" }   ;# glob; a miss aborts the
read_active_probe -value_type h -file {out.txt}                          ;# script unless caught
```

- Probe-point names look like `NET:INST/reg[3]:Q`; a glob on the register path (`*u_x/m_data*`)
  matches. Synthesis renames/merges registers (`skid_data_Z`, constant bits dropped) — expect fewer
  points than RTL bits and read the bus labels in the report.
- `read_active_probe -file` writes per-bit `high`/`low` lines plus `Bus … value N'h…` summaries.
- Inside a `{…}` Tcl argument a `$var` is NOT substituted — build file names with `[format …]`.
- The FlashPro6 must be free (no OpenOCD); Libero reserves it for the session and releases it.

## A snapshot only means something if the register HOLDS its value — verify with a control

Active Probe reads the current flip-flop state. A pipeline register that reloads every idle cycle
(e.g. a skid/register slice whose `m_data <= s_data` whenever its output is free, `valid` or not)
shows the idle bus — typically all zeros — not the last transfer. Verified: probing the AR/R
register slices of an AXI path after a burst returned all-zeros for the inbound path AND for an
outbound path that had certainly just carried transfers. Before trusting a reading:

- read a **positive control** in the same session — a register that must be non-zero (a released
  reset synchroniser read `high`, proving the readout itself works) and a register on a path that
  is known to have been exercised;
- to observe a past transaction, add a small capture block that loads ONLY on the handshake
  (`valid && ready`) plus counters, mark it `syn_preserve`, rebuild, then probe that.

## Procedure

1. Arm the stall and make it DC-stable — drive the smallest test case that reproduces it (see
   `microchip-iso-test-harness`), then ensure any JTAG/OpenOCD debug session is shut down cleanly —
   SmartDebug and an OpenOCD session cannot share the same FlashPro6 physically.
2. Build the probe plan: map the symptom to a MINIMAL set of decisive, preferably REGISTERED nets
   (they survive place-and-route and stay DC-stable during a permanent stall). For each: give the
   search substring, the instance, and value -> meaning.
3. Give a decode TABLE (observation -> verdict -> next action) that bifurcates the candidates in as
   few reads as possible.
4. When values come back, cross-check the net-path prefixes actually match the programmed project,
   decode against the table, and state the verdict + the next probe.

## Notes

- Active Probe reads static flip-flop values over the fabric's own probe network — it works even
  when a hart/core is un-haltable and does NOT go through the processor's debug-module interface.
- Combinational-only nets may not be probe-accessible after synthesis/place-and-route; fall back to
  a nearby registered signal (e.g. a FIFO write-pointer register instead of a combinational
  valid/ready line).
- Treat any decode table from a previous debugging session as provisional, not permanent — if the
  design has changed (an IP removed, a net renamed, a project variant swapped), an old decode table
  can describe signals or IP that no longer exist in the current netlist and will silently apply to
  nothing.

See also: `microchip-iso-test-harness` (getting the stall into a DC-stable, probeable state),
`microchip-toolchain-quirks` (other Microchip toolchain/IP peculiarities worth ruling out before
trusting a probe result as a design bug).
