"""Small invoice calculator; repair against SPEC.md."""


def invoice(lines, discount_bps=0, tax_bps=0):
    subtotal = sum(row["unit_price_cents"] * row["quantity"] for row in lines)
    shares = [
        round(row["unit_price_cents"] * row["quantity"] * discount_bps / 10000)
        for row in lines
    ]
    discount = sum(shares)
    tax = round(subtotal * tax_bps / 10000)
    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": shares,
        "tax_cents": tax,
        "total_cents": subtotal - discount + tax,
    }
