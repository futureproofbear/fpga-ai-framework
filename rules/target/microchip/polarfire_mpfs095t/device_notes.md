# MPFS095T / MPFS095TS device notes

Facts specific to the PolarFire SoC **MPFS095T die** (and its `S` variant), verified against the
programming tools. Family-wide toolchain and HSS behaviour lives in
`rules/oem/microchip_libero/` (`toolchain_gotchas.md`, `hss_gotchas.md`); check there first.

## A design built for MPFS095T programs and verifies on an MPFS095TS

On an MPFS095TS, FlashPro Express names the device `MPFS095T` in the chain (`IDCODE 0f8181cf`) and
accepts an MPFS095T job; only the `DEVICE_INFO` `Product:` field says `MPFS095TS`. (The IDCODE of a
non-`S` part was not read for comparison.)
**(board)** Verified 2026-10-11 on a PolarFire SoC Discovery Kit with FlashPro Express 2026.1 and
the embedded FlashPro5:

- `DEVICE_INFO` before: `Product: MPFS095TS`, a different design resident.
- `PROGRAM` of a job built in Libero 2026.1 for MPFS095T: completed, all segment digests read back.
- `DEVICE_INFO` after: `Design Name: MPFS_DISCOVERY_KIT`, `CHECKSUM = 692c` — matching the job's
  `DESIGN : MPFS_DISCOVERY_KIT; CHECKSUM : 692C`.

So a kit fitted with the `S` variant is usable for bring-up of a non-`S` target without
re-targeting the Libero project. Scope: this shows the non-`S` bitstream loads and the design runs;
it says nothing about the `S` part's security features (which a non-`S` design does not use) or
about the reverse direction (an `S`-targeted design on a non-`S` part). Read `Product:` from
`DEVICE_INFO` rather than trusting a kit's documentation or silkscreen for which variant is fitted —
the kit here was not the variant its project had assumed.
