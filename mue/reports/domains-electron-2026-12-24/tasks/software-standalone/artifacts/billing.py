"""Invoice calculator implementing the contract in SPEC.md.

All arithmetic is performed on Python integers; no float conversion is used
anywhere, so arbitrary-size integers are handled exactly.
"""

__all__ = ["invoice"]


def _require_int(value, name, minimum, maximum):
    """Validate an integer (rejecting bool) within an inclusive range."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            "%s must be an integer, got %s" % (name, type(value).__name__)
        )
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            raise ValueError("%s must be >= %d, got %d" % (name, minimum, value))
        raise ValueError(
            "%s must be in %d..%d, got %d" % (name, minimum, maximum, value)
        )
    return value


def _half_up_div(numerator, denominator):
    """Round numerator / denominator half-up for non-negative integers."""
    # floor((numerator + denominator / 2) / denominator), kept integral.
    return (2 * numerator + denominator) // (2 * denominator)


def _allocate_largest_remainder(discount, extended, subtotal):
    """Split ``discount`` cents proportionally to ``extended`` prices.

    Uses the largest-remainder (Hamilton) method on the exact rational shares:
    floor every share, then hand the leftover cents to the largest fractional
    remainders, ties going to the earlier input index.
    """
    count = len(extended)
    if count == 0 or subtotal == 0 or discount == 0:
        return [0] * count
    floors = [0] * count
    remainders = [0] * count
    for index, price in enumerate(extended):
        product = discount * price
        floors[index] = product // subtotal
        remainders[index] = product % subtotal
    leftover = discount - sum(floors)
    # Order: largest remainder first, earlier index breaks ties.
    order = sorted(range(count), key=lambda i: (-remainders[i], i))
    for index in order[:leftover]:
        floors[index] += 1
    return floors


def invoice(lines, discount_bps=0, tax_bps=0):
    """Compute discount, tax and total allocation for an invoice.

    See SPEC.md for the full contract. Inputs are never mutated.
    """
    if not isinstance(lines, list):
        raise ValueError(
            "lines must be a list, got %s" % type(lines).__name__
        )
    discount_bps = _require_int(discount_bps, "discount_bps", 0, 10000)
    tax_bps = _require_int(tax_bps, "tax_bps", 0, 5000)

    extended = []
    for index, row in enumerate(lines):
        if not isinstance(row, dict):
            raise ValueError(
                "lines[%d] must be a dict, got %s" % (index, type(row).__name__)
            )
        if "unit_price_cents" not in row:
            raise ValueError("lines[%d] is missing unit_price_cents" % index)
        if "quantity" not in row:
            raise ValueError("lines[%d] is missing quantity" % index)
        price = _require_int(
            row["unit_price_cents"],
            "lines[%d].unit_price_cents" % index,
            0,
            None,
        )
        quantity = _require_int(
            row["quantity"], "lines[%d].quantity" % index, 1, None
        )
        extended.append(price * quantity)

    subtotal = sum(extended)

    # Round the invoice-level discount half-up once, before allocating it.
    discount = _half_up_div(subtotal * discount_bps, 10000)
    allocations = _allocate_largest_remainder(discount, extended, subtotal)

    taxable = subtotal - discount
    tax = _half_up_div(taxable * tax_bps, 10000)
    total = taxable + tax

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": allocations,
        "tax_cents": tax,
        "total_cents": total,
    }
