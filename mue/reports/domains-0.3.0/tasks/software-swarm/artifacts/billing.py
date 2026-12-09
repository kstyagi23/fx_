"""Small invoice calculator.

Implements the contract in SPEC.md:

    invoice(lines, discount_bps=0, tax_bps=0) -> dict

All money arithmetic is exact integer arithmetic (no float conversion), so
arbitrary-size Python integers are supported.  The invoice-level discount is
rounded half-up once, and that *already rounded* amount is then allocated to
the lines with the largest-remainder method.  Tax is applied once to the
discounted subtotal, again rounding half-up.
"""

__all__ = ["invoice"]

_DISCOUNT_MAX_BPS = 10000
_TAX_MAX_BPS = 5000
_BPS_DENOMINATOR = 10000


def _require_plain_int(value, name):
    """Return ``value`` if it is an int and not a bool, else raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%s must be an integer, got %r" % (name, value))
    return value


def _require_bps(value, name, maximum):
    value = _require_plain_int(value, name)
    if value < 0 or value > maximum:
        raise ValueError("%s must be in 0..%d, got %r" % (name, maximum, value))
    return value


def _round_half_up(numerator, denominator):
    """Round the exact non-negative rational ``numerator / denominator`` half-up.

    ``(2n + d) // (2d)`` equals ``floor(n/d + 1/2)`` for non-negative integers,
    which is exactly "a half-cent rounds upward" without any float step.
    """
    return (2 * numerator + denominator) // (2 * denominator)


def _extended_prices(lines):
    """Validate ``lines`` and return the list of extended prices (input order)."""
    if isinstance(lines, (str, bytes, bytearray)) or not isinstance(lines, list):
        raise ValueError("lines must be a list of dictionaries, got %r" % (type(lines),))

    extended = []
    for index, row in enumerate(lines):
        if not isinstance(row, dict):
            raise ValueError("lines[%d] must be a dictionary" % index)

        for field in ("unit_price_cents", "quantity"):
            if field not in row:
                raise ValueError("lines[%d] is missing required field %r" % (index, field))

        unit_price = _require_plain_int(row["unit_price_cents"], "lines[%d].unit_price_cents" % index)
        quantity = _require_plain_int(row["quantity"], "lines[%d].quantity" % index)

        if unit_price < 0:
            raise ValueError(
                "lines[%d].unit_price_cents must be >= 0, got %r" % (index, unit_price)
            )
        if quantity < 1:
            raise ValueError("lines[%d].quantity must be >= 1, got %r" % (index, quantity))

        extended.append(unit_price * quantity)

    return extended


def _allocate(amount, weights, total_weight):
    """Largest-remainder allocation of ``amount`` across ``weights``.

    Every share is ``floor(amount * weight / total_weight)``; leftover cents go
    one each to the largest fractional remainders, ties broken by earlier input
    index.  A zero total weight yields zero allocations.
    """
    count = len(weights)
    if amount == 0 or total_weight == 0:
        return [0] * count

    shares = []
    remainders = []
    for weight in weights:
        exact = amount * weight
        shares.append(exact // total_weight)
        remainders.append(exact % total_weight)

    leftover = amount - sum(shares)
    if leftover > 0:
        # Descending remainder, ascending index: the stable sort on -index
        # alone is not enough, so order explicitly by both keys.
        order = sorted(range(count), key=lambda i: (-remainders[i], i))
        for index in order[:leftover]:
            shares[index] += 1

    return shares


def invoice(lines, discount_bps=0, tax_bps=0):
    """Return the invoice breakdown for ``lines``; see SPEC.md for the contract."""
    # Validate rates first so bad rates fail even for an empty ``lines``.
    discount_bps = _require_bps(discount_bps, "discount_bps", _DISCOUNT_MAX_BPS)
    tax_bps = _require_bps(tax_bps, "tax_bps", _TAX_MAX_BPS)
    extended = _extended_prices(lines)

    subtotal = sum(extended, 0)
    discount = _round_half_up(subtotal * discount_bps, _BPS_DENOMINATOR)
    allocations = _allocate(discount, extended, subtotal)

    taxable = subtotal - discount
    tax = _round_half_up(taxable * tax_bps, _BPS_DENOMINATOR)
    total = taxable + tax

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": allocations,
        "tax_cents": tax,
        "total_cents": total,
    }
