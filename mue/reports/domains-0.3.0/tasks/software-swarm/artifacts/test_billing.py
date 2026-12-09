"""Executable regression tests for billing.invoice (contract in SPEC.md).

Run with:  python -m unittest -v test_billing
"""

import copy
import unittest

from billing import invoice


def line(unit_price_cents, quantity=1, **extra):
    row = {"unit_price_cents": unit_price_cents, "quantity": quantity}
    row.update(extra)
    return row


class TestShapeAndKeys(unittest.TestCase):
    def test_returns_exactly_the_contract_keys(self):
        result = invoice([line(100)])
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

    def test_values_are_plain_integers_and_list(self):
        result = invoice([line(333), line(667, 2)], discount_bps=1234, tax_bps=825)
        for key in ("subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
            self.assertIs(type(result[key]), int, key)
        self.assertIs(type(result["line_discounts_cents"]), list)
        for share in result["line_discounts_cents"]:
            self.assertIs(type(share), int)

    def test_defaults_are_zero_rates(self):
        self.assertEqual(
            invoice([line(250, 4)]),
            {
                "subtotal_cents": 1000,
                "discount_cents": 0,
                "line_discounts_cents": [0],
                "tax_cents": 0,
                "total_cents": 1000,
            },
        )


class TestSpecExample(unittest.TestCase):
    def test_three_one_cent_lines_five_thousand_bps(self):
        result = invoice([line(1), line(1), line(1)], discount_bps=5000, tax_bps=0)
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


class TestDiscountRounding(unittest.TestCase):
    def test_exact_half_cent_rounds_up(self):
        # 3 cents at 1667 bps is 0.5001 cents -> 1 cent (up).
        self.assertEqual(invoice([line(3)], discount_bps=1667)["discount_cents"], 1)
        # 1 cent at 5000 bps is exactly 0.5 cents -> 1 cent (half up).
        self.assertEqual(invoice([line(1)], discount_bps=5000)["discount_cents"], 1)
        # 2 cents at 2500 bps is exactly 0.5 cents -> 1 cent (half up).
        self.assertEqual(invoice([line(2)], discount_bps=2500)["discount_cents"], 1)

    def test_just_below_half_cent_rounds_down(self):
        # 499999 bps on 1 cent is 0.499999 cents -> 0.
        self.assertEqual(invoice([line(1)], discount_bps=4999)["discount_cents"], 0)
        # 7499 bps on 2 cents is 1.4998 cents -> 1.
        self.assertEqual(invoice([line(2)], discount_bps=7499)["discount_cents"], 1)

    def test_full_discount_is_the_whole_subtotal(self):
        result = invoice([line(7, 3), line(11)], discount_bps=10000)
        self.assertEqual(result["subtotal_cents"], 32)
        self.assertEqual(result["discount_cents"], 32)
        self.assertEqual(sum(result["line_discounts_cents"]), 32)
        self.assertEqual(result["total_cents"], 0)

    def test_discount_rounds_at_invoice_level_not_per_line(self):
        # Per-line rounding of 0.5 cents twice would give 1+1 = 2; the contract
        # rounds the invoice-level 1.0 cent once, so the discount is exactly 1.
        result = invoice([line(1), line(1)], discount_bps=5000)
        self.assertEqual(result["subtotal_cents"], 2)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1, 0])
        self.assertEqual(result["total_cents"], 1)


class TestAllocation(unittest.TestCase):
    def test_proportional_allocation_with_largest_remainder(self):
        # 2000 cent discount over 6000 cents of lines: floors 333/666/1000,
        # one leftover cent goes to the largest remainder (index 1).
        result = invoice(
            [line(1000), line(2000), line(3000)], discount_bps=3333, tax_bps=825
        )
        self.assertEqual(result["subtotal_cents"], 6000)
        self.assertEqual(result["discount_cents"], 2000)
        self.assertEqual(result["line_discounts_cents"], [333, 667, 1000])
        self.assertEqual(result["tax_cents"], 330)
        self.assertEqual(result["total_cents"], 4330)

    def test_tie_goes_to_earlier_index(self):
        result = invoice([line(1), line(1)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1, 0])

    def test_three_way_tie_goes_to_earliest_indexes(self):
        result = invoice([line(1), line(1), line(1)], discount_bps=5000)
        self.assertEqual(result["line_discounts_cents"], [1, 1, 0])

    def test_allocation_always_sums_to_rounded_discount(self):
        cases = [
            ([line(1), line(2), line(4), line(8)], 3333),
            ([line(3), line(3), line(3), line(1)], 7777),
            ([line(5, 7), line(13, 2), line(1, 99)], 1),
            ([line(999), line(1)], 10000),
            ([line(1), line(1), line(1), line(1), line(1), line(1), line(1)], 6543),
        ]
        for lines, bps in cases:
            with self.subTest(lines=lines, bps=bps):
                result = invoice(lines, discount_bps=bps)
                self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])
                self.assertEqual(len(result["line_discounts_cents"]), len(lines))

    def test_allocation_is_bounded_by_extended_price(self):
        # No line may be discounted by more than its own extended price.
        lines = [line(1), line(1000000)]
        result = invoice(lines, discount_bps=10000)
        self.assertEqual(result["line_discounts_cents"], [1, 1000000])

    def test_zero_discount_gives_zero_allocations(self):
        result = invoice([line(5), line(9)], discount_bps=0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])
        self.assertEqual(result["discount_cents"], 0)

    def test_zero_subtotal_gives_zero_allocations(self):
        result = invoice([line(0), line(0, 5)], discount_bps=10000, tax_bps=5000)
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


class TestTaxAndTotal(unittest.TestCase):
    def test_tax_applies_to_discounted_subtotal(self):
        # subtotal 1000, discount 100 -> taxable 900, tax 8.25% = 74.25 -> 74
        # (half-up on 74.25 gives 74); total 974.
        result = invoice([line(1000)], discount_bps=1000, tax_bps=825)
        self.assertEqual(result["subtotal_cents"], 1000)
        self.assertEqual(result["discount_cents"], 100)
        self.assertEqual(result["tax_cents"], 74)
        self.assertEqual(result["total_cents"], 974)

    def test_tax_half_cent_rounds_up(self):
        # taxable 100 at 500 bps is exactly 5.0; use taxable 10 at 500 bps = 0.5 -> 1
        result = invoice([line(10)], tax_bps=500)
        self.assertEqual(result["tax_cents"], 1)
        self.assertEqual(result["total_cents"], 11)
        # 100 at 125 bps is 1.25 -> 1; 100 at 150 bps is 1.5 -> 2.
        self.assertEqual(invoice([line(100)], tax_bps=125)["tax_cents"], 1)
        self.assertEqual(invoice([line(100)], tax_bps=150)["tax_cents"], 2)

    def test_tax_on_fully_discounted_invoice_is_zero(self):
        result = invoice([line(1)], discount_bps=10000, tax_bps=5000)
        self.assertEqual(
            result,
            {
                "subtotal_cents": 1,
                "discount_cents": 1,
                "line_discounts_cents": [1],
                "tax_cents": 0,
                "total_cents": 0,
            },
        )

    def test_maximum_tax_rate(self):
        result = invoice([line(1000)], tax_bps=5000)
        self.assertEqual(result["tax_cents"], 500)
        self.assertEqual(result["total_cents"], 1500)

    def test_total_is_consistently_derived(self):
        lines = [line(1234, 3), line(999, 7), line(0, 2)]
        for discount in (0, 1, 333, 5000, 9999, 10000):
            for tax in (0, 1, 825, 2500, 5000):
                with self.subTest(discount=discount, tax=tax):
                    result = invoice(lines, discount_bps=discount, tax_bps=tax)
                    self.assertEqual(
                        result["total_cents"],
                        result["subtotal_cents"] - result["discount_cents"] + result["tax_cents"],
                    )
                    self.assertEqual(result["subtotal_cents"], 1234 * 3 + 999 * 7)
                    self.assertLessEqual(result["discount_cents"], result["subtotal_cents"])


class TestZeroAndEmpty(unittest.TestCase):
    def test_empty_lines(self):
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

    def test_empty_lines_with_rates(self):
        result = invoice([], discount_bps=10000, tax_bps=5000)
        self.assertEqual(result["line_discounts_cents"], [])
        self.assertEqual(result["total_cents"], 0)

    def test_zero_price_lines_are_valid(self):
        result = invoice([line(0, 10), line(0, 1)], discount_bps=5000, tax_bps=5000)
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

    def test_zero_priced_line_among_priced_lines_gets_no_discount(self):
        result = invoice([line(0, 4), line(100)], discount_bps=5000)
        self.assertEqual(result["line_discounts_cents"], [0, 50])

    def test_quantity_scales_the_extended_price(self):
        result = invoice([line(25, 4), line(10, 1)])
        self.assertEqual(result["subtotal_cents"], 110)
        self.assertEqual(result["line_discounts_cents"], [0, 0])


class TestLargeIntegers(unittest.TestCase):
    def test_one_trillion_scale(self):
        result = invoice([line(10**30, 3)], discount_bps=1234, tax_bps=2500)
        big = 10**30
        subtotal = 3 * big
        discount = (2 * (subtotal * 1234) + 10000) // 20000
        taxable = subtotal - discount
        tax = (2 * (taxable * 2500) + 10000) // 20000
        self.assertEqual(result["subtotal_cents"], subtotal)
        self.assertEqual(result["discount_cents"], discount)
        self.assertEqual(result["line_discounts_cents"], [discount])
        self.assertEqual(result["tax_cents"], tax)
        self.assertEqual(result["total_cents"], taxable + tax)

    def test_no_float_conversion_loses_precision(self):
        big = 10**24 + 1
        result = invoice([line(big, 1)], discount_bps=1)
        # exact discount is (10**24+1)/10000 = 1.0000000000000000000001e20 cents
        self.assertEqual(result["discount_cents"], big // 10000)
        self.assertEqual(result["subtotal_cents"], big)

    def test_large_allocation_sums_exactly(self):
        big = 10**40 + 7
        lines = [line(big), line(big + 2), line(big + 4)]
        result = invoice(lines, discount_bps=6667, tax_bps=1234)
        self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])
        self.assertEqual(result["subtotal_cents"], 3 * big + 6)


class TestValidation(unittest.TestCase):
    def assertRejects(self, lines, discount_bps=0, tax_bps=0):
        with self.assertRaises(ValueError):
            invoice(lines, discount_bps=discount_bps, tax_bps=tax_bps)

    def test_lines_container_must_be_a_list(self):
        for bad in (None, (), {}, "abc", b"abc", 5, 3.0, set(), iter([])):
            with self.subTest(bad=bad):
                self.assertRejects(bad)

    def test_each_line_must_be_a_dictionary(self):
        for bad in (None, [], (), 5, "x", [1, 2]):
            with self.subTest(bad=bad):
                self.assertRejects([line(1), bad])

    def test_missing_required_fields(self):
        self.assertRejects([{"quantity": 1}])
        self.assertRejects([{"unit_price_cents": 1}])
        self.assertRejects([{}])
        self.assertRejects([line(1), {"unit_price_cents": 2}])

    def test_unit_price_must_be_nonnegative_integer(self):
        for bad in (-1, -10**9, 1.0, 0.5, "1", None, True, False, [1], (1,)):
            with self.subTest(bad=bad):
                self.assertRejects([{"unit_price_cents": bad, "quantity": 1}])

    def test_quantity_must_be_positive_integer(self):
        for bad in (0, -1, 1.0, "1", None, True, False, [1]):
            with self.subTest(bad=bad):
                self.assertRejects([{"unit_price_cents": 1, "quantity": bad}])

    def test_rate_bounds(self):
        self.assertRejects([line(1)], discount_bps=-1)
        self.assertRejects([line(1)], discount_bps=10001)
        self.assertRejects([line(1)], tax_bps=-1)
        self.assertRejects([line(1)], tax_bps=5001)
        self.assertRejects([line(1)], discount_bps=10**9)
        self.assertRejects([line(1)], tax_bps=10**9)

    def test_rate_boundaries_accepted(self):
        self.assertEqual(invoice([line(1)], discount_bps=0, tax_bps=0)["total_cents"], 1)
        self.assertEqual(invoice([line(1)], discount_bps=10000, tax_bps=5000)["total_cents"], 0)

    def test_rates_reject_booleans_and_non_integers(self):
        for bad in (True, False, 1.0, "0", None, [0]):
            with self.subTest(bad=bad):
                self.assertRejects([line(1)], discount_bps=bad)
                self.assertRejects([line(1)], tax_bps=bad)

    def test_extra_fields_are_ignored(self):
        result = invoice(
            [line(100, 2, description="widget", sku="W-1", unit_price_cents_extra=5)],
            discount_bps=1000,
        )
        self.assertEqual(result["subtotal_cents"], 200)
        self.assertEqual(result["discount_cents"], 20)
        self.assertEqual(result["line_discounts_cents"], [20])

    def test_subclasses_considered(self):
        class MyInt(int):
            pass

        # An int subclass is still an integer of the right value.
        self.assertEqual(invoice([line(MyInt(3))])["subtotal_cents"], 3)

    def test_errors_use_valueerror_only(self):
        try:
            invoice([line(-1)])
        except ValueError:
            pass
        else:  # pragma: no cover
            self.fail("expected ValueError")


class TestInputPreservation(unittest.TestCase):
    def _fixture(self):
        return [
            {"unit_price_cents": 1234, "quantity": 2, "meta": {"a": 1}},
            {"unit_price_cents": 0, "quantity": 5},
            {"unit_price_cents": 99, "quantity": 3, "tags": ["x", "y"]},
        ]

    def test_inputs_are_not_mutated(self):
        lines = self._fixture()
        snapshot = copy.deepcopy(lines)
        invoice(lines, discount_bps=4321, tax_bps=825)
        self.assertEqual(lines, snapshot)

    def test_line_order_and_identity_preserved(self):
        lines = self._fixture()
        ids = [id(row) for row in lines]
        invoice(lines, discount_bps=10000)
        self.assertEqual([id(row) for row in lines], ids)

    def test_inputs_preserved_on_error(self):
        lines = [line(1000), {"unit_price_cents": -5, "quantity": 1}]
        snapshot = copy.deepcopy(lines)
        with self.assertRaises(ValueError):
            invoice(lines, discount_bps=5000)
        self.assertEqual(lines, snapshot)

    def test_returned_list_is_not_shared_with_input(self):
        lines = [line(10)]
        result = invoice(lines, discount_bps=5000)
        result["line_discounts_cents"].append(99)
        self.assertEqual(invoice(lines, discount_bps=5000)["line_discounts_cents"], [5])


if __name__ == "__main__":
    unittest.main()
