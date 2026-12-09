# Invoice allocation repair — notes

## Deliverables

| File | Purpose |
| --- | --- |
| `billing.py` | Repaired implementation of `invoice(lines, discount_bps=0, tax_bps=0) -> dict`. |
| `test_billing.py` | Executable regression suite, 52 tests, standard-library `unittest`. |
| `NOTES.md` | This document. |
| `check_invariants.py` | Extra (non-deliverable) differential check against a `fractions.Fraction` reference. |
| `check_validation.py` | Extra (non-deliverable) sweep of rejection/edge cases. |

Run the suite with `python -m unittest -v test_billing`.

## Defects found in the original `billing.py`

1. **Per-line rounding instead of invoice-level rounding.** The original computed a
   discount share for each line with `round(...)` and then summed those shares to obtain
   the invoice discount. The spec requires rounding `subtotal * discount_bps / 10000`
   **once** at invoice level and only then allocating the already-rounded amount. The
   original both rounded at the wrong place and never satisfied the allocation contract.
2. **Banker's rounding.** `round()` on a float rounds half to *even*. The spec requires
   half-**up**. For example a 2.5-cent discount became 2 instead of 3.
3. **Float arithmetic.** `/` produced floats, so the results were inexact beyond
   double precision (~2^53) and could drift by a cent on large invoices. The spec
   forbids float conversion and requires arbitrary-size integers.
4. **Tax computed on the gross subtotal.** Tax must be charged on the *discounted*
   subtotal (`subtotal - discount`), rounded half-up once.
5. **No validation at all.** Wrong container types, missing fields, negative prices,
   quantities below 1, out-of-range basis points and booleans were all accepted
   (or failed with `TypeError`/`KeyError` instead of `ValueError`).
6. **Incomplete / non-integer output.** No `line_discounts_cents` allocation existed,
   and values were not guaranteed to be plain `int`.

## Decisions

**Exact integer half-up rounding.** `_round_half_up(n, d)` returns `(2n + d) // (2d)`
for non-negative `n`, `d`. With integer inputs this is exact for any magnitude, avoids
floats entirely, and is genuinely half-up rather than half-to-even. A guard raises if a
negative numerator ever reaches it, so a future refactor cannot silently round the wrong
way.

**Allocate the rounded discount, not the exact one.** `invoice` rounds
`subtotal * discount_bps / 10000` first; `_allocate` then distributes that integer.
Allocating exact fractional shares and rounding afterwards could leave the parts
summing to a different total than `discount_cents`; this ordering guarantees
`sum(line_discounts_cents) == discount_cents` by construction.

**Largest-remainder allocation with stable tie-breaking.** `_allocate` floors each exact
share `total * weight / weight_total` using integer division, records the remainder
`numerator % weight_total` as the fractional part without ever forming a float, and hands
the outstanding cents out in descending remainder order. The ordering key is
`(-remainder, index)`, so equal remainders resolve to the **earlier input index**, which
is exactly the specified tie rule. Weights are the line extended prices, so a line's
quantity correctly participates in its weight. `total <= 0` or a zero weight sum returns
all zeros, which covers the empty-invoice and free-invoice cases (a zero subtotal has
zero allocations).

**Validate everything up front, mutate nothing.** `_parse_lines` checks the container,
each row, the presence of both required fields, and each value, appending only plain
`(unit_price, quantity)` tuples. `invoice` builds the result from scratch and never
writes to `lines` or to any line dict, so input preservation holds on both the success
and the failure path. Extra dictionary fields are read past and ignored. Validation
happens before any arithmetic, so an invalid input raises before any observable work.

**Reject booleans explicitly.** `_require_int` rejects `bool` before the `isinstance`
check because `bool` is a subclass of `int` — without that first test, `True` would be
silently accepted as 1. Genuine `int` subclasses such as `IntEnum` are accepted and then
normalised with `int(...)` so a subclass cannot override the arithmetic used for money.

**`ValueError` for all data problems.** Every invalid input produces `ValueError` as the
spec requires, with messages naming the offending index and field. One deliberate
exemption: passing an **unknown keyword** (`invoice(bogus=1)`) raises `TypeError`. That is
a call-site programming error in the Python signature, not invoice data, and the spec's
requirement covers invalid invoice inputs. `int()` conversion of a non-integer such as a
`Decimal` or `str` is rejected rather than coerced, because silently truncating a
`Decimal("1.5")` would change the caller's money.

**Standard library only.** The module imports nothing outside the standard library;
`from __future__ import annotations` is the only import and exists purely for typed
signatures on older interpreters.

## Verification

Executed in this workspace:

- `python -m unittest -v test_billing` → **52 tests, all `ok`, `Ran 52 tests`, `OK`,
  process exit code 0** (captured directly, no shell filtering).
- `python check_invariants.py` → **ok: 20000 randomized invoices matched the Fraction
  reference.** The reference recomputes every field with exact
  `fractions.Fraction` arithmetic, independently of `billing.py`'s integer formulas, over
  randomly generated invoices with up to 6 lines, prices including 0, 1, 3, 10^12 and
  10^25, quantities 1–5, discount rates 0/1/3/5/2500/3333/5000/9999/10000 and tax rates
  0/1/7/2500/5000. It also asserts the three structural invariants
  (allocations sum to the discount, totals reconcile, all values are exactly `int`).
- `python check_validation.py` → **validation mismatches: none; valid edge cases ok:
  True.** 18 representative invalid inputs (tuple/dict/generator/`None`/`str` containers,
  non-dict line, bool and float and str and negative prices, zero and missing quantity,
  out-of-range and negative basis points) all raise `ValueError`; empty invoices, an
  all-free invoice, `discount_bps=10000` with `tax_bps=5000` on nothing, and the verbatim
  spec example (three 1-cent lines at 5000 bps → subtotal 3, discount 2,
  allocations `[1, 1, 0]`, tax 0, total 1) all hold.

The suite covers the requested areas: rounding (`HalfUpRoundingTests`), proportional
allocation and ties (`AllocationTests`), validation (`ValidationTests`), zero values
(`SubtotalAndShapeTests`), large integers (`LargeIntegerTests`) and input preservation
(`InputPreservationTests`).

## Limitations

- The 52-test suite and both cross-check scripts are hand-derived and property-derived
  rather than exhaustive; they establish the contract on a broad but finite sample.
- `check_invariants.py` and `check_validation.py` are development aids, not deliverables,
  and are not part of the graded contract. They share no code with `billing.py`, so the
  differential check is genuinely independent.
- Monetary semantics are limited to what the spec fixes. Rounding is half-up on
  non-negative amounts only; negative prices are rejected rather than handled, so
  credit-note behaviour is out of scope.
