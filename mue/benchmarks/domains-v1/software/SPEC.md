# Invoice allocation repair

Repair the existing `billing.py`, exposing:

```python
invoice(lines, discount_bps=0, tax_bps=0) -> dict
```

- `lines` must be a list of dictionaries. Each dictionary must contain
  `unit_price_cents` (integer >= 0) and `quantity` (integer >= 1).
  Extra dictionary fields are ignored.
- `discount_bps` is an integer in 0..10000 inclusive; `tax_bps` is an integer
  in 0..5000 inclusive. Reject booleans wherever integers are required.
- Every invalid input, including a missing required field or wrong container
  type, must raise `ValueError`, without changing the inputs.
- Empty lists and zero-price lines are valid. Support arbitrary-size Python
  integers without float conversion.
- A line's extended price is unit price times quantity. The subtotal is their sum.
- Round the invoice-level discount `subtotal * discount_bps / 10000` half-up
  to whole cents (a half-cent rounds upward).
- Allocate this **already rounded** discount proportionally to line extended
  prices using the largest-remainder method: floor each exact share, then give
  remaining cents to descending fractional remainders. Ties go to earlier
  input indexes. A zero subtotal has zero allocations.
- Tax the discounted subtotal, rounding `taxable * tax_bps / 10000` half-up
  once at invoice level.
- Return exactly these keys:
  `subtotal_cents`, `discount_cents`, `line_discounts_cents` (list, input order),
  `tax_cents`, `total_cents`.
- Do not mutate input lists or dictionaries. Use only the standard library.

Example: three 1-cent lines, 5000 bps discount, zero tax have subtotal 3,
discount 2, allocations `[1,1,0]`, tax 0, and total 1.

Deliver `billing.py`, executable `test_billing.py`, and `NOTES.md`.
Run the tests with `python -m unittest -v test_billing`.
Cover rounding, proportional allocation and ties, validation, zero values,
large integers, and input preservation.
