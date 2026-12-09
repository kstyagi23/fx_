"""Invoice allocation calculator (see SPEC.md).

Integer-only money arithmetic:

* extended price = unit_price_cents * quantity
* subtotal       = sum of extended prices
* discount       = round_half_up(subtotal * discount_bps / 10000)
* line shares    = largest-remainder split of the *rounded* discount
* tax            = round_half_up((subtotal - discount) * tax_bps / 10000)
* total          = subtotal - discount + tax

Rounding half-up is done with exact integer arithmetic; no floats are used and
arbitrary-size Python integers are supported. Inputs are never mutated.
"""

_ALLOWED_KEYS = {"unit_price_cents", "quantity"}


def _require_int(value, name):
    """Return ``value`` if it is an int and not a bool, else raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%s must be an int (got %r)" % (name, type(value).__name__))
    return value


def _round_half_up(numerator, denominator):
    """Round the non-negative fraction numerator/denominator half-up (exact)."""
    # numerator and denominator are non-negative ints with denominator > 0.
    quotient, remainder = divmod(numerator, denominator)
    if 2 * remainder >= denominator:
        quotient += 1
    return quotient


def _validate_lines(lines):
    """Validate ``lines`` and return a list of (unit_price_cents, quantity)."""
    if isinstance(lines, (str, bytes, bytearray)) or not isinstance(lines, (list, tuple)):
        raise ValueError("lines must be a list of dicts")
    parsed = []
    for index, row in enumerate(lines):
        if not isinstance(row, dict):
            raise ValueError("lines[%d] must be a dict" % index)
        missing = _ALLOWED_KEYS.difference(row)
        if missing:
            raise ValueError(
                "lines[%d] missing required field(s): %s"
                % (index, ", ".join(sorted(missing)))
            )
        unit_price = _require_int(row["unit_price_cents"], "lines[%d].unit_price_cents" % index)
        quantity = _require_int(row["quantity"], "lines[%d].quantity" % index)
        if unit_price < 0:
            raise ValueError("lines[%d].unit_price_cents must be >= 0" % index)
        if quantity < 1:
            raise ValueError("lines[%d].quantity must be >= 1" % index)
        parsed.append((unit_price, quantity))
    return parsed


def _require_bps(value, name, upper):
    _require_int(value, name)
    if value < 0 or value > upper:
        raise ValueError("%s must be in 0..%d" % (name, upper))
    return value


def _allocate(total, weights):
    """Split ``total`` cents proportionally to ``weights`` (largest remainder).

    Zero total or a zero weight sum yields all-zero allocations. Remaining
    cents go to descending fractional remainders; ties prefer earlier indexes.
    """
    count = len(weights)
    if total == 0:
        return [0] * count
    weight_sum = sum(weights)
    if weight_sum == 0:
        return [0] * count
    shares = []
    remainders = []
    for weight in weights:
        share, remainder = divmod(total * weight, weight_sum)
        shares.append(share)
        remainders.append(remainder)
    leftover = total - sum(shares)
    order = sorted(range(count), key=lambda i: (-remainders[i], i))
    for index in order[:leftover]:
        shares[index] += 1
    return shares


def invoice(lines, discount_bps=0, tax_bps=0):
    """Allocate an invoice-level discount and tax across ``lines``.

    Returns a dict with ``subtotal_cents``, ``discount_cents``,
    ``line_discounts_cents`` (input order), ``tax_cents`` and ``total_cents``.
    Raises ``ValueError`` for any invalid input; inputs are not mutated.
    """
    parsed = _validate_lines(lines)
    discount_bps = _require_bps(discount_bps, "discount_bps", 10000)
    tax_bps = _require_bps(tax_bps, "tax_bps", 5000)

    extended = [unit_price * quantity for unit_price, quantity in parsed]
    subtotal = sum(extended)

    discount = _round_half_up(subtotal * discount_bps, 10000)
    line_discounts = _allocate(discount, extended)

    taxable = subtotal - discount
    tax = _round_half_up(taxable * tax_bps, 10000)

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": line_discounts,
        "tax_cents": tax,
        "total_cents": taxable + tax,
    }
