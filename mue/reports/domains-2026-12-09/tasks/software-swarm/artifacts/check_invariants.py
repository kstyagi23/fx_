"""Independent cross-check of billing.invoice against a Fraction reference."""
import random
from fractions import Fraction

from billing import invoice


def ref_round(n, d):
    # half-up on non-negative rationals using exact arithmetic
    fr = Fraction(n, d)
    return int(fr + Fraction(1, 2)) if fr - int(fr) >= Fraction(1, 2) else int(fr)


def reference(lines, discount_bps, tax_bps):
    ext = [l["unit_price_cents"] * l["quantity"] for l in lines]
    subtotal = sum(ext)
    disc = ref_round(subtotal * discount_bps, 10000)
    alloc = [0] * len(ext)
    if subtotal > 0 and disc > 0:
        exact = [Fraction(disc * e, subtotal) for e in ext]
        floors = [int(f) for f in exact]
        rem = [(f - int(f), i) for i, f in enumerate(exact)]
        rem.sort(key=lambda t: (-t[0], t[1]))
        extra = disc - sum(floors)
        alloc = floors[:]
        for _, i in rem[:extra]:
            alloc[i] += 1
    taxable = subtotal - disc
    tax = ref_round(taxable * tax_bps, 10000)
    return {
        "subtotal_cents": subtotal,
        "discount_cents": disc,
        "line_discounts_cents": alloc,
        "tax_cents": tax,
        "total_cents": taxable + tax,
    }


random.seed(2026)
checked = 0
for _ in range(20000):
    n = random.randint(0, 6)
    lines = [
        {"unit_price_cents": random.choice([0, 1, 2, 3, 7, 99, 10 ** 12, 10 ** 25]),
         "quantity": random.randint(1, 5)}
        for _ in range(n)
    ]
    d = random.choice([0, 1, 3, 5, 2500, 3333, 5000, 9999, 10000])
    t = random.choice([0, 1, 7, 2500, 5000])
    got = invoice(lines, d, t)
    want = reference(lines, d, t)
    assert got == want, (lines, d, t, got, want)
    assert sum(got["line_discounts_cents"]) == got["discount_cents"]
    assert got["total_cents"] == got["subtotal_cents"] - got["discount_cents"] + got["tax_cents"]
    assert all(type(v) is int for k, v in got.items() if k != "line_discounts_cents")
    assert all(type(v) is int for v in got["line_discounts_cents"])
    checked += 1
print("ok: %d randomized invoices matched the Fraction reference" % checked)
