"""Executable regression tests for billing.invoice.

Run with:  python -m unittest -v test_billing
"""

import copy
import unittest
from fractions import Fraction

import billing
from billing import invoice


def line(unit_price_cents, quantity=1, **extra):
    payload = {"unit_price_cents": unit_price_cents, "quantity": quantity}
    payload.update(extra)
    return payload


class TestSpecExample(unittest.TestCase):
    def test_three_cent_lines_half_discount(self):
        result = invoice([line(1), line(1), line(1)], discount_bps=5000)
        self.assertEqual(
            result,
            {
                "subtotal_cents": 3,
                "discount_cents": 2,
                "line_discounts_cents": [1, 1, 0],
                "tax_cents": 0,
                "total_cents": 1,
            },
        )


class TestReturnShape(unittest.TestCase):
    def test_exact_keys(self):
        self.assertEqual(
            set(invoice([]).keys()),
            {
                "subtotal_cents",
                "discount_cents",
                "line_discounts_cents",
                "tax_cents",
                "total_cents",
            },
        )

    def test_values_are_ints(self):
        result = invoice([line(199), line(250, 3)], discount_bps=1234, tax_bps=875)
        for key in ("subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
            self.assertIsInstance(result[key], int)
            self.assertNotIsInstance(result[key], bool)
        self.assertIsInstance(result["line_discounts_cents"], list)
        for share in result["line_discounts_cents"]:
            self.assertIsInstance(share, int)

    def test_no_extra_keys(self):
        self.assertEqual(len(invoice([line(5)]).keys()), 5)


class TestExtendedPriceAndSubtotal(unittest.TestCase):
    def test_subtotal_is_unit_times_quantity(self):
        result = invoice([line(250, 4), line(99, 2)])
        self.assertEqual(result["subtotal_cents"], 250 * 4 + 99 * 2)

    def test_extra_fields_ignored(self):
        result = invoice([line(100, 2, description="widget", sku="X-1")])
        self.assertEqual(result["subtotal_cents"], 200)
        self.assertEqual(result["total_cents"], 200)


class TestZeroValues(unittest.TestCase):
    def test_empty_list(self):
        self.assertEqual(
            invoice([]),
            {
                "subtotal_cents": 0,
                "discount_cents": 0,
                "line_discounts_cents": [],
                "tax_cents": 0,
                "total_cents": 0,
            },
        )

    def test_empty_list_with_rates(self):
        self.assertEqual(
            invoice([], discount_bps=10000, tax_bps=5000),
            {
                "subtotal_cents": 0,
                "discount_cents": 0,
                "line_discounts_cents": [],
                "tax_cents": 0,
                "total_cents": 0,
            },
        )

    def test_zero_price_lines_are_valid(self):
        result = invoice([line(0), line(0, 7)], discount_bps=5000, tax_bps=1000)
        self.assertEqual(
            result,
            {
                "subtotal_cents": 0,
                "discount_cents": 0,
                "line_discounts_cents": [0, 0],
                "tax_cents": 0,
                "total_cents": 0,
            },
        )

    def test_zero_rates(self):
        result = invoice([line(1234, 3)], discount_bps=0, tax_bps=0)
        self.assertEqual(
            result,
            {
                "subtotal_cents": 3702,
                "discount_cents": 0,
                "line_discounts_cents": [0],
                "tax_cents": 0,
                "total_cents": 3702,
            },
        )

    def test_default_rates_are_zero(self):
        self.assertEqual(invoice([line(500)]), invoice([line(500)], 0, 0))

    def test_zero_weight_line_gets_no_allocation(self):
        # Zero-price line cannot receive any of the discount.
        result = invoice([line(0), line(100)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 50)
        self.assertEqual(result["line_discounts_cents"], [0, 50])

    def test_full_discount(self):
        result = invoice([line(100), line(250)], discount_bps=10000, tax_bps=0)
        self.assertEqual(result["discount_cents"], 350)
        self.assertEqual(result["line_discounts_cents"], [100, 250])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)

    def test_full_discount_then_tax_is_zero(self):
        result = invoice([line(100)], discount_bps=10000, tax_bps=5000)
        self.assertEqual(result["total_cents"], 0)
        self.assertEqual(result["tax_cents"], 0)


class TestDiscountRounding(unittest.TestCase):
    def test_below_half_cent_rounds_down(self):
        # 3 * 1666 / 10000 = 0.4998 -> 0
        result = invoice([line(3)], discount_bps=1666)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0])

    def test_half_cent_rounds_up(self):
        # 1 * 5000 / 10000 = 0.5 -> 1 (banker's rounding would give 0)
        self.assertEqual(invoice([line(1)], discount_bps=5000)["discount_cents"], 1)

    def test_half_cent_rounds_up_on_even_subtotal(self):
        # 2 * 2500 / 10000 = 0.5 -> 1 (banker's rounding would give 0)
        self.assertEqual(invoice([line(2)], discount_bps=2500)["discount_cents"], 1)

    def test_just_above_half_cent_rounds_up(self):
        # 3 * 1667 / 10000 = 0.5001 -> 1
        self.assertEqual(invoice([line(3)], discount_bps=1667)["discount_cents"], 1)

    def test_three_point_five_rounds_up(self):
        # 7 * 5000 / 10000 = 3.5 -> 4
        self.assertEqual(invoice([line(7)], discount_bps=5000)["discount_cents"], 4)

    def test_six_point_five_rounds_up_not_to_even(self):
        # 13 * 5000 / 10000 = 6.5 -> 7.  Round-half-to-even (Python's round())
        # would yield 6, so this case pins half-up against banker's rounding.
        self.assertEqual(invoice([line(13)], discount_bps=5000)["discount_cents"], 7)

    def test_discount_is_rounded_once_not_per_line(self):
        # Per-line half-up rounding of 0.5 cents on three lines would give a
        # discount of 3 instead of the spec's 2.
        result = invoice([line(1), line(1), line(1)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(sum(result["line_discounts_cents"]), 2)

    def test_discount_rounded_before_allocation(self):
        # subtotal 9, 5000 bps -> 4.5 -> 5 rounded half-up; allocations sum to 5.
        result = invoice([line(4), line(5)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 5)
        self.assertEqual(sum(result["line_discounts_cents"]), 5)

    def test_allocation_uses_rounded_discount(self):
        # Exact shares are 2.25 / 2.25 -> rounds to 4 discount; allocating the
        # unrounded 4.5 as 2/2 would lose a cent or use floats.
        result = invoice([line(9), line(9)], discount_bps=2500)
        self.assertEqual(result["discount_cents"], 5)
        self.assertEqual(sum(result["line_discounts_cents"]), 5)

    def test_zero_subtotal_has_zero_allocations(self):
        result = invoice([line(0), line(0)], discount_bps=7777)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])


class TestTaxRounding(unittest.TestCase):
    def test_half_cent_tax_rounds_up(self):
        # taxable 1, 5000 bps -> 0.5 -> 1
        result = invoice([line(1)], tax_bps=5000)
        self.assertEqual(result["tax_cents"], 1)
        self.assertEqual(result["total_cents"], 2)

    def test_half_cent_tax_rounds_up_on_even_base(self):
        # taxable 2, 2500 bps -> 0.5 -> 1 (banker's rounding would give 0)
        self.assertEqual(invoice([line(2)], tax_bps=2500)["tax_cents"], 1)

    def test_tax_below_half_cent_rounds_down(self):
        # taxable 3, 1666 bps -> 0.4998 -> 0
        self.assertEqual(invoice([line(3)], tax_bps=1666)["tax_cents"], 0)

    def test_tax_uses_discounted_subtotal(self):
        # subtotal 1000, discount 500, taxable 500, 1000 bps -> 50
        result = invoice([line(1000)], discount_bps=5000, tax_bps=1000)
        self.assertEqual(result["subtotal_cents"], 1000)
        self.assertEqual(result["discount_cents"], 500)
        self.assertEqual(result["tax_cents"], 50)
        self.assertEqual(result["total_cents"], 550)

    def test_tax_not_computed_on_gross(self):
        result = invoice([line(1000)], discount_bps=5000, tax_bps=1000)
        self.assertNotEqual(result["tax_cents"], 100)

    def test_tax_rounded_once_at_invoice_level(self):
        # taxable 3 at 1667 bps -> 0.5001 -> 1; per-line rounding of three
        # 0.1667-cent chunks would give 0.
        result = invoice([line(1), line(1), line(1)], tax_bps=1667)
        self.assertEqual(result["tax_cents"], 1)

    def test_max_tax(self):
        result = invoice([line(1000)], tax_bps=5000)
        self.assertEqual(result["tax_cents"], 500)
        self.assertEqual(result["total_cents"], 1500)


class TestLargestRemainderAllocation(unittest.TestCase):
    def test_simple_proportional(self):
        result = invoice([line(100), line(300)], discount_bps=1000)
        self.assertEqual(result["discount_cents"], 40)
        self.assertEqual(result["line_discounts_cents"], [10, 30])

    def test_remainder_goes_to_largest_fraction(self):
        # discount 1 over weights 1,2,3 -> exact 1/6, 2/6, 3/6; floors 0,0,0;
        # largest remainder (3/6) goes to the last index.
        result = invoice([line(1), line(2), line(3)], discount_bps=1667)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [0, 0, 1])

    def test_tie_goes_to_earlier_index(self):
        # Three equal 1-cent lines, discount 2: remainders are all 2/3.
        result = invoice([line(1), line(1), line(1)], discount_bps=5000)
        self.assertEqual(result["line_discounts_cents"], [1, 1, 0])

    def test_tie_goes_to_earlier_index_two_of_three(self):
        # Equal weights 1,1,1 with discount 1 -> the first index wins.
        result = invoice([line(1), line(1), line(1)], discount_bps=3333)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1, 0, 0])

    def test_tie_across_non_adjacent_indexes(self):
        # weights 1,5,1 with discount 1: remainder of the 5-weight line is
        # 5/7, larger than 1/7, so index 1 wins outright.
        result = invoice([line(1), line(5), line(1)], discount_bps=1429)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [0, 1, 0])

    def test_remainder_order_not_input_order(self):
        # weights 1,1,4 discount 3: exact 0.5,0.5,2.0 -> floors 0,0,2 -> one
        # cent left, remainders 0.5,0.5,0.0 -> ties resolved to earlier index.
        result = invoice([line(1), line(1), line(4)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 3)
        self.assertEqual(result["line_discounts_cents"], [1, 0, 2])

    def test_descending_remainders_fill_leftover(self):
        # weights 2,3,5, discount 7 (7000 bps of 10 = 7):
        # exact: 1.4, 2.1, 3.5 -> floors 1,2,3 -> leftover 1 -> index 2 (0.5).
        result = invoice([line(2), line(3), line(5)], discount_bps=7000)
        self.assertEqual(result["discount_cents"], 7)
        self.assertEqual(result["line_discounts_cents"], [1, 2, 4])

    def test_allocation_sums_to_discount(self):
        cases = [
            ([line(1), line(2), line(3), line(4)], 3333),
            ([line(7), line(11), line(13)], 1234),
            ([line(999), line(1), line(1)], 9999),
            ([line(10**6), line(3), line(1)], 1),
        ]
        for lines, bps in cases:
            result = invoice(lines, discount_bps=bps)
            self.assertEqual(
                sum(result["line_discounts_cents"]),
                result["discount_cents"],
                msg="%r at %d bps" % (lines, bps),
            )

    def test_allocation_never_exceeds_line(self):
        lines = [line(3), line(1), line(1)]
        result = invoice(lines, discount_bps=10000)
        for row, share in zip(lines, result["line_discounts_cents"]):
            self.assertGreaterEqual(share, 0)
            self.assertLessEqual(share, row["unit_price_cents"] * row["quantity"])

    def test_many_lines_exhaustive_sum(self):
        lines = [line(i + 1) for i in range(20)]
        for bps in (1, 7, 4999, 5000, 5001, 9999, 10000):
            result = invoice(lines, discount_bps=bps)
            self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])
            self.assertEqual(len(result["line_discounts_cents"]), len(lines))


class TestLargestRemainderExhaustive(unittest.TestCase):
    """Brute-force cross-check of the allocation using exact Fractions."""

    def test_bruteforce_small_weights(self):
        def reference(amount, weights):
            total = sum(weights)
            if total == 0 or amount == 0:
                return [0] * len(weights)
            exact = [Fraction(amount * w, total) for w in weights]
            floors = [int(value) for value in exact]
            leftover = amount - sum(floors)
            order = sorted(
                range(len(weights)),
                key=lambda i: (-(exact[i] - floors[i]), i),
            )
            for i in order[:leftover]:
                floors[i] += 1
            return floors

        for a in range(3):
            for b in range(3):
                for c in range(3):
                    weights = [a, b, c]
                    # An all-zero subtotal means no discount, so skip it here
                    # and rely on the dedicated zero-subtotal test.
                    if sum(weights) == 0:
                        continue
                    for amount in range(0, 8):
                        self.assertEqual(
                            billing._allocate(amount, weights),
                            reference(amount, weights),
                            msg="amount=%d weights=%r" % (amount, weights),
                        )

    def test_bruteforce_via_invoice(self):
        # Drive the same allocation through the public entry point: with
        # weights [a, b, c] and every rate from 0..10000, the allocations must
        # stay valid and sum to the returned discount.
        for weights in ([1, 1, 1], [1, 2, 3], [2, 3, 5], [0, 1, 1], [7, 0, 3]):
            lines = [line(w) for w in weights]
            for bps in range(0, 10001, 7):
                result = invoice(lines, discount_bps=bps)
                shares = result["line_discounts_cents"]
                self.assertEqual(len(shares), len(weights))
                self.assertEqual(sum(shares), result["discount_cents"])
                for w, share in zip(weights, shares):
                    self.assertGreaterEqual(share, 0)
                    self.assertLessEqual(share, w)


class TestValidation(unittest.TestCase):
    def test_lines_must_be_list(self):
        for bad in (
            None,
            (),
            "abc",
            42,
            3.5,
            {1: {"unit_price_cents": 1, "quantity": 1}},
            iter([line(1)]),
            b"abc",
        ):
            with self.assertRaises(ValueError, msg=repr(bad)):
                invoice(bad)

    def test_line_must_be_dict(self):
        for bad in ([line(1), 5], [[1, 2]], [None], ["x"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                invoice(bad)

    def test_missing_fields(self):
        with self.assertRaises(ValueError):
            invoice([{"quantity": 1}])
        with self.assertRaises(ValueError):
            invoice([{"unit_price_cents": 1}])
        with self.assertRaises(ValueError):
            invoice([{}])

    def test_missing_field_in_later_line(self):
        with self.assertRaises(ValueError):
            invoice([line(1), {"quantity": 2}])

    def test_negative_unit_price(self):
        for bad in (-1, -10**9):
            with self.assertRaises(ValueError):
                invoice([line(bad)])

    def test_quantity_below_one(self):
        for bad in (0, -1, -100):
            with self.assertRaises(ValueError):
                invoice([line(10, bad)])

    def test_bool_unit_price_rejected(self):
        with self.assertRaises(ValueError):
            invoice([line(True)])
        with self.assertRaises(ValueError):
            invoice([line(False)])

    def test_bool_quantity_rejected(self):
        with self.assertRaises(ValueError):
            invoice([line(10, True)])
        with self.assertRaises(ValueError):
            invoice([line(10, False)])

    def test_non_int_unit_price(self):
        for bad in (1.0, "1", None, [1], 2.5, 1 + 0j):
            with self.assertRaises(ValueError, msg=repr(bad)):
                invoice([line(bad)])

    def test_non_int_quantity(self):
        for bad in (1.0, "1", None, [1], 2.5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                invoice([line(10, bad)])

    def test_discount_bps_bounds(self):
        for bad in (-1, 10001, 10**9):
            with self.assertRaises(ValueError):
                invoice([line(1)], discount_bps=bad)

    def test_tax_bps_bounds(self):
        for bad in (-1, 5001, 10**9):
            with self.assertRaises(ValueError):
                invoice([line(1)], tax_bps=bad)

    def test_discount_bps_bool_rejected(self):
        with self.assertRaises(ValueError):
            invoice([line(1)], discount_bps=True)
        with self.assertRaises(ValueError):
            invoice([line(1)], discount_bps=False)

    def test_tax_bps_bool_rejected(self):
        with self.assertRaises(ValueError):
            invoice([line(1)], tax_bps=True)
        with self.assertRaises(ValueError):
            invoice([line(1)], tax_bps=False)

    def test_non_int_rates(self):
        for bad in (1.0, "500", None, [500]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                invoice([line(1)], discount_bps=bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                invoice([line(1)], tax_bps=bad)

    def test_boundary_rates_accepted(self):
        invoice([line(1)], discount_bps=0, tax_bps=0)
        invoice([line(1)], discount_bps=10000, tax_bps=5000)

    def test_validation_precedes_arithmetic(self):
        # A bad rate must fail even for an empty invoice.
        with self.assertRaises(ValueError):
            invoice([], discount_bps=10001)


class TestLargeIntegers(unittest.TestCase):
    def test_huge_subtotal_is_exact(self):
        big = 10**30 + 7
        result = invoice([line(big, 3)])
        self.assertEqual(result["subtotal_cents"], big * 3)

    def test_huge_discount_is_exact_not_float(self):
        # 2**200 subtotal with half discount: float would overflow/misround.
        big = 2**200
        result = invoice([line(big, 1)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], big // 2)
        self.assertEqual(result["line_discounts_cents"], [big // 2])
        self.assertEqual(result["total_cents"], big - big // 2)

    def test_huge_odd_discount_rounds_half_up(self):
        big = 2**200 + 1
        result = invoice([line(big)], discount_bps=5000)
        # big/2 = 2**199 + 0.5 -> half-up -> 2**199 + 1
        self.assertEqual(result["discount_cents"], 2**199 + 1)

    def test_huge_allocation_split(self):
        big = 10**40
        result = invoice([line(big), line(big), line(big)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], big + big // 2)
        shares = result["line_discounts_cents"]
        self.assertEqual(sum(shares), result["discount_cents"])
        self.assertEqual(shares[0], shares[1])
        self.assertGreaterEqual(shares[0], shares[2])

    def test_no_float_intermediate(self):
        # A value above float exactness where float math would visibly break:
        # 9007199254740993 * 5000 / 10000 = 4503599627370496.5 -> half-up
        # -> 4503599627370497.  Float division yields ...496.0 instead.
        base = 9007199254740993
        result = invoice([line(base)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 4503599627370497)

    def test_large_prices_with_tax(self):
        big = 3**100
        result = invoice([line(big, 7)], discount_bps=10000, tax_bps=5000)
        self.assertEqual(result["discount_cents"], big * 7)
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)


class TestInputPreservation(unittest.TestCase):
    def test_lines_and_rates_unchanged(self):
        lines = [line(100, 2, sku="A"), line(0), line(250, 3, note="B")]
        snapshot = copy.deepcopy(lines)
        rates = (1234, 875)
        invoice(lines, *rates)
        self.assertEqual(lines, snapshot)
        self.assertEqual(rates, (1234, 875))

    def test_no_new_keys_added_to_rows(self):
        lines = [line(100)]
        invoice(lines, discount_bps=5000, tax_bps=1000)
        self.assertEqual(list(lines[0].keys()), ["unit_price_cents", "quantity"])

    def test_input_line_order_and_identity_preserved(self):
        rows = [line(1), line(2), line(3)]
        first = rows[0]
        invoice(rows, discount_bps=3333)
        self.assertEqual(rows, [line(1), line(2), line(3)])
        self.assertIs(rows[0], first)

    def test_result_does_not_alias_input(self):
        rows = [line(10)]
        result = invoice(rows)
        result["line_discounts_cents"].append(999)
        self.assertEqual(rows, [line(10)])
        self.assertEqual(invoice(rows)["line_discounts_cents"], [0])

    def test_subclass_of_dict_ok_and_untouched(self):
        class Row(dict):
            pass

        row = Row(unit_price_cents=100, quantity=1)
        result = invoice([row], discount_bps=5000)
        self.assertEqual(result["line_discounts_cents"], [50])
        self.assertEqual(row, {"unit_price_cents": 100, "quantity": 1})


class TestInvoicesAreDeterministic(unittest.TestCase):
    def test_repeated_calls_match(self):
        lines = [line(i * 37 + 1, (i % 3) + 1) for i in range(17)]
        first = invoice(lines, discount_bps=4321, tax_bps=1234)
        second = invoice(lines, discount_bps=4321, tax_bps=1234)
        self.assertEqual(first, second)

    def test_invariants_over_grid(self):
        lines = [line(1), line(2), line(5), line(13, 2), line(0)]
        for discount_bps in range(0, 10001, 500):
            for tax_bps in (0, 1, 2500, 4999, 5000):
                result = invoice(lines, discount_bps, tax_bps)
                subtotal = result["subtotal_cents"]
                discount = result["discount_cents"]
                taxable = subtotal - discount
                self.assertGreaterEqual(discount, 0)
                self.assertLessEqual(discount, subtotal)
                self.assertEqual(sum(result["line_discounts_cents"]), discount)
                self.assertEqual(len(result["line_discounts_cents"]), len(lines))
                self.assertGreaterEqual(result["tax_cents"], 0)
                self.assertEqual(result["total_cents"], taxable + result["tax_cents"])


if __name__ == "__main__":
    unittest.main()
