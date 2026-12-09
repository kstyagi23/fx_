"""Small invoice calculator.

Contract (see SPEC.md):

    invoice(lines, discount_bps=0, tax_bps=0) -> dict

All arithmetic is exact integer arithmetic.  No float conversion is ever
performed, so arbitrary-size Python integers are supported and the two
rounding steps (invoice discount, invoice tax) are true half-up roundings.
"""

__all__ = ["invoice"]

# Bounds from the specification.
_DISCOUNT_MAX_BPS = 10000
_TAX_MAX_BPS = 5000
_BPS_DENOMINATOR = 10000


def _require_int(value, name):
    """Return ``value`` if it is a genuine int (not bool), else raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            "%s must be an integer (bool is not accepted), got %r"
            % (name, type(value).__name__)
        )
    return value


def _require_bounded_int(value, name, minimum, maximum):
    _require_int(value, name)
    if value < minimum or value > maximum:
        raise ValueError(
            "%s must be in %d..%d, got %d" % (name, minimum, maximum, value)
        )
    return value


def _round_half_up(numerator, denominator):
    """Round ``numerator / denominator`` half-up, exactly, for non-negative ints.

    Uses the identity ``floor((2n + d) / 2d)`` for non-negative ``n`` and
    positive ``d``; this is flooring half-up without any floating point.
    """
    return (2 * numerator + denominator) // (2 * denominator)


def _validate_lines(lines):
    """Validate ``lines`` and return a list of ``(unit_price, quantity)`` pairs.

    The input is only read, never modified.
    """
    if not isinstance(lines, list):
        raise ValueError(
            "lines must be a list of dicts, got %r" % (type(lines).__name__,)
        )
    parsed = []
    for index, row in enumerate(lines):
        if not isinstance(row, dict):
            raise ValueError(
                "lines[%d] must be a dict, got %r" % (index, type(row).__name__)
            )
        if "unit_price_cents" not in row:
            raise ValueError("lines[%d] is missing 'unit_price_cents'" % (index,))
        if "quantity" not in row:
            raise ValueError("lines[%d] is missing 'quantity'" % (index,))
        unit_price = row["unit_price_cents"]
        quantity = row["quantity"]
        _require_int(unit_price, "lines[%d]['unit_price_cents']" % (index,))
        _require_int(quantity, "lines[%d]['quantity']" % (index,))
        if unit_price < 0:
            raise ValueError(
                "lines[%d]['unit_price_cents'] must be >= 0, got %d"
                % (index, unit_price)
            )
        if quantity < 1:
            raise ValueError(
                "lines[%d]['quantity'] must be >= 1, got %d" % (index, quantity)
            )
        parsed.append((unit_price, quantity))
    return parsed


def _allocate(amount, weights):
    """Allocate ``amount`` cents over ``weights`` by largest remainder.

    Every weight is a non-negative int, ``amount`` is a non-negative int and
    ``sum(weights) > 0``.  Each share floor(exact) is granted first, then the
    remaining cents go one at a time to the largest fractional remainders,
    ties broken by the earlier input index.
    """
    total_weight = sum(weights)
    if total_weight == 0 or amount == 0:
        return [0] * len(weights)

    shares = []
    remainders = []
    for weight in weights:
        share, remainder = divmod(amount * weight, total_weight)
        shares.append(share)
        remainders.append(remainder)

    leftover = amount - sum(shares)
    if leftover:
        # Descending remainder; ascending index for ties (Python's sort is
        # stable, and the key makes the index tie-break explicit).
        order = sorted(
            range(len(weights)), key=lambda index: (-remainders[index], index)
        )
        for index in order[:leftover]:
            shares[index] += 1
    return shares


def invoice(lines, discount_bps=0, tax_bps=0):
    """Compute an invoice breakdown from ``lines``.

    Returns a dict with keys ``subtotal_cents``, ``discount_cents``,
    ``line_discounts_cents``, ``tax_cents`` and ``total_cents``.
    Raises ValueError for any invalid input, without mutating the inputs.
    """
    parsed = _validate_lines(lines)
    _require_bounded_int(discount_bps, "discount_bps", 0, _DISCOUNT_MAX_BPS)
    _require_bounded_int(tax_bps, "tax_bps", 0, _TAX_MAX_BPS)

    extended = [unit_price * quantity for unit_price, quantity in parsed]
    subtotal = sum(extended, 0)

    # Invoice-level discount, rounded half-up exactly once.
    discount = _round_half_up(subtotal * discount_bps, _BPS_DENOMINATOR)
    line_discounts = _allocate(discount, extended)

    # Tax on the already-discounted subtotal, rounded half-up once at
    # invoice level.
    taxable = subtotal - discount
    tax = _round_half_up(taxable * tax_bps, _BPS_DENOMINATOR)

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": line_discounts,
        "tax_cents": tax,
        "total_cents": taxable + tax,
    }
