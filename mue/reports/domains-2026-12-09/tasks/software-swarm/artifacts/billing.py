"""Integer-exact invoice allocation.

Implements the contract in ``SPEC.md``:

    invoice(lines, discount_bps=0, tax_bps=0) -> dict

All money arithmetic is exact integer arithmetic (no floats), so arbitrarily
large prices and quantities are supported.
"""

from __future__ import annotations

BPS_DENOMINATOR = 10000
MAX_DISCOUNT_BPS = 10000
MAX_TAX_BPS = 5000

RESULT_KEYS = (
    "subtotal_cents",
    "discount_cents",
    "line_discounts_cents",
    "tax_cents",
    "total_cents",
)


def _require_int(value, name):
    """Return ``value`` as a plain int, rejecting bools and non-integers."""
    if isinstance(value, bool):
        raise ValueError("%s must be an integer, not a bool" % (name,))
    if not isinstance(value, int):
        raise ValueError("%s must be an integer, got %r" % (name, type(value).__name__))
    # ``int`` subclasses (e.g. IntEnum) pass the check above; normalise to int
    # so the result never depends on a subclass's arithmetic overrides.
    return int(value)


def _require_bps(value, name, maximum):
    value = _require_int(value, name)
    if value < 0 or value > maximum:
        raise ValueError("%s must be in 0..%d, got %d" % (name, maximum, value))
    return value


def _round_half_up(numerator, denominator):
    """Round the exact rational ``numerator / denominator`` half-up (>= 0)."""
    if numerator < 0:  # pragma: no cover - guarded by callers
        raise ValueError("half-up rounding requires a non-negative numerator")
    return (2 * numerator + denominator) // (2 * denominator)


def _parse_lines(lines):
    """Validate ``lines`` and return a list of ``(unit_price, quantity)``."""
    if not isinstance(lines, list):
        raise ValueError("lines must be a list, got %r" % (type(lines).__name__,))
    parsed = []
    for index, row in enumerate(lines):
        if not isinstance(row, dict):
            raise ValueError("lines[%d] must be a dict, got %r" % (index, type(row).__name__))
        for field in ("unit_price_cents", "quantity"):
            if field not in row:
                raise ValueError("lines[%d] is missing required field %r" % (index, field))
        unit_price = _require_int(row["unit_price_cents"], "lines[%d].unit_price_cents" % index)
        quantity = _require_int(row["quantity"], "lines[%d].quantity" % index)
        if unit_price < 0:
            raise ValueError("lines[%d].unit_price_cents must be >= 0" % (index,))
        if quantity < 1:
            raise ValueError("lines[%d].quantity must be >= 1" % (index,))
        parsed.append((unit_price, quantity))
    return parsed


def _allocate(total, weights):
    """Largest-remainder allocation of ``total`` cents over ``weights``.

    Floors each exact share ``total * weight / sum(weights)`` and hands the
    remaining cents to the largest fractional remainders, ties going to the
    earliest index.  Returns a list of ints summing to ``total``.
    """
    weight_total = sum(weights)
    if total <= 0 or weight_total <= 0:
        return [0] * len(weights)
    floors = []
    remainders = []
    for weight in weights:
        numerator = total * weight
        floors.append(numerator // weight_total)
        remainders.append(numerator % weight_total)
    outstanding = total - sum(floors)
    # Stable sort: equal remainders keep input (index) order.
    order = sorted(range(len(weights)), key=lambda i: (-remainders[i], i))
    result = list(floors)
    for i in order[:outstanding]:
        result[i] += 1
    return result


def invoice(lines, discount_bps=0, tax_bps=0):
    """Price an invoice, returning integer cents for every component."""
    parsed = _parse_lines(lines)
    discount_bps = _require_bps(discount_bps, "discount_bps", MAX_DISCOUNT_BPS)
    tax_bps = _require_bps(tax_bps, "tax_bps", MAX_TAX_BPS)

    extended = [unit_price * quantity for unit_price, quantity in parsed]
    subtotal = sum(extended)

    discount = _round_half_up(subtotal * discount_bps, BPS_DENOMINATOR)
    line_discounts = _allocate(discount, extended)
    taxable = subtotal - discount
    tax = _round_half_up(taxable * tax_bps, BPS_DENOMINATOR)
    total = taxable + tax

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": line_discounts,
        "tax_cents": tax,
        "total_cents": total,
    }
