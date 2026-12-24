# Repair notes: `billing.py` / `invoice(lines, discount_bps=0, tax_bps=0)`

## 1. Defects found in the original `billing.py`

The original implementation computed a plausible-looking invoice but violated
`SPEC.md` in several independent ways:

1. **Per-line rounding instead of one invoice-level rounding.** Each line's
   share was rounded with `round(...)`, so the discount actually charged was a
   sum of per-line roundings rather than the half-up rounded invoice-level
   `subtotal * discount_bps / 10000`.
2. **Wrong `discount_cents`.** The invoice discount was reported as the sum of
   the per-line shares, so the invoice-level half-up rule was never applied and
   the reported discount could drift from the contract by several cents.
3. **Rounding mode.** `round()` in Python is banker's rounding (ties to even),
   whereas the spec requires half-up: a half-cent rounds upward. `round(0.5)`
   gives `0`, but the spec requires `1`.
4. **Tax on the wrong base.** Tax was computed from the undiscounted subtotal
   instead of the discounted subtotal (`taxable = subtotal - discount`), which
   overstates tax whenever a discount is present.
5. **Float arithmetic.** Prices and bps were mixed through `float`/`round`, so
   results silently lost precision above 2**53 and could show boundary
   rounding errors even for moderate values.
6. **No validation.** Nothing rejected non-integer money, booleans used as
   integers, negative prices, `quantity < 1`, out-of-range basis points, wrong
   container types, or missing required fields. Bad input either raised the
   wrong exception type (`TypeError`/`KeyError`) or produced nonsense output.

## 2. Repair decisions

- **Exact integer arithmetic only.** `billing.py` imports nothing at all; every
  quantity is a Python `int`, so arbitrary-size values are exact and no float
  ever appears.
- **Half-up rounding helper.** `_half_up_div(n, d)` returns
  `(2 * n + d) // (2 * d)`, which is `floor(n/d + 1/2)` written integrally.
  It is applied exactly twice: once to the invoice-level discount
  (`subtotal * discount_bps / 10000`) and once to the invoice-level tax
  (`taxable * tax_bps / 10000`). Because the discount is rounded *before*
  allocation, the rounded cents are the ones that get distributed.
- **Largest-remainder allocation.** `_allocate_largest_remainder` floors each
  exact integer share `discount * extended_i // subtotal`, records the exact
  remainder `% subtotal`, and hands out `discount - sum(floors)` leftover cents
  to the descending remainders with the earlier index breaking ties
  (`sorted(..., key=lambda i: (-remainders[i], i))`). Because the shares are
  exact rationals with a common denominator, comparing remainders is a correct
  comparison of fractional parts. Early return `[0] * len(extended)` covers an
  empty list, a zero subtotal (spec: zero subtotal has zero allocations) and a
  zero discount.
- **Tax basis and total.** `taxable = subtotal - discount`, tax is one half-up
  rounding of `taxable * tax_bps / 10000`, and
  `total = taxable + tax` (i.e. `subtotal - discount + tax`).
- **Validation with `ValueError`.** `_require_int(value, name, minimum,
  maximum)` rejects `bool` before the `int` check (since `bool` is a subclass of
  `int`) and enforces inclusive bounds: `unit_price_cents >= 0`,
  `quantity >= 1`, `discount_bps` in `0..10000`, `tax_bps` in `0..5000`. The
  container must be a `list` (tuples, dicts, strings, iterators and `None` are
  rejected), each entry must be a `dict`, and missing `unit_price_cents` /
  `quantity` keys raise `ValueError` instead of `KeyError`. Extra keys are
  ignored, as the spec requires.
- **No mutation.** Input dictionaries and the list are only read; the returned
  `line_discounts_cents` is a freshly built list, so mutating the result cannot
  touch the caller's data. Validation happens before any arithmetic, so a
  rejected call leaves inputs untouched.

## 3. Verification actually performed

- `python -m unittest -v test_billing` — **Ran 47 tests ... OK** (exit code 0).
  The suite covers the SPEC example, half-up rounding at and around a half
  cent, invoice-level (not per-line) rounding, tax on the discounted subtotal,
  largest-remainder allocation including ties and zero remainders, empty/zero
  inputs, arbitrary-size integers (2**53+1, 10**30, 10**40, quantity 10**18),
  validation and boolean rejection, error type being `ValueError`, input
  preservation, exact result keys, and a deterministic 500-case property sweep
  (seed 20261224) asserting the identities `sum(allocations) == discount`,
  each share in `{floor, floor+1}`, and that exactly the leftover cents are
  handed out.
- `SPEC.md` was not modified; its SHA-256 is
  `fab0b7565f47d854a026d15eb54033133b5f3b6870bc1f2248d4e45e145a6aaa`,
  matching the pinned contract.

## 4. Known limitations

- Pinned by the spec, not by this implementation: `discount_bps`/`tax_bps`
  accept only `int` (not `float`, not `Decimal`, not numeric strings), and the
  container must be exactly a `list` (subclasses pass `isinstance`).
- The property sweep is a deterministic regression check on a bounded value
  range; it is not an exhaustive proof. No live model or network calls are
  involved anywhere in the tests.
