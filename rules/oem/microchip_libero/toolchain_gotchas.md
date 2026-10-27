# Microchip toolchain gotchas (PolarFire SoC family)

Hard-won Microchip TOOLCHAIN and IP peculiarities that generalize across the PolarFire SoC family
(any die: MPFS250T, MPFS095T, etc.) using this toolchain. Excludes anything specific to one exact
die's engineering-sample silicon errata — that belongs in `rules/target/microchip/<die>/`. If a
symptom looks impossible, check here before assuming RTL/firmware is wrong; a good fraction of
"impossible" toolchain behaviour is a known quirk, not a design bug.

## Libero SoC

- **Libero will silently PROGRAM a timing-failing bitstream.** It does not refuse to export or
  program a design that failed setup or hold timing — the build gate has to check and refuse
  explicitly. "Build completed" and "device programmed" are not evidence of "design is correct."
  See `.claude/agents/libero-build.md` for the full timing-gate discipline.
- **Libero project HDL-core caching**: a hand-registered HDL core (`create_hdl_core` +
  `hdl_core_add_bif`) can be cached by the project and NOT pick up a source-file edit unless the
  core is explicitly re-registered/refreshed. If a Verilog-source change doesn't seem to reach the
  synthesized netlist, check whether the HDL core needs re-registering rather than assuming
  synthesis itself is broken.

- **Synplify (Libero) prunes a register that drives nothing, whatever `syn_preserve` says.**
  Debug/capture registers meant only for SmartDebug Active Probe vanish at compile time with
  `@W: CL169 … Pruning unused register …`. Verified 2026-10 (Libero SoC 2026.1): both the
  Verilog-2001 `(* syn_preserve = 1 *)` form and the comment-directive form
  `reg [n:0] x /* synthesis syn_preserve = 1 */;` were pruned. What worked: give them a real load —
  a registered XOR of all the debug bits driving a spare top-level output (a board LED). Check the
  synthesis report for `CL169 … <name>` (and grep the `.vm` for the names) before spending a
  place-and-route on a debug build.
- **A rebuild that deletes the old project can fail on a Synplify symlink.** Synplify creates
  symbolic links in `<project>/synthesis/` (e.g. `highrel.rpt -> synlog/report/highrel.rpt`) when
  Windows allows it (Developer Mode or elevation). Tcl's `file delete -force <project>` then fails on
  Windows with `error deleting ".../highrel.rpt": invalid argument`, leaving a half-deleted project
  and a confusing "Unable to find project file" in the next step. Remove the tree with
  `exec cmd.exe /c rmdir /s /q [file nativename $proj]` first, and refuse to continue if it still
  exists. (Easily misread as a file lock — the file is a 0-byte ReparsePoint.)

- **`generate_design_initialization_data` before the constraints are imported runs a full unconstrained
  synth + place-and-route and fails** (e.g. `PRPF_009: Dedicated XCVR reference clock port(s) ... must be placed
  and locked`), logging a bare `DESIGN_INIT_FAIL` that looks alarming and is harmless: the real
  initialization data (PCIe/XCVR/DDR init clients in sNVM) is produced later, during programming-data
  generation. Verified 2026-10 (Libero SoC 2026.1, MPFS250T_ES, a design with a PCIe root port): removing the
  premature call saved ~22 min per build and gave byte-identical init artifacts. The only positive evidence
  that init clients were added is the Libero log line "Stage 1/2 initialization client has been added to
  sNVM" (plus fresh `*_init_stage_1/2_snvm.mem` files) -- gate the build on that, not on the absence of an
  error.

## SmartDebug

- **The SmartDebug design database must match the bitstream actually programmed on the board.**
  Probing from a different (even a very similar, previously-built) project's netlist returns
  plausible-looking garbage rather than an error. See `.claude/skills/smartdebug-active-probe/`.

## FlashPro6

- **FlashPro6 has USB-HID-level wedge behaviour** independent of the target board: a board
  power-cycle alone does not clear a wedge caused by force-killing OpenOCD mid-operation; the
  FlashPro6 itself needs a USB replug. See `.claude/skills/flashpro6-jtag-recovery/`.
- Only one tool can own the FlashPro6/JTAG link at a time — a Libero `PROGRAMDEVICE` operation and a
  live OpenOCD session (or a SmartDebug session) cannot run concurrently against the same probe.

## SmartHLS

- **Pure memory-to-stream / stream-to-memory HLS kernels have been observed to synthesize to dead
  RTL** on this toolchain; a kernel that must stream data directly to/from an AXI-initiator
  interface (as opposed to a mem-to-mem read-compute-write shape) may need to be hand-written in RTL
  instead. See `.claude/skills/smarthls-kernel-authoring/` for the full mis-synthesis-class list and
  the pragma reference.

## Boot mode / JTAG halt interaction (MSS architecture)

- On PolarFire SoC's MSS, whether a hart can be halted over JTAG depends on the boot-mode image
  currently resident, not just on the fabric being programmed correctly. A Hart Software Services
  (HSS)-only image commonly refuses a JTAG halt outright. A cooperating application image (built to
  yield/WFI or otherwise cooperate with debug halt requests) is generally required for a JTAG debug
  session to reliably halt a hart.
- Firmware-only changes (no fabric rebuild needed) are typically rebuilt with the SoftConsole
  toolchain (`make all`) and reprogrammed via Microchip's boot-mode programmer utility
  (`mpfsBootmodeProgrammer` or equivalent) — much faster than a full Libero rebuild when only the
  MSS application needs to change, not the fabric. Invocation details are under "Programming
  without Libero" below; HSS behaviour itself is in `hss_gotchas.md`.

## Programming without Libero (FlashPro Express + mpfsBootmodeProgrammer)

Verified in one board session (FlashPro Express 2026.1, `mpfsBootmodeProgrammer` v3.7, SoftConsole
2022.2, the embedded FlashPro5 of a PolarFire SoC Discovery Kit). The working invocations are
confirmed by their tool logs; the failures of the alternatives were hit in that session but their
error text was not kept.

- **FlashPro Express headless:** `FPExpress.exe script:<file>.tcl` with
  ```tcl
  create_job_project -job_project_location <existing dir> -job_file <file>.job -overwrite 1
  set_programming_action -name {MPFS095T} -action {PROGRAM}
  run_selected_actions
  save_project
  close_project
  ```
  `-job_project_location` must be a directory that already exists (the tool creates the project
  folder inside it). `set_programming_action` needs `-name {<device>}` when the job is in chain
  mode; the name is the device as the job's chain knows it (e.g. `MPFS095T`).
- **`-action {DEVICE_INFO}` is a safe read-only probe:** it reports the product actually fitted,
  IDCODE, the resident design name and checksum, and the per-segment digests, without writing
  anything. Run it **before** programming a board whose history you don't know (to see what you are
  about to overwrite) and **after** programming: the design name and checksum it reads back must
  match the job's `DESIGN : … CHECKSUM : …` line. That read-back is the verification, not the
  absence of an error.
- **`mpfsBootmodeProgrammer.jar` (eNVM, boot mode 1)** needs `SC_INSTALL_DIR` set to the SoftConsole
  install, and the ELF argument given **relative to `--workdir`** (copy the ELF into the work dir).
  It deletes and regenerates `<workdir>/bootmode1/` on every run, so keep nothing of your own there.
  Gate on the line `mpfsBootmodeProgrammer completed successfully.`
- **Re-programming eNVM over JTAG resets the device without re-enumerating the USB-UARTs.** When the
  programmer and the board's USB-UART bridge share one USB connection (the embedded-FlashPro5 kits),
  a USB power cycle drops the COM ports, and by the time they reopen the host has missed the first
  second of console output — including HSS's ~1 s "Press a key to enter CLI" window. Re-running
  `mpfsBootmodeProgrammer` ends with a device reset while the COM ports stay open, so a script that
  is already listening catches the prompt reliably. It was the automated "reset and catch the boot
  prompt" step for a whole session of HSS payload loads (seven programming runs, each followed by a
  scripted CLI session).

## SoftConsole / GDB

- **The RISC-V gdb bundled with SoftConsole (riscv64, toolchain build 8.3.0) crashes on an inferior
  `call <fn>` (a `find_inferior_pid` assertion) if the target hart is mid-execution.** This is a bug
  in that specific gdb build, not a JTAG/hardware fault, and reproduces on any PolarFire SoC board
  using the same SoftConsole version. Guard every inferior `call` behind a completion-flag check.

## FIC / interconnect architecture (general MSS characteristics)

- **Which FIC path a fabric master's DMA takes decides coherence.** Per the MSS TRM (DS60001702S, §3.11.9,
  Tables 3-33/3-35, Table 6-1): fabric masters on FIC_0/FIC_1 addressing the CACHED DDR windows
  (0x8000_0000-0xBFFF_FFFF, 0x10_0000_0000-0x13_FFFF_FFFF) enter the core complex through the L2 **front port**
  (switch slave S8), which is covered by the L2 directory coherence and allocates in the ways enabled by the
  front-port way masks; **FIC_2 "is only used to access non-cached DDR"** (S7 -> Seg1), and reaches only what
  the SEG1 registers map (a build with SEG1_2 = 0x80007FB0 and SEG1_3 size 0 reaches just physical
  0x7000_0000-0x7FFF_FFFF). Verified 2026-10 from the TRM text (its memory-map table extraction was one row
  off -- use the prose). *Provisional until a silicon coherence test (CPU writes without flush, fabric reads;
  fabric overwrites CPU-cached lines, CPU re-reads) confirms the cached path is coherent in practice;* treat
  any non-cached path as non-coherent and flush explicitly.
- **The bare-metal HAL `flush_l2_cache()` does not flush the L2** (mpfs_hal `mss_l2_cache.c`, as shipped in the
  Icicle examples used here): it writes the loop index (0 .. WAY_ENABLE) to the per-hart WayMask register
  instead of `1 << way`, so the first pass writes an illegal mask of 0 and the high ways are never isolated
  and displaced. Code fact (read 2026-10); not yet shown on silicon with a negative control. Do not rely on
  it for a non-cached DMA handoff -- loop `1 << way` over every enabled way, or use the L2 Flush64 register.
- FIC AXI-ID width has been observed to be narrower than a full AXI ID field on at least some FIC
  interfaces — check the actual ID width before assuming a source IP's full ID width survives the
  crossing.

## MSS Ethernet MAC (bare-metal `mss_ethernet_mac` driver)

- **Never service the MAC (`generic_mac_irq_handler`, or a poll loop that calls it) from inside the RX
  callback.** The handler processes RX before it reaps TX, so a reply sent from the RX callback that waits
  for TX completion by servicing the MAC re-enters the RX callback for the next frame -- unboundedly while
  frames keep arriving (a host that resends on every reply sustains it). Verified 2026-10 on MPFS250T_ES
  (Icicle, GEM1, hart-local 8 KB stack): the stack held the same rx_dispatch -> PLIC_mac1 IRQ handler ->
  generic_mac_irq_handler -> rx callback frames 106 times (304 B each), overran the stack by ~32 KB into the
  driver's own `g_mac1` state, overwrote `queue[0].transmit_q_ptr` with a packet pointer, and the next TX store
  trapped (mcause 7, misaligned). In the TX wait, reap TX only; guard the RX path with a busy flag.
- **The HAL machine trap handler spins forever on any exception and records nothing.** A hart that traps
  just goes silent (here: the network). Read `mcause`/`mepc`/`mtval`/`sp` over JTAG through another hart's
  OpenOCD session BEFORE power-cycling -- the stack and the corrupted state are the evidence -- and add a
  crash record (write the trap CSRs to a fixed DDR address before spinning) plus a stack canary.

## PCIe root port (PF_PCIE + the bare-metal `pf_pcie` HAL driver)

- **The ECAM base must be 256 MB-aligned.** `PF_PCIE_enumeration()` (and
  `PF_PCIE_config_space_atr_table_init()`) program AXI-slave ATR table 0 as a 256 MB window
  (`SIZE_256MB_TRANSLATE_TABLE_EN`) with translated address = the ECAM base, and the bridge forms
  bus/dev/fn from the AXI address masked by the window size. A base that is only 128 MB-aligned
  (e.g. `0xE8000000`) turns every "bus 0" config read into bus 0x80: every read returns all-ones,
  enumeration finds nothing, and `ISTATUS_LOCAL` shows no ATR error. Verified 2026-10 on
  MPFS250T_ES (Icicle Kit, PCIE_1 root port): at `0xE8000000` all-ones; the same window read at
  `0xE0000000` returned the root port (11AA:1556, class 060400). The base also has to sit inside a
  FIC window that reaches the PCIe AXI slave (FIC_1's 32-bit window `0xE000_0000`+ here).
- **A PCIe APB that never returns PREADY hangs the hart beyond JTAG halt.** Symptom: the first
  `pf_pcie` register access (an ATR table write) never completes; `arp_halt` then fails ("unable to
  halt hart", the core is stuck in the load/store) and only a power cycle recovers. FIC resets and
  clocks were released (MSS SYSREG check passed). The build that failed clocked FIC_3 PCLK and
  `APB_S_PCLK` from a 12.5 MHz CCC output and drove `APB_S_PRESET_N` from a reset synchronised to
  a different (100 MHz) clock; moving both to the reference design's arrangement — 50 MHz, with a
  CORERESET_PF in that clock domain released by `DEVICE_INIT_DONE` / `FABRIC_POR_N` — made the
  same access return at once. *Both changes were made together; which one is necessary is not
  isolated.* Copy the reference's APB clock/reset when integrating PF_PCIE.
- Probe the APB path before enumerating: a single read of the controller's `LTSSM_STATE`
  (APB + `PCIEx_CRTL_PHY_ADDR_OFFSET` + 0x5C) over JTAG distinguishes "APB dead" (hangs) from
  "link/enumeration problem" (returns).
- **In root-port mode the root port's own BAR0/1 is the bridge register window, not the inbound DMA
  window.** PolarFire PCIe UG (DS50003188K, p. 17): requests that hit BAR0/1 "are routed to the
  bridge configuration space"; only requests that miss it reach the PCIe-to-AXI ATR tables.
  `PF_PCIE_master_atr_table_init()` sizes that BAR from `cfg->bar_size` (bridge `PCIE_BAR_01_DW0`),
  and the BAR sits at bus address 0 after reset. Pass the window size there — e.g. 2 GB for a
  bus-0 inbound window — and every inbound DMA read returns the bridge's registers instead of
  memory: a successful completion (no UR, no `ISTATUS_LOCAL` P_ATR error, nothing on the AXI master),
  data = the bridge's registers (bus `0x18000000` returned register offset 0 onward, one register per
  4 B through a 4 KB burst), and the same data whether ATR table 0 is enabled, disabled or remapped. Verified 2026-10 on MPFS250T_ES (Icicle Kit, PCIE_1 root port,
  Xilinx endpoint mastering reads): an endpoint-side ILA showed `GEN_SETTINGS` (+0x80) and
  `PCIE_BAR_01_DW0/1` (+0xE4/E8) at their offsets in the DMA data. Fix that worked: `bar_size` =
  16 KB, then write the root port's config-space BAR0/BAR1 (ECAM bus 0, 0x10/0x14) to a bus address
  outside the inbound window and read it back. Moving the BAR is not enough if it still covers the
  DMA addresses. Microchip's Linux driver (`pcie-microchip-host.c`) sets only the inbound tables
  and never sizes this BAR.
- **`PF_PCIE_config_space_read()/_write()` are plain loads/stores into the ECAM window.** They do not
  switch outbound ATR table 0 to config TLPs; `PF_PCIE_enumeration()` and `PF_PCIE_allocate_memory()`
  switch it internally and switch it back to memory TLPs on return. Called on their own afterwards,
  they issue memory reads/writes to the ECAM bus address: the write is lost, and the read gets an
  Unsupported Request that the bridge returns as varying garbage (not all-ones — so an all-ones
  check does not catch it). The root port then shows "received master abort" in Secondary Status.
  Wrap them in `PF_PCIE_config_space_atr_table_init()` / `_terminate()`. Verified 2026-10 on the same
  board: the endpoint device ID read as `c2ca`/`e9e7` on successive boots; wrapped, it read the
  configured `8038`.
- **Read only the PCIESS APB offsets the driver headers define.** A JTAG sweep of the PCIe APB space
  hung at `APB base + 0x03004000` (the APB never returned and the hart stayed busy in the debug
  access; Ethernet on the same MSS went down; a power cycle was the only recovery), while
  `+0x03000000`–`+0x03003FFF` read normally. Observed once, 2026-10, MPFS250T_ES; offsets that are not
  in `pf_pcie_regs.h` are the likely trigger.

## CoreFFT (Microchip hard IP)

- CoreFFT's in-place mode has a documented slow-clock ratio ceiling relative to its main clock
  (check the CoreFFT User Guide for the exact ratio) — driving the slow clock faster is a protocol
  violation, not just a performance choice.
- CoreFFT's in-place memory buffer has an overwrite hazard if the handshake isn't followed exactly
  as documented — read the handshake section, not just the block diagram, before wiring an adapter.
- **The output-valid/output-ready latency trap:** `DATAO_VALID` trails `READ_OUTP` by a fixed
  pipeline latency. An adapter that gates capture directly on `READ_OUTP` rather than
  `DATAO_VALID` drops in-flight beats under backpressure. Capture on `DATAO_VALID`.

See also: `.claude/agents/libero-build.md` (timing-gate discipline), `.claude/skills/
smarthls-kernel-authoring/` (pragma reference + mis-synthesis classes), `.claude/skills/
smartdebug-active-probe/` and `.claude/skills/microchip-iso-test-harness/` (the debug workflows
these quirks most often bite), `.claude/skills/flashpro6-jtag-recovery/` (recovery procedure),
`hss_gotchas.md` (HSS YMODEM, watchdog/reboot policy, scrubbing, DDR-free boot, bare-metal payloads).
Die-specific engineering-sample silicon errata is intentionally NOT covered here — see
`rules/target/microchip/<die>/`.
