# Hart Software Services (HSS) gotchas (PolarFire SoC family)

HSS is Microchip's zero-stage boot/supervisor firmware for the PolarFire SoC E51 monitor hart. It
is the same code base on every die (MPFS025T…MPFS460T), so these are family/toolchain facts, not
die facts. Everything here was checked against **HSS v2026.04.1** source; HSS changes between
releases, so re-check the cited file before relying on an item with a different version. Items are
marked **(board)** when verified on hardware, **(source)** when read from the code only, and
**(build)** when hit as a build failure.

Board configs referred to below are HSS's own `boards/<name>/def_config` files; "every board
config" means all eight in v2026.04.1 (aries-m100pfsevp, custom-board-design, mpfs-beaglev-fire,
mpfs-disco-kit, mpfs-icicle-kit, mpfs-icicle-kit-es, mpfs-video-kit, polarberry).

## YMODEM loader

- **The receiver can reply on a different UART from the one it reads.** `uart_getchar()`
  (`modules/misc/uart_helper.c`) reads from `HSS_UART_GetInstance(HSS_HART_E51)` — the board's
  E51 pre-boot console. But `services/ymodem/ymodem_protocol.c` sends every `C`/ACK/NAK through
  `g_my_uart`, hard-coded to `&g_mss_uart0_lo` (line 76). The two only coincide when the console is
  MMUART0. In v2026.04.1 every board's `uart_device_list.c` maps the E51 pre-boot console to
  `pUartDeviceList[0]` **except mpfs-disco-kit, which uses `[1]` (MMUART1)** — so on the Discovery
  Kit the data goes in on MMUART1 and the replies come out on MMUART0.
  Symptom: "the receiver never sends `C`", while the `C`s show up on another COM port. **(board)**
  Discovery Kit captures of MMUART0 during a transfer read `CC` `ACK`×N `NAK` `ACK` `C` `ACK` — the
  complete YMODEM reply stream — while the console capture of the same run held zero ACK/NAK bytes
  and HSS reported the file received intact. Workaround: the
  sender writes to the console port and reads the replies from the MMUART0 port. Same fix applies to
  any custom board whose console is not MMUART0.
- **HSS sends `C` only after a 10 s silence.** `XYMODEM_ReadPacket()` first waits
  `HSS_XYMODEM_PRE_SYNC_TIMEOUT_SEC` (10) for a start byte, and calls `XYMODEM_SendReadyChar()`
  only in the timeout/garbage branch. It **does not** send a fresh `C` after ACKing the block-0
  header, as standard YMODEM receivers do — but it accepts the first data block immediately. A
  strict sender that waits for `C` before the header stalls ~10 s per attempt; one that waits for
  `C` after the header never proceeds. Send the header without requiring a `C` (or after a short
  wait) and send block 1 straight after the header ACK. **(source + board: transfers completed with
  this behaviour)**
- **YMODEM only loads into DDR.** `services/ymodem/hss_ymodem_loader.c` receives into
  `HSS_DDR_GetStart()`; menu option 4 (QSPI Write) or 5 (MMC Write) then writes it from offset 0 of
  that device (destroying what was there), and the `BOOT` command boots from the boot device, not
  from the DDR copy. Loading a payload for a test therefore means YMODEM → MMC/QSPI Write → `BOOT`,
  and it cannot work at all with DDR untrained. **(source + board)**

## Watchdog → reboot policy: a single U54 fault cold-reboots the whole SoC by default

- `services/wdog/wdog_service.c` calls `HSS_reboot(wdog_status)` when a monitored U54's MSS
  watchdog fires. In `services/reboot/reboot_service.c`, `HSS_reboot()` checks
  `CONFIG_ALLOW_COLDREBOOT_ALWAYS` **first** and cold-reboots everything (`HSS_reboot_cold(
  HSS_HART_ALL)`) — before it logs which hart fired. That option is `=y` in **every board config**.
  **(source)**
- **(board)** Measured on an MPFS095T (Discovery Kit, default `ALWAYS=y`): U54_2 was made to hang
  (interrupts off, watchdog refresh stopped) while U54_1 ran an independent heartbeat in its own
  boot domain. U54_1 kept beating for ~27 s (28 heartbeats paced by `mtime`, nominal 1 MHz — not
  checked against wall clock; HSS's own timestamps bound it at ≥19 s), then the whole SoC
  cold-rebooted: DDR retrained and both harts restarted from scratch, ~5.5 s by HSS's clock from
  HSS start to the payload's first heartbeat. **The console printed no "Watchdog has fired" line**
  — consistent with the source, where the cold-reboot short-circuit precedes that print. So under
  the default config a reboot with no cause logged on the console is what a U54 watchdog looks like.
  The hang-to-reboot delay is set by the MSS watchdog timeout configuration, which was not
  investigated.
- **Per-hart isolation is not available out of the box.** With `ALLOW_COLDREBOOT_ALWAYS` off (and
  no per-payload cold-reboot permission), HSS instead builds a restart mask containing the faulty
  hart **plus every hart in the same boot domain** (`mpfs_are_harts_in_same_domain`) and sends each
  one `IPI_MSG_GOTO` → `do_srst_ecall`, an SBI `SRST` warm-reboot ecall executed by the target
  hart. **(source only — not yet tested on hardware.)** Reasoned consequence: the target hart has to
  service an M-mode software interrupt to act on the IPI, and the SRST ecall needs OpenSBI on that
  hart. A hard hang with interrupts disabled, or a `skip-opensbi` bare-metal payload, should
  therefore not be restartable this way. A design needing one hart to survive another's fault must
  provide its own mechanism (a supervising hart, or a hardware per-hart reset if the MSS offers one
  — not checked here) rather than assume HSS's watchdog service gives it.
- **There is no hardware per-hart reset to fall back on.** The U54 watchdogs (1–4) cannot reset
  anything themselves — they only set status/interrupts; watchdog 0 (E51) always resets the SoC
  (Zephyr MSS watchdog driver review, zephyrproject-rtos/zephyr PR #115679). SYSREG's reset sources
  (`mss_sysreg.h` `RESET_SR_*`) are all MSS/CPU-complex-wide. **(source/doc)** So no core can
  force-reset a single U54 that is hard-hung with interrupts off; only a full SoC reset reaches it.
- **(board, MPFS095T Discovery Kit, 2026-10-11)** A cooperative per-hart restart works without
  HSS: hart A keeps a heartbeat in a shared L2-LIM word; hart B (supervisor) raises hart A's
  `CLINT->MSIP[A]` when it goes stale; hart A keeps `mie.MSIP` + `mstatus.MIE` set and its software
  interrupt handler restarts its own loop on a fresh stack. Measured: soft hang (interrupts on)
  detected in 524 ms and recovered with the supervisor hart never missing a heartbeat and no SoC
  reboot (2 runs, `skip-opensbi` bare-metal payloads). Hard hang (interrupts off): MSIP is ignored,
  as expected. Note the Microchip HAL dispatches the soft interrupt to `U54_<n>_software_IRQHandler`;
  the examples' `Software_h<n>_IRQHandler` name only works through `mss_legacy_defines.h` — check
  the linked image, not the source.
- **(board)** A U54 payload in M-mode can write `SYSREG->MSS_RESET_CR = 0xDEAD` (the write HSS's
  cold reboot uses) and reset the whole SoC. Useful for a supervisor that escalates a hard hang
  immediately (measured: escalation 400 ms after an unanswered MSIP, hang → both harts beating again
  ≈ 0.9 s + 5.7 s by HSS's clock, versus ~28 s via the watchdog path), and a hazard: any context
  that must not be able to reboot the SoC (e.g. Linux harts) needs SYSREG access denied by the MPU/PMP.

## Memory scrubbing (`services/scrub/`)

- **Off by default:** `CONFIG_SERVICE_SCRUB` is not set in every board config except
  mpfs-beaglev-fire. **(source)**
- **Coverage when on:** L2 LIM (`CONFIG_SERVICE_SCRUB_L2LIM`), L2 scratchpad, E51 DTIM, and
  optionally cached DDR. **The E51 and all four U54 ITIM entries are commented out** of the `rams[]`
  table in `scrub_service.c`, so code run from an ITIM is never scrubbed. **(source)**
- **Mechanism differs by region:** L2 LIM is touched with an atomic OR-with-zero (a read-modify-
  write, so corrected data is written back); the other regions get a plain `volatile` read only.
  Whether a plain read of those RAMs writes back an ECC-corrected word is a hardware question this
  code does not settle — check the MSS ECC documentation before counting those regions as scrubbed
  rather than merely ECC-checked on read. **(source)**
- **The rate is in superloop iterations, not time:** `CONFIG_SERVICE_SCRUB_MAX_SIZE_PER_LOOP_ITER`
  (default 4096 B) every `CONFIG_SERVICE_SCRUB_RUN_EVERY_X_SUPERLOOPS` (default 256). The superloop
  rate depends on the E51 clock and on which services are active, so measure it: HSS logs
  `loop N took …` at milestones. **(board)** One data point: MPFS095T, Discovery Kit reference MSS
  config, scrub + watchdog enabled, payloads running — `loop 2500000` → `loop 5000000` took ~21–22 s
  by HSS's timestamps, i.e. ~113–121 k iterations/s. At the defaults that is ~1.8 MB/s, so ~1 MB of
  L2 + DTIM would take ~0.6 s per pass — **inferred from the rate, not measured directly.**

## DDR-free boot: not a config option, but works with five small patches (v2026.04.1)

Booting a payload without ever training DDR (everything in L2 LIM/scratchpad) needs all of these:

1. **SD/eMMC/QSPI/SPI boot stage the whole image in DDR** at `CONFIG_SERVICE_BOOT_DDR_TARGET_ADDR`
   before copying it to its run addresses (`init/hss_boot_init.c`). Only the embedded-eNVM or
   in-fabric payload sources avoid DDR. **(source)** And **with `SERVICE_MMC` compiled in, HSS tries
   the SD card first even when an embedded payload exists** — on a `SKIP_DDR` build it then copies
   the card's image into untrained DDR and stalls (**board**, 2026-10-11). So MMC must be **off**.
2. **`CONFIG_SKIP_DDR` + the OpenSBI service does not link:** `services/opensbi/platform.c` calls
   `mpfs_hal_turn_ddr_selfrefresh_on/off`, which are not built when DDR is skipped. Fix: guard the
   two calls with `#if !IS_ENABLED(CONFIG_SKIP_DDR)`. **(build)**
3. **The embedded payload lands in E51 DTIM:** `.data.payload` in `boards/*/hss-l2scratch.lds` has
   no memory-region specifier, so the linker defaults it into DTIM (`LENGTH = 7k`) — a 22 KB payload
   overflowed it by 14,912 B. Fix: `} >l2zerodevice` (the L2 scratchpad HSS runs from). **(build)**
4. **The embedded-payload build rules are broken on every board:** the `$(BOARD_DIR)/payload.o`
   rule in `boards/*/Makefile` does not produce the `$(BINDIR)/`-prefixed object that
   `application/rules.mk` adds to the link, and `KEEP(boards/<board>/payload.o(.*))` in the linker
   script does not match that prefixed object name. The `KEEP()` mismatch is **silent**: the link
   succeeds with `_payload_start == _payload_end`, i.e. an empty payload and a board that does not
   boot. Fix: emit the object at `$(BINDIR)/$(BOARD_DIR)/payload.o` and use
   `KEEP(*boards/<board>/payload.o(.*))`; check after the build that `_payload_end - _payload_start`
   equals the payload size. **(build)**
5. **`SERVICE_MMC` off + `SERVICE_BOOT_USE_PAYLOAD` fails `-Werror`**: `copyBootImageToDDR_`
   (declared and defined, two occurrences) becomes unused. Fix: `__attribute__((unused))`. **(build)**

**Result (board, MPFS095T Discovery Kit):** with fixes 1–5, `SKIP_DDR`, MMC/YMODEM/TinyCLI off and a
28 KB two-hart payload embedded, HSS reported "Trying to get boot image via Payload", DDR was never
trained, and both U54s ran from L2 LIM **1.10 s after reset** (HSS clock; each hart's `mtime` read
1.10 s at its first print), versus 4.56 s for the stock flow and 3.42 s with only TinyCLI removed.
Apply such patches as exact-match replacements with an expected count, so a new HSS version fails
loudly instead of building something different.

**eNVM budget:** stock-service HSS is ~87 KB of the ~128 KB eNVM; stripped as above (no MMC,
YMODEM, TinyCLI) HSS + the 28 KB payload was 67 KB, leaving ~64 KB. A platform image larger than
that has to come from flash or fabric memory, which needs an HSS boot path that copies chunks
straight to their L2 run addresses (not available in v2026.04.1).

## HSS console timestamps are not zero-padded

HSS prints `[seconds.microseconds]` with the microseconds **not zero-padded**: the sequence
`[0.998855] [1.07640] [1.95941] [1.108319]` is 0.998855, 1.076400, 1.095941, 1.108319 s. Parsing
`[1.95941]` as a decimal gives 1.959 s — an 80 % error that looks plausible. Parse the two integers
separately (`sec + usec/1e6`). Any value with fewer than six fractional digits is affected.
**(board)**

## Payloads built from Microchip's bare-metal examples

- **The `ddr-release` (HSS payload) configs run only U54_1.** In the `mpfs-blank-baremetal`
  example (bare-metal-examples 2026.08, every board variant's
  `platform_config/ddr-release/mpfs_hal_config/mss_sw_config.h`) `MPFS_HAL_FIRST_HART` and
  `MPFS_HAL_LAST_HART` are both 1. Harts other than `FIRST_HART` branch to WFI in
  `mss_entry.S`, and `main_first_hart` only releases harts up to `LAST_HART`, so U54_2..4 never
  reach their `u54_N()`. Both macros are `#ifndef`-guarded — override with
  `-DMPFS_HAL_FIRST_HART=1 -DMPFS_HAL_LAST_HART=4`. **(source)**
- **Even when released, the example's `u54_2..4()` park in WFI** waiting for an MSIP software
  interrupt that, in the standalone flow, the example's `e51.c` would raise (and in this release it
  only raises one for hart 1). Under HSS the E51 runs HSS, not `e51.c`, so nothing ever sends it.
  Silence from U54_2..4 with an unmodified example payload is expected, not a boot failure — check
  this before debugging the HSS payload YAML or the UART wiring. **(source)**

See also: `toolchain_gotchas.md` (programming flows, JTAG-halt vs boot mode),
`rules/target/microchip/<die>/` for die-specific facts.
