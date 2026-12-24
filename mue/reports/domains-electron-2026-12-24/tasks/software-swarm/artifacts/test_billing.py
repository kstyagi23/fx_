"""Regression tests for billing.invoice (see SPEC.md).

Run with:  python -m unittest -v test_billing
"""

import copy
import random
import unittest
from fractions import Fraction

from billing import invoice

KEYS = {
    "subtotal_cents",
    "discount_cents",
    "line_discounts_cents",
    "tax_cents",
    "total_cents",
}


def line(unit_price_cents, quantity=1, **extra):
    row = {"unit_price_cents": unit_price_cents, "quantity": quantity}
    row.update(extra)
    return row


def oracle(lines, discount_bps=0, tax_bps=0):
    """Independent reference using exact Fractions, written from SPEC.md."""
    extended = [r["unit_price_cents"] * r["quantity"] for r in lines]
    subtotal = sum(extended)

    def half_up(frac):
        # floor(x + 1/2) for non-negative x
        return (frac + Fraction(1, 2)).numerator // (frac + Fraction(1, 2)).denominator

    discount = half_up(Fraction(subtotal * discount_bps, 10000))
    if subtotal == 0 or discount == 0:
        alloc = [0] * len(lines)
    else:
        exact = [Fraction(discount * e, subtotal) for e in extended]
        floors = [f.numerator // f.denominator for f in exact]
        leftover = discount - sum(floors)
        order = sorted(
            range(len(exact)),
            key=lambda i: (-(exact[i] - floors[i]), i),
        )
        alloc = list(floors)
        for i in order[:leftover]:
            alloc[i] += 1
    taxable = subtotal - discount
    tax = half_up(Fraction(taxable * tax_bps, 10000))
    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "line_discounts_cents": alloc,
        "tax_cents": tax,
        "total_cents": taxable + tax,
    }


class SpecExampleTests(unittest.TestCase):
    def test_spec_example(self):
        got = invoice([line(1), line(1), line(1)], discount_bps=5000, tax_bps=0)
        self.assertEqual(
            got,
            {
                "subtotal_cents": 3,
                "discount_cents": 2,
                "line_discounts_cents": [1, 1, 0],
                "tax_cents": 0,
                "total_cents": 1,
            },
        )

    def test_default_bps(self):
        self.assertEqual(
            invoice([line(250, 2)]),
            {
                "subtotal_cents": 500,
                "discount_cents": 0,
                "line_discounts_cents": [0],
                "tax_cents": 0,
                "total_cents": 500,
            },
        )

    def test_returned_key_set_is_exact(self):
        self.assertEqual(set(invoice([line(1)]).keys()), KEYS)


class RoundingTests(unittest.TestCase):
    def test_discount_half_cent_rounds_up(self):
        # 1 cent * 5000 bps = 0.5 cents -> 1
        got = invoice([line(1)], discount_bps=5000)
        self.assertEqual(got["discount_cents"], 1)
        self.assertEqual(got["line_discounts_cents"], [1])
        self.assertEqual(got["total_cents"], 0)

    def test_discount_just_below_half_rounds_down(self):
        # 3 * 1666 / 10000 = 0.4998 -> 0
        self.assertEqual(invoice([line(1), line(1), line(1)], discount_bps=1666)["discount_cents"], 0)

    def test_discount_just_above_half_rounds_up(self):
        # 3 * 1667 / 10000 = 0.5001 -> 1
        got = invoice([line(1), line(1), line(1)], discount_bps=1667)
        self.assertEqual(got["discount_cents"], 1)
        self.assertEqual(got["line_discounts_cents"], [1, 0, 0])

    def test_tax_half_cent_rounds_up(self):
        # taxable 1 cent * 5000 bps = 0.5 -> 1
        got = invoice([line(1)], tax_bps=5000)
        self.assertEqual(got["tax_cents"], 1)
        self.assertEqual(got["total_cents"], 2)

    def test_tax_below_and_above_half(self):
        self.assertEqual(invoice([line(1)], tax_bps=4999)["tax_cents"], 0)  # 0.4999
        self.assertEqual(invoice([line(3)], tax_bps=1666)["tax_cents"], 0)  # 0.4998
        self.assertEqual(invoice([line(3)], tax_bps=1667)["tax_cents"], 1)  # 0.5001

    def test_tax_is_on_discounted_subtotal(self):
        # subtotal 200, discount 100, taxable 100, tax 10% -> 10
        got = invoice([line(200)], discount_bps=5000, tax_bps=1000)
        self.assertEqual(got["discount_cents"], 100)
        self.assertEqual(got["tax_cents"], 10)
        self.assertEqual(got["total_cents"], 110)

    def test_discount_rounds_to_zero_despite_nonzero_bps(self):
        got = invoice([line(1), line(1), line(1)], discount_bps=1, tax_bps=1)
        self.assertEqual(got["discount_cents"], 0)
        self.assertEqual(got["line_discounts_cents"], [0, 0, 0])
        self.assertEqual(got["total_cents"], 3)

    def test_max_bps(self):
        got = invoice([line(10, 3)], discount_bps=10000, tax_bps=5000)
        self.assertEqual(got["discount_cents"], 30)
        self.assertEqual(got["line_discounts_cents"], [30])
        self.assertEqual(got["tax_cents"], 0)
        self.assertEqual(got["total_cents"], 0)


class AllocationTests(unittest.TestCase):
    def test_invoice_level_rounding_not_per_line(self):
        # Two 5-cent lines: 10% of 10 = exactly 1 cent. Per-line half-up would
        # give 1 + 1 = 2 cents; the contract allocates only the rounded 1 cent.
        got = invoice([line(5), line(5)], discount_bps=1000)
        self.assertEqual(got["discount_cents"], 1)
        self.assertEqual(got["line_discounts_cents"], [1, 0])
        self.assertEqual(sum(got["line_discounts_cents"]), got["discount_cents"])

    def test_ties_go_to_earlier_index(self):
        got = invoice([line(1), line(1), line(1)], discount_bps=2000)  # 0.6 -> 1
        self.assertEqual(got["discount_cents"], 1)
        self.assertEqual(got["line_discounts_cents"], [1, 0, 0])

    def test_descending_remainders_win_over_index(self):
        # weights 1,2,4 (subtotal 7), discount = round(0.7) = 1; largest
        # remainder is the last line, so it gets the cent.
        got = invoice([line(1), line(2), line(4)], discount_bps=1000)
        self.assertEqual(got["subtotal_cents"], 7)
        self.assertEqual(got["discount_cents"], 1)
        self.assertEqual(got["line_discounts_cents"], [0, 0, 1])
        self.assertEqual(got["total_cents"], 6)

    def test_multiple_leftover_cents(self):
        # weights 2,2,2 (subtotal 6), 8000 bps -> 4.8 -> 5 cents; floors are
        # 1,1,1 with two leftover cents going to indexes 0 and 1.
        got = invoice([line(2), line(2), line(2)], discount_bps=8000)
        self.assertEqual(got["discount_cents"], 5)
        self.assertEqual(got["line_discounts_cents"], [2, 2, 1])
        self.assertEqual(got["total_cents"], 1)

    def test_zero_price_lines_never_precede_real_remainders(self):
        got = invoice([line(0), line(1), line(1)], discount_bps=5000)
        self.assertEqual(got["discount_cents"], 1)
        self.assertEqual(got["line_discounts_cents"], [0, 1, 0])

    def test_zero_price_lines_absorb_nothing_when_share_is_exact(self):
        got = invoice([line(0), line(5), line(0)], discount_bps=2000)
        self.assertEqual(got["discount_cents"], 1)
        self.assertEqual(got["line_discounts_cents"], [0, 1, 0])

    def test_quantity_multiplies_before_allocation(self):
        # extended prices 10 (1x10) and 30 (3x10) -> subtotal 40, 5000 bps
        # -> discount 20, allocated 5 and 15.
        got = invoice([line(10, 1), line(10, 3)], discount_bps=5000)
        self.assertEqual(got["line_discounts_cents"], [5, 15])

    def test_single_line_gets_everything(self):
        got = invoice([line(10, 3)], discount_bps=3333, tax_bps=2500)
        self.assertEqual(got["subtotal_cents"], 30)
        self.assertEqual(got["discount_cents"], 10)  # 9.999 -> 10
        self.assertEqual(got["line_discounts_cents"], [10])
        self.assertEqual(got["tax_cents"], 5)  # taxable 20 @ 25%
        self.assertEqual(got["total_cents"], 25)


class ZeroValueTests(unittest.TestCase):
    def test_empty_lines(self):
        got = invoice([], discount_bps=10000, tax_bps=5000)
        self.assertEqual(
            got,
            {
                "subtotal_cents": 0,
                "discount_cents": 0,
                "line_discounts_cents": [],
                "tax_cents": 0,
                "total_cents": 0,
            },
        )

    def test_all_zero_prices(self):
        got = invoice([line(0), line(0, 5)], discount_bps=2500, tax_bps=1000)
        self.assertEqual(got["subtotal_cents"], 0)
        self.assertEqual(got["discount_cents"], 0)
        self.assertEqual(got["line_discounts_cents"], [0, 0])
        self.assertEqual(got["tax_cents"], 0)
        self.assertEqual(got["total_cents"], 0)


class LargeIntegerTests(unittest.TestCase):
    def test_huge_values_are_exact(self):
        # 3 * 10**30 + 1 * 10**30 = 4 * 10**30 subtotal.
        big = 10**30
        got = invoice(
            [line(big, 3), line(big, 1)],
            discount_bps=3333,
            tax_bps=5000,
        )
        self.assertEqual(got["subtotal_cents"], 4000000000000000000000000000000)
        self.assertEqual(got["discount_cents"], 1333200000000000000000000000000)
        self.assertEqual(
            got["line_discounts_cents"],
            [999900000000000000000000000000, 333300000000000000000000000000],
        )
        self.assertEqual(got["tax_cents"], 1333400000000000000000000000000)
        self.assertEqual(got["total_cents"], 4000200000000000000000000000000)

    def test_no_float_precision_loss(self):
        # A float implementation loses the low digits of subtotal and discount.
        price = 10**25 + 3
        got = invoice([line(price, 7)], discount_bps=1)
        self.assertEqual(got["subtotal_cents"], 7 * (10**25 + 3))
        self.assertIsInstance(got["subtotal_cents"], int)
        # 7 * (10**25 + 3) * 1 / 10000 = 7e25/10000 + ... -> exact half-up value
        expected_discount = (7 * (10**25 + 3) * 1 * 2 + 10000) // 20000
        self.assertEqual(got["discount_cents"], expected_discount)
        self.assertEqual(got["total_cents"], got["subtotal_cents"] - expected_discount)


class ValidationTests(unittest.TestCase):
    def test_lines_must_be_a_list(self):
        for bad in (
            (line(1),),
            {"unit_price_cents": 1, "quantity": 1},
            "x",
            None,
            3,
            iter([line(1)]),
            {1, 2},
            1.5,
        ):
            with self.subTest(lines=bad):
                with self.assertRaises(ValueError):
                    invoice(bad)

    def test_line_must_be_a_dict(self):
        for bad in ([1], (1, 2), "ab", None, 5, set()):
            with self.subTest(row=bad):
                with self.assertRaises(ValueError):
                    invoice([bad])

    def test_missing_required_field(self):
        cases = [
            {},
            {"unit_price_cents": 1},
            {"quantity": 1},
            {"unit_price": 1, "qty": 1},
        ]
        for row in cases:
            with self.subTest(row=row):
                with self.assertRaises(ValueError):
                    invoice([row])

    def test_bad_unit_price(self):
        for bad in (-1, -100, 1.0, 0.5, "1", None, True, False, [1], 1 + 0j):
            with self.subTest(unit_price=bad):
                with self.assertRaises(ValueError):
                    invoice([{"unit_price_cents": bad, "quantity": 1}])

    def test_bad_quantity(self):
        for bad in (0, -1, -7, 1.0, 2.5, "2", None, True, False, [1]):
            with self.subTest(quantity=bad):
                with self.assertRaises(ValueError):
                    invoice([{"unit_price_cents": 1, "quantity": bad}])

    def test_bad_discount_bps(self):
        for bad in (-1, 10001, 20000, 1.0, 0.5, "0", None, True, False, [0]):
            with self.subTest(discount_bps=bad):
                with self.assertRaises(ValueError):
                    invoice([line(1)], discount_bps=bad)

    def test_bad_tax_bps(self):
        for bad in (-1, 5001, 10000, 1.0, 0.5, "1", None, True, False, [0]):
            with self.subTest(tax_bps=bad):
                with self.assertRaises(ValueError):
                    invoice([line(1)], tax_bps=bad)

    def test_extra_fields_are_ignored(self):
        got = invoice(
            [
                {"unit_price_cents": 100, "quantity": 2, "sku": "A", "note": None},
                {"unit_price_cents": 50, "quantity": 1, "taxable": False},
            ],
            discount_bps=1000,
            tax_bps=1000,
        )
        self.assertEqual(got["subtotal_cents"], 250)
        self.assertEqual(got["discount_cents"], 25)
        self.assertEqual(got["line_discounts_cents"], [20, 5])
        self.assertEqual(got["tax_cents"], 23)  # 225 * 10% = 22.5 -> 23
        self.assertEqual(got["total_cents"], 248)

    def test_boundary_bps_are_accepted(self):
        invoice([line(1)], discount_bps=0, tax_bps=0)
        invoice([line(1)], discount_bps=10000, tax_bps=5000)
        invoice([line(1)], discount_bps=10000, tax_bps=0)

    def test_zero_quantity_is_rejected(self):
        with self.assertRaises(ValueError):
            invoice([line(5, 0)])

    def test_errors_are_value_errors_not_type_errors(self):
        with self.assertRaises(ValueError):
            invoice("not a list")
        with self.assertRaises(ValueError):
            invoice([line(1)], discount_bps=1.5)


class InputPreservationTests(unittest.TestCase):
    def test_inputs_are_not_mutated(self):
        rows = [
            {"unit_price_cents": 333, "quantity": 3, "sku": "A"},
            {"unit_price_cents": 1, "quantity": 1},
            {"unit_price_cents": 0, "quantity": 4, "note": "free"},
        ]
        snapshot = copy.deepcopy(rows)
        result = invoice(rows, discount_bps=4321, tax_bps=1777)
        self.assertEqual(rows, snapshot)
        self.assertEqual([list(r.keys()) for r in rows], [list(r.keys()) for r in snapshot])
        # The returned allocation list is fresh, not aliased to the input.
        result["line_discounts_cents"].append(999)
        self.assertEqual(rows, snapshot)
        self.assertEqual(len(rows), 3)

    def test_repeated_calls_are_deterministic(self):
        rows = [line(7), line(11, 2), line(0, 3)]
        first = invoice(rows, discount_bps=1500, tax_bps=800)
        second = invoice(rows, discount_bps=1500, tax_bps=800)
        self.assertEqual(first, second)
        self.assertEqual(first, oracle(rows, 1500, 800))


class OracleCrossCheckTests(unittest.TestCase):
    def test_grid_matches_independent_reference(self):
        rng = random.Random(20261224)
        for _ in range(400):
            count = rng.randint(0, 6)
            rows = []
            for _ in range(count):
                rows.append(line(rng.choice([0, 0, 1, 2, 3, 5, 7, 13, 99, 10**6, 10**12]),
                                 rng.choice([1, 1, 2, 3, 7, 11])))
            discount_bps = rng.choice([0, 1, 7, 333, 1000, 1667, 2500, 5000, 8000, 9999, 10000])
            tax_bps = rng.choice([0, 1, 625, 1250, 1667, 2500, 4999, 5000])
            expected = oracle(rows, discount_bps, tax_bps)
            got = invoice(rows, discount_bps, tax_bps)
            self.assertEqual(got, expected, (rows, discount_bps, tax_bps))
            self.assertEqual(set(got.keys()), KEYS)
            self.assertEqual(sum(got["line_discounts_cents"]), got["discount_cents"])
            self.assertEqual(len(got["line_discounts_cents"]), len(rows))
            self.assertEqual(
                got["total_cents"],
                got["subtotal_cents"] - got["discount_cents"] + got["tax_cents"],
            )
            self.assertLessEqual(got["discount_cents"], got["subtotal_cents"])
            for row, share in zip(rows, got["line_discounts_cents"]):
                extended = row["unit_price_cents"] * row["quantity"]
                self.assertGreaterEqual(share, 0)
                self.assertLessEqual(share, extended)


if __name__ == "__main__":
    unittest.main()
