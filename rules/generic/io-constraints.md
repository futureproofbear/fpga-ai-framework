# I/O constraints: pins, I/O standards and banks (vendor-agnostic)

The physical constraints (which package pin each top-level port uses, and at what I/O standard) are as much a
part of the design contract as the timing constraints. Errors here survive simulation entirely, and several
survive the vendor flow too: a tool may apply a default I/O standard to an unconstrained port, or place it on any
free pin, and still write a bitstream. On the board that is a wrong voltage on a pin or a signal on the wrong
ball. `checks/constraints.py` enforces the rules below mechanically; the chip-family facts it needs live in data
files beside the tier prose (`rules/generic/io_standards.toml`, `rules/target/<vendor>/<family>/io_banks.toml`)
and the board facts in the application repo's bank table (`templates/banks.toml`).

## Every top-level port is placed and has an I/O standard

- Give every port a package pin and an I/O standard explicitly. Check this against the design's port list, not
  against the constraints file alone: a port missing from the constraints is exactly the one nobody looked at.
- An empty or near-empty constraints file is a failure, never a pass: the absence of findings is not evidence
  (see `timing-closure-basics.md`, "a gate must require positive evidence").

## One port per pin, one pin per port

- Two ports on one pin is a copy-paste error (typically a bus line duplicated without editing the pin). A port
  given two different pins means one of the two lines is stale; the tool silently takes whichever came last.
- A repeated identical assignment is harmless but is noise that hides the next real duplicate; remove it.

## The I/O standard must suit the bank's VCCO

- All pins of a bank share one output supply (VCCO). An output standard drives at its defined level only when the
  bank's VCCO is that level: LVCMOS33 needs a 3.3 V bank, LVCMOS18 a 1.8 V bank. Constraining LVCMOS33 on a 1.8 V
  bank either fails in the vendor DRC or, worse, produces a pin that drives 1.8 V into a 3.3 V receiver.
- Bank types limit VCCO. Families split banks into a high-performance type limited to low VCCO and a wide-range
  type that reaches 3.3 V (Kintex UltraScale HP/HR, PolarFire GPIO/HSIO); a 3.3 V standard cannot go in a
  low-voltage bank at any VCCO. The limits are family facts: `rules/target/<vendor>/<family>/io_banks.toml`.
- Read the bank of each pin and the bank type from the vendor tool (part/package pin report), and VCCO from the
  board schematic. Neither is a guess, and neither belongs in this framework (the board is not a tier).

## Differential standards sit on a P/N pair, constrained on the P pin

- A differential standard (LVDS, DIFF_SSTL ...) needs a true differential pair. On a single-ended pin it is
  either rejected or silently produces an unusable pin.
- Constrain the P pin; the tool places the N side. A differential standard constrained on the N pin, or a
  single-ended port placed on the N pin of a pair already used differentially, is a conflict.

## Every clock input is declared

- A clock input with no `create_clock` is not timed at all (see `timing-closure-basics.md`). Mark clock ports in
  the port list so the checker can require the declaration.

Provisional data is labelled `provisional` in the data files; confirm it against the vendor document or the tool
before relying on it, then remove the label.

See also: `timing-closure-basics.md`, `rules/oem/amd_vivado/timing_constraints.md` (constraints must be in the
fileset before the run), `rules/target/*/*/io_banks.toml`.
