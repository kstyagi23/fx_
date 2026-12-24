# Invoice allocation repair — notes

## Defects found in the original `billing.py`

1. **Float arithmetic and banker's rounding.** The original computed the
   invoice discount and tax with true division (floats) and Python's built-in
   `round`, which rounds halves to even. `SPEC.md` requires half-up rounding
   (a half cent rounds upward) at invoice level. Floats also lose precision on
   large integer cent amounts.
2. **Per-line rounding instead of invoice-level rounding.** The original
   rounded each line's discount individually and then *summed* those rounded
   values to produce `discount_cents`. The spec requires rounding the invoice
   discount once, then allocating that already-rounded total proportionally by
   largest remainder. Per-line rounding and largest-remainder allocation
   disagree (e.g. three 1-cent lines at 5000 bps: spec gives discount 2 with
   allocations `[1, 1, 0]`, while rounding each line gives `[0, 0, 0]` and
   discount 0 or `[1, 1, 1]` depending on the rule).
3. **No largest-remainder allocation.** Fractional remaining cents were never
   distributed to descending remainders with ties going to earlier indexes;
   zero-price lines were not guaranteed zero allocations.
4. **Tax applied to the wrong base.** The original taxed the undiscounted
   subtotal. The spec says tax is computed on the discounted subtotal
   (`subtotal - discount`), rounded half-up once at invoice level.
5. **Missing validation.** No checks for `lines` being a list of dicts, for
   required fields `unit_price_cents` (int >= 0) and `quantity` (int >= 1),
   for rejecting booleans in integer positions, or for bounding
   `discount_bps` to 0..10000 and `tax_bps` to 0..5000. Invalid input raised
   `TypeError`/`KeyError` or was silently coerced instead of raising
   `ValueError`.
6. **No non-mutation guarantee.** Input dictionaries/lists must be left
   untouched; the rewrite treats them as read-only.

## Design decisions in the repaired `billing.py`

- **Exact integer arithmetic only.** No float conversion anywhere.
  Half-up rounding of `numerator / denominator` (both non-negative) is
  computed as `(2 * numerator + denominator) // (2 * denominator)`, which is
  `floor(n/d + 1/2)` exactly for arbitrarily large Python integers.
- **Validation helpers.** `_require_int` explicitly rejects `bool` (since
  `bool` subclasses `int`) and non-`int` values, raising `ValueError` with a
  descriptive message. `_require_int_in_range` adds the bps bounds.
  `discount_bps` and `tax_bps` are validated first, then `lines` is parsed by
  `_parse_lines`, which checks container types, required fields, ranges and
  computes extended prices (`unit_price_cents * quantity`) in input order.
  Extra fields are ignored. Missing fields, wrong container types, wrong
  element types and out-of-range values all raise `ValueError`.
- **Validation performs no mutation**; line dictionaries are only read.
- **Discount.** `discount_cents = round_half_up(subtotal * discount_bps, 10000)`.
  With `discount_bps <= 10000` the discount never exceeds the subtotal.
- **Allocation (`_allocate_largest_remainder`).** Exact share numerator
  `discount * extended[i]` over `subtotal`. Each line gets the floor
  `numerator // subtotal`; remainders are `numerator % subtotal`. Leftover
  cents (`discount - sum(floors)`, always `0 <= leftover < len(lines)`) go to
  indexes sorted by `(-remainder, index)`, so ties favour earlier input
  indexes. If there are no lines, or the subtotal is zero (which forces
  discount zero), all allocations are zero. Zero-price lines receive floor 0
  and remainder 0, so they only absorb a cent if leftover exceeds the number
  of positive-remainder lines — which cannot happen, because at most
  `count - 1` leftover cents exist and every positive-remainder line outranks
  a zero remainder.
- **Tax.** `taxable = subtotal - discount`;
  `tax_cents = round_half_up(taxable * tax_bps, 10000)`.
- **Result.** Returns a new dict with exactly the five required keys;
  `line_discounts_cents` is a fresh list in input order.

## Tests (`test_billing.py`)

Executable with `python -m unittest -v test_billing`; standard library only.

Coverage:

- `SpecExampleTests`: the spec's three 1-cent lines example, defaults,
  exact key set.
- `RoundingTests`: half-cent, just-below-half, just-above-half for discount
  and tax; maximum bps; tax base is the discounted subtotal; discount
  rounding to zero with nonzero bps.
- `AllocationTests`: largest-remainder order by descending remainder, ties to
  earlier indexes, multiple leftover cents, zero-price lines, quantity
  multiplication before allocation, single line, invoice-level vs per-line
  rounding.
- `ValidationTests`: non-list `lines`, non-dict lines, missing fields,
  wrong/negative/boolean `unit_price_cents`, zero/negative/boolean/non-int
  `quantity`, bad `discount_bps`/`tax_bps` (negative, above max, bool, float,
  string, None), boundary bps accepted, extra fields ignored, and that all
  errors are `ValueError` (not `TypeError`/`KeyError`).
- `ZeroValueTests`: empty line list and all-zero-price lines, including with
  nonzero bps: subtotal, discount, tax, total all zero and allocations all
  zero.
- `LargeIntegerTests`: exact results at 10**30 / 10**25+3 magnitudes that
  float arithmetic would corrupt.
- `InputPreservationTests`: deep-equality snapshot of inputs before and
  after calls, returned list is a distinct object, determinism across
  repeated calls.
- `OracleCrossCheckTests`: 400 deterministic pseudo-random cases checked
  against an independent reference implementation built on `fractions.Fraction`
  for exact shares/rounding and an explicit sorted-remainder allocation.

## Verification performed

- `python -m unittest -v test_billing` — 37 tests, all pass (observed).
- `SPEC.md` left unchanged; SHA-256
  `fab0b7565f47d854a026d15eb54033133b5f3b6870bc1f2248d4e45e145a6aaa`
  matches the pinned value.
- Manual spot checks: spec example; 2499 cents with 5000 bps tax -> tax 1250
  (half-up on 1249.5); 10**30-scale values; empty and all-zero invoices.
- `task_check` run against the pinned acceptance contract.

## Limitations

- Two read-only analysis subagents were spawned for contract audit and an
  adversarial test matrix; both hit the child request limit before producing
  a final report, so only their intermediate exact-arithmetic evidence was
  available. Their computed boundary facts (half-up at 4999/5000 of a cent,
  tax base, allocation remainders) agree with the implementation and the
  test oracle; all final verification above was re-run directly by the root.
- No external provider or network was used; everything is standard-library
  Python.
