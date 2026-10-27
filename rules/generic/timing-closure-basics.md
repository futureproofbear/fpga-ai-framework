# Timing closure basics (vendor-agnostic)

## The gate: a build is not done until timing is verified MET

Most FPGA toolchains will produce and let you program a **timing-failing bitstream** without
refusing. "Build completed", "bitstream written", and "device programmed" are not evidence the
design is correct. The build script itself must parse the timing report and refuse on a violation.

**Verify timing MET before treating any on-hardware misbehaviour as a logic/firmware bug.** A timing
violation mimics a functional bug perfectly — intermittent wrong data, a state machine that
occasionally takes an impossible transition, a counter that skips. Debugging the logic while the
real cause is a negative-slack path wastes the entire debug cycle.

Check BOTH:
- **Setup** (max-delay / WNS): the path is too slow for the clock period.
- **Hold** (min-delay / WHS): the path is too fast relative to clock skew. Hold violations are not
  fixable by lowering the clock frequency, and are often ignored by a gate that only reads a setup
  summary.

## Gates fail silently in two specific ways — design against both

1. **A missing report reads as zero violations.** A gate that greps a report file for violation
   lines returns "clean" when the file doesn't exist because the run died early. Require the report
   to EXIST and be fresh (mtime at/after this run's start), not merely to lack a bad line.
2. **A stale report from a previous successful run gets re-validated.** Delete timing artifacts at
   the top of the build script, so the gate can only ever grade this run's own output.

Generalized: **a gate must require positive evidence, never the absence of a match.** Require a
minimum parsed-row count, an explicit clean marker, and a fresh timestamp.

## Constraints are the contract — an unconstrained path is an ungraded path

- Every clock must be declared (`create_clock`), and every derived clock either auto-inferred by the
  tool from a recognized clock-generator primitive or explicitly declared (`create_generated_clock`).
  A clock the tool doesn't know about is not timed at all — silently, not as an error.
- I/O paths need `set_input_delay`/`set_output_delay` against the real board timing, or the tool is
  grading against an assumption rather than reality.
- Asynchronous crossings need explicit exceptions — see `cdc-guidelines.md`. Note that
  `set_false_path` on a path that genuinely needs to close is not a fix; it is hiding the failure.
- Multicycle paths (`set_multicycle_path`) must be applied consistently to BOTH setup and hold, or
  the default hold relationship relative to the unmodified setup edge produces a constraint that
  doesn't match the intent.

## Reading a failing path before changing anything

Before restructuring RTL, look at what the report actually says the path is:
- **Logic levels** — many levels of combinational logic between registers means the fix is
  pipelining or restructuring the expression, not a placement/routing hint.
- **Net delay dominant** — routing/congestion or high fanout, addressed by physical measures
  (fanout replication, placement constraints, floorplanning) rather than logic changes.
- **Clock skew / uncertainty dominant** — often a clocking-architecture issue (crossing clock
  regions, an unbalanced clock tree) rather than a datapath issue.
- **The path crosses a domain boundary** — the fix is a proper synchronizer plus the right
  exception, not more pipelining.

Fixing a routing-bound path by adding pipeline stages (or a logic-bound path by tweaking placement)
wastes a full build cycle. The report tells you which one it is.

## Common structural fixes, roughly in order of cost

1. **Pipeline the critical path** (register the intermediate result). Cheapest and most effective
   for logic-bound paths; costs latency, which the surrounding design must tolerate.
2. **Reduce fanout** — replicate a high-fanout driver so each copy drives a smaller, more local set.
3. **Retiming / register balancing** — let the tool move registers across logic (a synthesis
   option in most toolchains) when the logic is unevenly distributed between stages.
4. **Restructure the computation** — e.g. a balanced adder tree instead of a linear chain; move a
   wide multiply into a dedicated DSP primitive rather than fabric logic.
5. **Floorplan / placement constraints** — last resort; brittle across tool versions and design
   changes, and a maintenance burden. Reach for it only when the design is otherwise final.

## Measure before you spend a build

A synthesis-through-implementation run is expensive (tens of minutes to hours). Do not spend one on
a bottleneck you inferred rather than measured — read the actual critical path from the report, and
when a number and a mechanism disagree, chase the disagreement rather than picking one.

Corollary: do not report a timing margin hand-parsed from an intermediate file mid-build. Wait for
the tool's own final timing analysis; intermediate numbers have, in practice, been off by orders of
magnitude from the real result.


## Runtime configurability has a timing cost — spend it deliberately

A value held in a writable register is not free where a constant would have been. A constant folds
into the logic that consumes it; a live register value does not, and the difference lands squarely on
the critical path:

- A **comparator against a constant** collapses to a few LUTs. The same comparator against a
  register value keeps the full arithmetic — and if the consuming logic computes something like
  `count < limit - 1`, the subtract stays in the path too.
- Synthesis will happily place that combination on a **synchronous reset/clear pin** of the
  registers it controls, which is easy to miss when reading a failing path: the endpoint looks like
  a reset, not like arithmetic.

Before making a parameter runtime-writable, ask what the knob actually buys. If the safe values are
already constrained to a small set by the surrounding design, a **build-time parameter is strictly
better**: it folds away, it removes a class of illegal runtime values, and it cannot drift out of
sync with the logic that assumes it. Where the toolchain can share one parameter between the RTL/
block design and the driver/firmware, use that mechanism so the two cannot disagree.

**A live per-element enable inside a linear (XOR) update stops it flattening.** A CRC/LFSR/parity
update over N bits is linear, so with every input present synthesis collapses it to a shallow XOR
tree no matter how the RTL loop is written. Gate each byte with a live `keep`/enable and every byte's
step sits behind a mux on the previous step — the serial chain survives. Measured on an UltraScale
-2 part (CRC-32, place + route at 250 MHz): keep tied to all-ones, 32 B/beat **+1.31 ns, 5 levels**
and 64 B/beat **+1.10 ns, 5 levels**; the same module with `keep` a live port, 16 B/beat
**−5.96 ns, 24 levels** and 64 B/beat **−38.1 ns, 96 levels**. Tie the enable to a constant where the
bus is always full, and handle a partial last beat separately (zero-fill + length correction, or a
narrow tail path). An out-of-context timing check of such a module must use the enable the real
instances use — with the port left live it reports a failure the design does not have.

Conversely, if the knob is genuinely needed, register the derived value (compute `limit - 1` once
into a register) rather than recomputing it combinationally every cycle.

## Three cheap fixes that keep recurring (measured)

Measured 2026-10, place + route at 180 MHz on an UltraScale -2 part; each fix re-benched bit-exact:
- **Derive from configuration one clock after latching it.** Computing job counts from the config
  INPUTS (min / multiply / compare) in the same clock that `start` latches them put that arithmetic
  on the critical path (−0.029 ns). Latch the raw values on `start`, derive the counts in the next
  clock: +0.960 ns. Costs one clock of start-up latency per job.
- **Split an address generator into one step per clock.** `index × stride` → address →
  `min(tiles to the next 4 KB boundary, tiles to the ring end, tiles left)` → counter update in one
  clock was 23 logic levels, −2.58 ns. As a four-step sequence (base, address, burst size, issue) it
  met (+0.020 ns, together with the next fix in the same module). Check that the slower issue rate
  still keeps up with the bursts it generates.
- **Register a block-RAM output before arithmetic.** A BRAM read (three cascaded RAMB36) feeding a
  variable shift + round + saturate in the same clock failed by −1.17 ns and −0.92 ns in two modules;
  one register after the RAM output fixed both (+0.020 / +0.285). BRAM clock-to-out plus cascade
  routing leaves little of the period for logic. In a pipeline that stalls as a whole on one enable,
  the extra stage costs only a clock of latency -- no skid-buffer or FIFO-slack change.

See also: `hdl-style.md` (register outputs, pipeline discipline), `cdc-guidelines.md` (crossings and
their exceptions), and your OEM tier's `timing_constraints.md` for vendor-specific constraint syntax
and gate mechanics.
