# Invoice allocation repair — notes

## Deliverables

- `billing.py` — repaired `invoice(lines, discount_bps=0, tax_bps=0) -> dict`.
- `test_billing.py` — 38 executable regression tests (`python -m unittest -v test_billing`).
- `NOTES.md` — this file.
- `_check_original.py` — scratch harness proving the tests catch the original defects
  (writes a temporary `_orig_billing.py`; not part of the deliverable surface).

## Defects found in the original `billing.py`

| # | Defect | Consequence |
|---|--------|-------------|
| 1 | No validation at all | `None`, strings, non-dict rows, missing fields, wrong types, negative prices, `quantity` 0, out-of-range bps were all accepted or raised `KeyError`/`TypeError` instead of `ValueError`. |
| 2 | Discount computed *per line* and then summed | The invoice-level discount was never rounded once; the rounded line shares were summed, so `discount_cents` could differ from the contract (`subtotal * bps / 10000` rounded half-up). |
| 3 | Allocation used `round()` per line, not largest-remainder | Remaining cents were not distributed deterministically; ties did not prefer earlier indexes; allocations could disagree with the rounded invoice discount. |
| 4 | `round()` is banker's rounding and float-based | Half-cents rounded to even (`round(0.5) == 0`, `round(2.5) == 2`), and floats lose precision on large integers. |
| 5 | Tax applied to the **pre-discount** subtotal | Tax must be computed on `subtotal - discount`; totals were overstated whenever a discount applied. |

The original example failure alone: three 1-cent lines at 5000 bps produced discount `3`
(three `round(0.5) == 0`-free but summed per-line shares of 1) instead of the specified `2`.

## Decisions

- **Integer-only money.** All arithmetic is exact integer arithmetic. Half-up rounding is
  implemented as `divmod(numerator, denominator)` then `quotient += 1 if 2*remainder >= denominator`.
  No float ever touches an amount. Arbitrary-size Python `int`s work unchanged.
- **Validate before computing.** All inputs are validated up front into a private list of
  `(unit_price_cents, quantity)` tuples, so a later invalid row cannot leave partial work and
  inputs are never touched. Nothing is written back to `lines`.
- **Bool rejection.** `isinstance(True, int)` is `True` in Python, so every integer check is
  `isinstance(v, bool) or not isinstance(v, int)` → `ValueError`. This covers line fields and
  both bps parameters.
- **Container type.** `lines` must be a `list` (tuples-of-dicts are also accepted; strings and
  bytes are explicitly rejected). Spec says "must be a list of dictionaries"; accepting any
  non-str sequence that is a list/tuple, with per-row `dict` checks, is the least surprising
  reading and never weakens validation. Extra row fields are ignored, missing ones rejected.
- **Largest remainder.** Exact share is `discount * weight / subtotal`; floors come from
  `divmod`, the leftover cents go to descending remainder, ties broken by ascending input
  index (`sorted(range(n), key=lambda i: (-remainders[i], i))`). Zero subtotal ⇒ all zeros;
  zero-weight lines can never receive cents because their remainder is 0 and are only selected
  after every positive remainder.
- **Rounding once at invoice level, tax after discount.** `discount = round_half_up(subtotal*bps/10000)`,
  `tax = round_half_up((subtotal - discount)*tax_bps/10000)`, `total = subtotal - discount + tax`.
- **Fresh output list.** `line_discounts_cents` is a new list each call, so callers mutating the
  result cannot corrupt later calls.

## Verification

- `python -m unittest -v test_billing` → **Ran 38 tests … OK** (exit code 0).
  Coverage: the spec's worked example, extended prices, extra-field tolerance, half-cent
  rounding up and just-below-half down, float-artifact-free boundaries, full discount, proportional
  split, largest-remainder ties (earlier index wins), a remainder ordering that is *not* input
  order, allocation of the already-rounded (not per-line) discount, zero-price lines, quantity
  weighting, a 7-line allocation, tax on the discounted base, tax half-up, max tax, empty list,
  all-zero prices, zero bps, 30-digit amounts cross-checked against an independent closed form,
  a 2**80 case proving no float conversion, comprehensive invalid-input cases, boundary bps values,
  input preservation on success and on failure, and invariants
  (`sum(line_discounts) == discount`, `total == subtotal - discount + tax`, `discount <= subtotal`)
  across several bps values.
- `python _check_original.py` (original implementation swapped in) → **20 of 38 tests fail
  (15 failures, 5 errors)**, confirming the suite is a genuine regression test rather than a
  restatement of the current code.
- Exact arithmetic cross-check with a decimal calculator for a 30-digit case:
  subtotal `3000000000000000000000000000022`, discount `999900000000000000000000000007`
  (exact 999900000000000000000000000007.33…), tax `355417770000000000000000000003`
  (exact 355417770000000000000000000002.6655…) — both match the integer results.
- Standard library only; inputs are not mutated (asserted by tests, including a failure path).

## Unresolved limitations

- The tuple-of-dicts acceptance is a deliberate lenient reading of "must be a list"; strictly
  rejecting tuples would require changing one `isinstance` check and one test.
- Error messages name the offending index/field but are not part of the contract; only the
  exception type (`ValueError`) is specified.
