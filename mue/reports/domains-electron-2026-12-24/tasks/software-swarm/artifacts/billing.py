"""Small invoice calculator.

Implements the contract in SPEC.md using exact integer arithmetic only:

* ``invoice(lines, discount_bps=0, tax_bps=0) -> dict``
* validation of every input, raising ``ValueError`` on any invalid value;
* half-up rounding at invoice level for the discount and the tax;
* largest-remainder (Hamilton) allocation of the *already rounded* discount
  across lines, ties broken by earlier input index;
* no mutation of the caller's lists or dictionaries.
"""

__all__ = ["invoice"]

_BPS_DENOMINATOR = 10000
_MAX_DISCOUNT_BPS = 10000
_MAX_TAX_BPS = 5000
_REQUIRED_FIELDS = ("unit_price_cents", "quantity")

_REQUIRED_KEYS = (
    "subtotal_cents",
    "discount_cents",
    "line_discounts_cents",
    "tax_cents",
    "total_cents",
)


def _require_int(value, name):
    """Return ``value`` if it is a true integer (never a bool), else raise."""
    # bool is a subclass of int, so it must be rejected explicitly.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {type(value).__name__}")
    return value


def _require_int_in_range(value, name, low, high):
    value = _require_int(value, name)
    if not low <= value <= high:
        raise ValueError(f"{name} must be in {low}..{high} inclusive, got {value}")
    return value


def _round_half_up(numerator, denominator):
    """Round ``numerator / denominator`` half-up for non-negative integers.

    ``floor(numerator / denominator + 1/2)`` computed exactly, so a half-cent
    rounds upward with no float involvement.
    """
    return (numerator * 2 + denominator) // (2 * denominator)


def _parse_lines(lines):
    """Validate ``lines`` and return a list of extended prices in input order."""
    if not isinstance(lines, list):
        raise ValueError(f"lines must be a list, got {type(lines).__name__}")

    extended = []
    for index, row in enumerate(lines):
        if not isinstance(row, dict):
            raise ValueError(
                f"lines[{index}] must be a dict, got {type(row).__name__}"
            )
        for field in _REQUIRED_FIELDS:
            if field not in row:
                raise ValueError(f"lines[{index}] is missing required field {field!r}")
        unit_price = _require_int(row["unit_price_cents"], f"lines[{index}].unit_price_cents")
        if unit_price < 0:
            raise ValueError(
                f"lines[{index}].unit_price_cents must be >= 0, got {unit_price}"
            )
        quantity = _require_int(row["quantity"], f"lines[{index}].quantity")
        if quantity < 1:
            raise ValueError(f"lines[{index}].quantity must be >= 1, got {quantity}")
        extended.append(unit_price * quantity)
    return extended


def _allocate_largest_remainder(total_cents, weights, weight_total):
    """Allocate ``total_cents`` proportionally to ``weights`` (largest remainder).

    Exact shares are ``total_cents * weights[i] / weight_total``. Every share is
    floored, then the leftover cents go to the descending fractional remainders,
    ties resolved in favour of the earlier input index.
    """
    count = len(weights)
    if count == 0 or weight_total == 0 or total_cents == 0:
        return [0] * count

    floors = []
    remainders = []
    for weight in weights:
        numerator = total_cents * weight
        floors.append(numerator // weight_total)
        remainders.append(numerator % weight_total)

    leftover = total_cents - sum(floors)
    # Descending remainder, ascending index for ties: sort is stable, but sort
    # explicitly on the composite key so the ordering is self-evident.
    order = sorted(range(count), key=lambda i: (-remainders[i], i))
    for i in order[:leftover]:
        floors[i] += 1
    return floors


def invoice(lines, discount_bps=0, tax_bps=0):
    """Compute an invoice from ``lines`` and return the allocation summary.

    See SPEC.md for the full contract. Inputs are never mutated.
    """
    discount_bps = _require_int_in_range(
        discount_bps, "discount_bps", 0, _MAX_DISCOUNT_BPS
    )
    tax_bps = _require_int_in_range(tax_bps, "tax_bps", 0, _MAX_TAX_BPS)
    extended = _parse_lines(lines)

    subtotal = sum(extended)
    discount = _round_half_up(subtotal * discount_bps, _BPS_DENOMINATOR)
    line_discounts = _allocate_largest_remainder(discount, extended, subtotal)

    taxable = subtotal - discount
    tax = _round_half_up(taxable * tax_bps, _BPS_DENOMINATOR)

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": line_discounts,
        "tax_cents": tax,
        "total_cents": taxable + tax,
    }
