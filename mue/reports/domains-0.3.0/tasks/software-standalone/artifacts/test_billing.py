"""Executable regression tests for billing.invoice (SPEC.md contract).

Run with:  python -m unittest -v test_billing
"""

import copy
import unittest

from billing import invoice


class TestSpecExample(unittest.TestCase):
    def test_three_one_cent_lines(self):
        lines = [{"unit_price_cents": 1, "quantity": 1} for _ in range(3)]
        result = invoice(lines, discount_bps=5000, tax_bps=0)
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

    def test_returned_keys_are_exact(self):
        result = invoice([{"unit_price_cents": 100, "quantity": 1}])
        self.assertEqual(
            set(result),
            {
                "subtotal_cents",
                "discount_cents",
                "line_discounts_cents",
                "tax_cents",
                "total_cents",
            },
        )
        self.assertIsInstance(result["line_discounts_cents"], list)


class TestSubtotal(unittest.TestCase):
    def test_extended_prices(self):
        result = invoice(
            [
                {"unit_price_cents": 250, "quantity": 3},
                {"unit_price_cents": 999, "quantity": 2},
            ]
        )
        self.assertEqual(result["subtotal_cents"], 250 * 3 + 999 * 2)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], result["subtotal_cents"])

    def test_extra_fields_ignored(self):
        lines = [
            {"unit_price_cents": 400, "quantity": 2, "sku": "A", "note": None},
        ]
        self.assertEqual(invoice(lines)["subtotal_cents"], 800)


class TestDiscountRounding(unittest.TestCase):
    def test_half_cent_rounds_up(self):
        # 100 * 50 / 10000 = 0.5 -> 1
        result = invoice([{"unit_price_cents": 100, "quantity": 1}], discount_bps=50)
        self.assertEqual(result["discount_cents"], 1)

    def test_just_below_half_rounds_down(self):
        # 99 * 50 / 10000 = 0.495 -> 0
        result = invoice([{"unit_price_cents": 99, "quantity": 1}], discount_bps=50)
        self.assertEqual(result["discount_cents"], 0)

    def test_no_float_artifacts(self):
        # Floats make 0.5-neutral cases fragile; exact integer arithmetic must hold.
        # 150 * 33 / 10000 = 0.495 -> 0 ; 150 * 34 / 10000 = 0.51 -> 1
        self.assertEqual(
            invoice([{"unit_price_cents": 150, "quantity": 1}], discount_bps=33)[
                "discount_cents"
            ],
            0,
        )
        self.assertEqual(
            invoice([{"unit_price_cents": 150, "quantity": 1}], discount_bps=34)[
                "discount_cents"
            ],
            1,
        )

    def test_full_discount(self):
        result = invoice(
            [{"unit_price_cents": 300, "quantity": 1}], discount_bps=10000, tax_bps=1000
        )
        self.assertEqual(result["discount_cents"], 300)
        self.assertEqual(result["line_discounts_cents"], [300])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)


class TestAllocation(unittest.TestCase):
    def test_proportional_split(self):
        # subtotal 300, 5000 bps -> 150 discount; 100/200 weights -> 50/100
        lines = [
            {"unit_price_cents": 100, "quantity": 1},
            {"unit_price_cents": 200, "quantity": 1},
        ]
        result = invoice(lines, discount_bps=5000)
        self.assertEqual(result["discount_cents"], 150)
        self.assertEqual(result["line_discounts_cents"], [50, 100])
        self.assertEqual(sum(result["line_discounts_cents"]), 150)

    def test_largest_remainder_and_tie_to_earlier_index(self):
        # three equal 1-cent lines, discount 2 (already rounded): exact share 2/3
        # each -> floors [0,0,0], remainders [2,2,2] -> earlier indexes win.
        result = invoice(
            [{"unit_price_cents": 1, "quantity": 1} for _ in range(3)],
            discount_bps=5000,
        )
        self.assertEqual(result["line_discounts_cents"], [1, 1, 0])
        self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])

    def test_remainder_order_not_input_order(self):
        # weights [1, 2, 1], discount 2 -> exact 0.5, 1.0, 0.5 -> floors [0,1,0]
        # leftover 1 to remainder 0.5 tie -> earlier index (0).
        result = invoice(
            [
                {"unit_price_cents": 1, "quantity": 1},
                {"unit_price_cents": 2, "quantity": 1},
                {"unit_price_cents": 1, "quantity": 1},
            ],
            discount_bps=5000,
        )
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(result["line_discounts_cents"], [1, 1, 0])

    def test_larger_remainder_wins_over_earlier_low_remainder(self):
        # weights [4, 6], discount 1 -> exact 0.4, 0.6 -> floors [0,0]
        # leftover 1 goes to remainder 0.6 (index 1), not index 0.
        result = invoice(
            [
                {"unit_price_cents": 4, "quantity": 1},
                {"unit_price_cents": 6, "quantity": 1},
            ],
            discount_bps=1000,  # subtotal 10 -> 1 cent discount
        )
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [0, 1])

    def test_allocations_use_rounded_discount(self):
        # subtotal 3, 5000 bps -> 1.5 -> rounded 2 (NOT three shares of 0.5->1 = 3)
        result = invoice(
            [{"unit_price_cents": 1, "quantity": 1} for _ in range(3)],
            discount_bps=5000,
        )
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(sum(result["line_discounts_cents"]), 2)

    def test_zero_price_lines_absorb_nothing(self):
        lines = [
            {"unit_price_cents": 0, "quantity": 5},
            {"unit_price_cents": 100, "quantity": 1},
        ]
        result = invoice(lines, discount_bps=5000)
        self.assertEqual(result["discount_cents"], 50)
        self.assertEqual(result["line_discounts_cents"], [0, 50])

    def test_quantity_weighting(self):
        # weights 100*3=300 and 100*1=100, discount 100 -> 75 / 25
        lines = [
            {"unit_price_cents": 100, "quantity": 3},
            {"unit_price_cents": 100, "quantity": 1},
        ]
        result = invoice(lines, discount_bps=2500)
        self.assertEqual(result["subtotal_cents"], 400)
        self.assertEqual(result["discount_cents"], 100)
        self.assertEqual(result["line_discounts_cents"], [75, 25])

    def test_many_lines_allocate_exactly(self):
        lines = [{"unit_price_cents": 1, "quantity": 1} for _ in range(7)]
        result = invoice(lines, discount_bps=5000)
        self.assertEqual(result["discount_cents"], 4)  # 3.5 -> 4
        self.assertEqual(sum(result["line_discounts_cents"]), 4)
        self.assertEqual(result["line_discounts_cents"], [1, 1, 1, 1, 0, 0, 0])


class TestTax(unittest.TestCase):
    def test_tax_applies_to_discounted_subtotal(self):
        lines = [{"unit_price_cents": 1000, "quantity": 1}]
        result = invoice(lines, discount_bps=1000, tax_bps=1000)
        self.assertEqual(result["subtotal_cents"], 1000)
        self.assertEqual(result["discount_cents"], 100)
        self.assertEqual(result["tax_cents"], 90)  # 900 * 1000 / 10000
        self.assertEqual(result["total_cents"], 990)

    def test_tax_half_up(self):
        # taxable 5, tax 1000 bps -> 0.5 -> 1
        result = invoice([{"unit_price_cents": 5, "quantity": 1}], tax_bps=1000)
        self.assertEqual(result["tax_cents"], 1)
        # taxable 4 -> 0.4 -> 0
        result = invoice([{"unit_price_cents": 4, "quantity": 1}], tax_bps=1000)
        self.assertEqual(result["tax_cents"], 0)

    def test_max_tax(self):
        result = invoice([{"unit_price_cents": 1000, "quantity": 1}], tax_bps=5000)
        self.assertEqual(result["tax_cents"], 500)
        self.assertEqual(result["total_cents"], 1500)


class TestZeroAndEmpty(unittest.TestCase):
    def test_empty_lines(self):
        result = invoice([], discount_bps=5000, tax_bps=5000)
        self.assertEqual(
            result,
            {
                "subtotal_cents": 0,
                "discount_cents": 0,
                "line_discounts_cents": [],
                "tax_cents": 0,
                "total_cents": 0,
            },
        )

    def test_empty_lines_defaults(self):
        result = invoice([])
        self.assertEqual(result["subtotal_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [])

    def test_all_zero_prices_with_discount(self):
        lines = [
            {"unit_price_cents": 0, "quantity": 1},
            {"unit_price_cents": 0, "quantity": 9},
        ]
        result = invoice(lines, discount_bps=10000, tax_bps=5000)
        self.assertEqual(result["subtotal_cents"], 0)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)

    def test_zero_bps(self):
        result = invoice([{"unit_price_cents": 7, "quantity": 3}], 0, 0)
        self.assertEqual(result["total_cents"], 21)
        self.assertEqual(result["line_discounts_cents"], [0])


class TestLargeIntegers(unittest.TestCase):
    def test_huge_amounts_exact(self):
        big = 10**30 + 7
        result = invoice(
            [
                {"unit_price_cents": big, "quantity": 3},
                {"unit_price_cents": 1, "quantity": 1},
            ],
            discount_bps=3333,
            tax_bps=1777,
        )
        subtotal = big * 3 + 1
        # exact half-up rounding of subtotal*3333/10000
        discount = (subtotal * 3333 * 2 + 10000) // 20000
        taxable = subtotal - discount
        tax = (taxable * 1777 * 2 + 10000) // 20000
        self.assertEqual(result["subtotal_cents"], subtotal)
        self.assertEqual(result["discount_cents"], discount)
        self.assertEqual(result["tax_cents"], tax)
        self.assertEqual(result["total_cents"], taxable + tax)
        self.assertEqual(sum(result["line_discounts_cents"]), discount)
        self.assertIsInstance(result["discount_cents"], int)

    def test_no_float_conversion_of_huge_values(self):
        huge = 2**80
        result = invoice([{"unit_price_cents": huge, "quantity": 1}], discount_bps=1)
        expected = (huge * 1 * 2 + 10000) // 20000
        self.assertEqual(result["discount_cents"], expected)


class TestValidation(unittest.TestCase):
    def assert_invalid(self, lines, discount_bps=0, tax_bps=0):
        with self.assertRaises(ValueError):
            invoice(lines, discount_bps=discount_bps, tax_bps=tax_bps)

    def test_container_types(self):
        self.assert_invalid(None)
        self.assert_invalid({"unit_price_cents": 1, "quantity": 1})
        self.assert_invalid("abc")
        self.assert_invalid(b"abc")
        self.assert_invalid(5)
        self.assert_invalid(1.5)

    def test_non_dict_rows(self):
        self.assert_invalid([1])
        self.assert_invalid([["unit_price_cents", 1]])
        self.assert_invalid([None])

    def test_missing_fields(self):
        self.assert_invalid([{"unit_price_cents": 1}])
        self.assert_invalid([{"quantity": 1}])
        self.assert_invalid([{}])

    def test_wrong_field_types(self):
        self.assert_invalid([{"unit_price_cents": 1.0, "quantity": 1}])
        self.assert_invalid([{"unit_price_cents": "1", "quantity": 1}])
        self.assert_invalid([{"unit_price_cents": 1, "quantity": "1"}])
        self.assert_invalid([{"unit_price_cents": 1, "quantity": 1.5}])
        self.assert_invalid([{"unit_price_cents": None, "quantity": 1}])

    def test_booleans_rejected(self):
        self.assert_invalid([{"unit_price_cents": True, "quantity": 1}])
        self.assert_invalid([{"unit_price_cents": 1, "quantity": True}])
        self.assert_invalid([{"unit_price_cents": 1, "quantity": 1}], discount_bps=True)
        self.assert_invalid([{"unit_price_cents": 1, "quantity": 1}], tax_bps=False)

    def test_negative_and_zero(self):
        self.assert_invalid([{"unit_price_cents": -1, "quantity": 1}])
        self.assert_invalid([{"unit_price_cents": 1, "quantity": 0}])
        self.assert_invalid([{"unit_price_cents": 1, "quantity": -3}])

    def test_bps_ranges(self):
        ok = [{"unit_price_cents": 100, "quantity": 1}]
        self.assert_invalid(ok, discount_bps=-1)
        self.assert_invalid(ok, discount_bps=10001)
        self.assert_invalid(ok, tax_bps=-1)
        self.assert_invalid(ok, tax_bps=5001)
        self.assert_invalid(ok, discount_bps=1.0)
        self.assert_invalid(ok, tax_bps="100")
        # boundaries are valid
        invoice(ok, discount_bps=10000, tax_bps=5000)
        invoice(ok, discount_bps=0, tax_bps=0)

    def test_invalid_later_row_still_raises(self):
        lines = [
            {"unit_price_cents": 5, "quantity": 1},
            {"unit_price_cents": 5},
        ]
        self.assert_invalid(lines)


class TestInputPreservation(unittest.TestCase):
    def test_lines_not_mutated(self):
        lines = [
            {"unit_price_cents": 300, "quantity": 2, "sku": "A"},
            {"unit_price_cents": 1, "quantity": 1},
        ]
        snapshot = copy.deepcopy(lines)
        invoice(lines, discount_bps=1234, tax_bps=500)
        self.assertEqual(lines, snapshot)

    def test_returned_list_is_fresh(self):
        lines = [{"unit_price_cents": 10, "quantity": 1}]
        first = invoice(lines, discount_bps=5000)
        first["line_discounts_cents"].append(99)
        second = invoice(lines, discount_bps=5000)
        self.assertEqual(second["line_discounts_cents"], [5])

    def test_failure_does_not_mutate(self):
        lines = [{"unit_price_cents": -5, "quantity": 1}, {"unit_price_cents": 1}]
        snapshot = copy.deepcopy(lines)
        with self.assertRaises(ValueError):
            invoice(lines, discount_bps=100)
        self.assertEqual(lines, snapshot)

    def test_tuple_of_dicts_accepted_without_mutation(self):
        lines = ({"unit_price_cents": 4, "quantity": 2},)
        result = invoice(lines, discount_bps=5000)
        self.assertEqual(result["discount_cents"], 4)
        self.assertEqual(lines, ({"unit_price_cents": 4, "quantity": 2},))


class TestInvariants(unittest.TestCase):
    def test_allocation_sums_and_bounds(self):
        cases = [
            [
                {"unit_price_cents": 1, "quantity": 1},
                {"unit_price_cents": 2, "quantity": 3},
                {"unit_price_cents": 7, "quantity": 2},
            ],
            [{"unit_price_cents": 3, "quantity": 1} for _ in range(5)],
            [{"unit_price_cents": 0, "quantity": 1}, {"unit_price_cents": 5, "quantity": 2}],
        ]
        for lines in cases:
            for bps in (0, 1, 2500, 5000, 9999, 10000):
                result = invoice(lines, discount_bps=bps, tax_bps=500)
                self.assertEqual(
                    sum(result["line_discounts_cents"]), result["discount_cents"]
                )
                self.assertEqual(len(result["line_discounts_cents"]), len(lines))
                self.assertTrue(all(d >= 0 for d in result["line_discounts_cents"]))
                self.assertEqual(
                    result["total_cents"],
                    result["subtotal_cents"] - result["discount_cents"] + result["tax_cents"],
                )
                self.assertLessEqual(result["discount_cents"], result["subtotal_cents"])


if __name__ == "__main__":
    unittest.main()
