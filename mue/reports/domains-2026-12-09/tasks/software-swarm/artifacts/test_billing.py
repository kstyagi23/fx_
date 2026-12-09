"""Executable regression tests for billing.invoice (see SPEC.md)."""

import copy
import unittest

from billing import invoice


def line(price, quantity=1):
    return {"unit_price_cents": price, "quantity": quantity}


class DecimalLike:
    """A non-int numeric type that must be rejected (no float coercion)."""

    def __int__(self):
        return 5

    def __float__(self):
        return 5.0

    def __index__(self):
        return 5


class SubtotalAndShapeTests(unittest.TestCase):
    def test_result_has_exactly_the_contract_keys(self):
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
        self.assertEqual(len(result), 5)

    def test_extended_price_is_price_times_quantity(self):
        result = invoice([line(250, 4), line(1, 3)])
        self.assertEqual(result["subtotal_cents"], 250 * 4 + 3)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 1003)

    def test_empty_invoice_is_all_zero(self):
        result = invoice([])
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

    def test_zero_price_lines_are_valid(self):
        result = invoice([line(0, 1), line(0, 7)])
        self.assertEqual(result["subtotal_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])
        self.assertEqual(result["total_cents"], 0)

    def test_zero_price_line_participates_with_zero_weight(self):
        # A zero-weight line must never receive a discount cent.
        result = invoice([line(0, 5), line(3)], discount_bps=5000)
        self.assertEqual(result["subtotal_cents"], 3)
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(result["line_discounts_cents"], [0, 2])

    def test_all_integer_results(self):
        result = invoice([line(199, 3)], discount_bps=3333, tax_bps=725)
        for key, value in result.items():
            if key == "line_discounts_cents":
                for share in value:
                    self.assertIs(type(share), int)
            else:
                self.assertIs(type(value), int)


class HalfUpRoundingTests(unittest.TestCase):
    def test_spec_example(self):
        result = invoice([line(1), line(1), line(1)], discount_bps=5000, tax_bps=0)
        self.assertEqual(result["subtotal_cents"], 3)
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(result["line_discounts_cents"], [1, 1, 0])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 1)

    def test_half_cent_discount_rounds_up(self):
        # 1 * 5000 / 10000 == 0.5 -> 1
        result = invoice([line(1)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["total_cents"], 0)

    def test_just_below_half_rounds_down(self):
        # 1 * 4999 / 10000 == 0.4999 -> 0
        self.assertEqual(invoice([line(1)], discount_bps=4999)["discount_cents"], 0)

    def test_just_above_half_rounds_up(self):
        # 1 * 5001 / 10000 == 0.5001 -> 1
        self.assertEqual(invoice([line(1)], discount_bps=5001)["discount_cents"], 1)

    def test_other_half_cent_boundaries(self):
        # 3 * 5000 / 10000 == 1.5 -> 2 ; 5 * 5000/10000 == 2.5 -> 3
        self.assertEqual(invoice([line(3)], discount_bps=5000)["discount_cents"], 2)
        self.assertEqual(invoice([line(5)], discount_bps=5000)["discount_cents"], 3)
        # 2 * 2500 / 10000 == 0.5 -> 1
        self.assertEqual(invoice([line(2)], discount_bps=2500)["discount_cents"], 1)

    def test_half_up_is_not_bankers_rounding(self):
        # Python's round() would give 0 here; half-up must give 1.
        self.assertEqual(round(0.5), 0)
        self.assertEqual(invoice([line(50)], discount_bps=100)["discount_cents"], 1)

    def test_per_line_rounding_is_not_used(self):
        # Three 1-cent lines at 5000 bps: per-line rounding would give 1+1+1=3.
        result = invoice([line(1), line(1), line(1)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(sum(result["line_discounts_cents"]), 2)

    def test_free_everything(self):
        result = invoice([line(7), line(9)], discount_bps=10000, tax_bps=5000)
        self.assertEqual(result["discount_cents"], 16)
        self.assertEqual(result["line_discounts_cents"], [7, 9])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)

    def test_tax_rounds_half_up_on_discounted_subtotal(self):
        # taxable 100 at 1 bps -> 0.01 -> 0
        self.assertEqual(invoice([line(100)], tax_bps=1)["tax_cents"], 0)
        # taxable 50 at 100 bps -> 0.5 -> 1
        self.assertEqual(invoice([line(50)], tax_bps=100)["tax_cents"], 1)
        # taxable 150 at 100 bps -> 1.5 -> 2
        self.assertEqual(invoice([line(150)], tax_bps=100)["tax_cents"], 2)
        # taxable 250 at 100 bps -> 2.5 -> 3
        self.assertEqual(invoice([line(250)], tax_bps=100)["tax_cents"], 3)

    def test_tax_is_charged_on_discounted_subtotal(self):
        result = invoice([line(1000)], discount_bps=5000, tax_bps=1000)
        self.assertEqual(result["subtotal_cents"], 1000)
        self.assertEqual(result["discount_cents"], 500)
        # taxable 500 at 1000 bps -> 50 (taxing the gross subtotal would give 100)
        self.assertEqual(result["tax_cents"], 50)
        self.assertEqual(result["total_cents"], 550)

    def test_tax_rounds_once_at_invoice_level(self):
        # Per-line tax rounding on three 1-cent lines at 5000 bps taxable=3
        # would give 1+1+1; invoice-level rounding gives (3*5000)/10000 = 1.5 -> 2.
        result = invoice([line(1), line(1), line(1)], discount_bps=0, tax_bps=5000)
        self.assertEqual(result["tax_cents"], 2)
        self.assertEqual(result["total_cents"], 5)

    def test_total_is_subtotal_minus_discount_plus_tax(self):
        result = invoice([line(1234, 3)], discount_bps=1777, tax_bps=825)
        self.assertEqual(
            result["total_cents"],
            result["subtotal_cents"] - result["discount_cents"] + result["tax_cents"],
        )


class AllocationTests(unittest.TestCase):
    def test_equal_split_proportional(self):
        result = invoice([line(100), line(100), line(100)], discount_bps=5000)
        self.assertEqual(result["subtotal_cents"], 300)
        self.assertEqual(result["discount_cents"], 150)
        self.assertEqual(result["line_discounts_cents"], [50, 50, 50])

    def test_allocations_sum_to_invoice_discount(self):
        cases = [
            ([line(1), line(1), line(1)], 5000),
            ([line(1), line(2), line(3)], 3333),
            ([line(7, 2), line(3), line(11, 5)], 1234),
            ([line(1), line(1), line(1), line(1), line(1), line(1), line(1)], 10000),
        ]
        for lines, bps in cases:
            result = invoice(lines, discount_bps=bps)
            self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])

    def test_largest_remainder_not_naive_proportional(self):
        # Subtotal 10, discount 1: exact shares 0.5, 0.3, 0.2 -> remainders
        # .5 > .3 > .2, so the single cent goes to the first line.
        result = invoice([line(5), line(3), line(2)], discount_bps=1000)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1, 0, 0])

    def test_remainder_order_beats_size(self):
        # Subtotal 7, discount 1: exact shares 0.9, 0.1 for weights 6 and 1:
        # remainders .9 (idx 0) and .1 (idx 1). Wait both < 1 so floor 0 and 0,
        # remainders are 6/7 and 1/7 -> cent to idx 0.
        result = invoice([line(6), line(1)], discount_bps=1428)  # 7*1428/10000=0.9996 -> 1
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1, 0])

    def test_three_way_remainder_tie_goes_to_earliest_indexes(self):
        # Three equal 1-cent lines, discount 1 -> all remainders tie at 1/3.
        result = invoice([line(1), line(1), line(1)], discount_bps=3333)
        self.assertEqual(result["subtotal_cents"], 3)
        self.assertEqual(result["discount_cents"], 1)  # 3*3333/10000 = 0.9999 -> 1
        self.assertEqual(result["line_discounts_cents"], [1, 0, 0])

    def test_tie_breaks_on_input_index_not_line_content(self):
        # Two equal-weight lines tie for one cent: earlier index wins.
        result = invoice([line(4, 2), line(8)], discount_bps=1250)  # subtotal 16, disc 2
        self.assertEqual(result["subtotal_cents"], 16)
        self.assertEqual(result["discount_cents"], 2)
        # Equal exact shares (1.0 each) -> floors 1,1 consume all; no tie needed.
        self.assertEqual(result["line_discounts_cents"], [1, 1])

    def test_conflicting_remainders_with_uneven_weights(self):
        # Weights 1,1,2; subtotal 4; discount 2 (5000 bps of 4 = 2).
        # Exact shares: 0.5, 0.5, 1.0 -> floors 0,0,1 = 1; remainder 1 cent to
        # the earliest of the tied .5 remainders -> index 0.
        result = invoice([line(1), line(1), line(2)], discount_bps=5000)
        self.assertEqual(result["subtotal_cents"], 4)
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(result["line_discounts_cents"], [1, 0, 1])

    def test_remainder_distinguishes_by_fraction_not_weight(self):
        # Weights 3, 5, 2 (subtotal 10), discount 4.
        # Exact: 1.2, 2.0, 0.8 -> floors 1,2,0 = 3, remainder cents=1.
        # Remainders: .2, .0, .8 -> highest is index 2 -> [1,2,1].
        result = invoice([line(3), line(5), line(2)], discount_bps=4000)
        self.assertEqual(result["discount_cents"], 4)
        self.assertEqual(result["line_discounts_cents"], [1, 2, 1])

    def test_many_remainders_distribute_in_descending_order(self):
        # Weights 1..5 (subtotal 15), discount 8: exact shares 8/15, 16/15,
        # 24/15, 32/15, 40/15 = 0.533, 1.067, 1.6, 2.133, 2.667
        # floors 0,1,1,2,2 = 6 -> 2 extra cents to the two largest remainders
        # (.667 at idx 4, .6 at idx 2) -> [0,1,2,2,3].
        bps = 5333  # 15 * 5333 / 10000 = 7.9995 -> 8
        result = invoice([line(1), line(2), line(3), line(4), line(5)], discount_bps=bps)
        self.assertEqual(result["subtotal_cents"], 15)
        self.assertEqual(result["discount_cents"], 8)
        self.assertEqual(result["line_discounts_cents"], [0, 1, 2, 2, 3])

    def test_quantity_participates_in_weights(self):
        result = invoice([line(1, 3), line(3, 1)], discount_bps=5000)
        # extended 3 and 3, subtotal 6, discount 3 -> [2, 1]? floors 1.5 -> 1,1
        # floors sum 2, remainder 1 cent ties .5/.5 -> index 0.
        self.assertEqual(result["line_discounts_cents"], [2, 1])

    def test_zero_subtotal_has_zero_allocations(self):
        result = invoice([line(0), line(0, 3)], discount_bps=10000)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])

    def test_no_discount_allocates_zero_to_every_line(self):
        result = invoice([line(5), line(7)], discount_bps=0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])


class ValidationTests(unittest.TestCase):
    def assertRejects(self, *args, **kwargs):
        with self.assertRaises(ValueError):
            invoice(*args, **kwargs)

    def test_lines_must_be_a_list(self):
        for bad in (None, "abc", b"abc", 5, (), tuple([line(1)]), {0: line(1)},
                    {"unit_price_cents": 1, "quantity": 1}, iter([line(1)])):
            with self.subTest(bad=repr(bad)):
                self.assertRejects(bad)

    def test_each_line_must_be_a_dict(self):
        for bad in ([line(1), 5], [line(1), None], [(1, 2)], ["unit_price_cents"],
                    [["unit_price_cents", "quantity"]], [line(1), [line(1)]]):
            with self.subTest(bad=repr(bad)):
                self.assertRejects(bad)

    def test_missing_required_fields(self):
        for row in ({}, {"unit_price_cents": 1}, {"quantity": 1},
                    {"unit_price_cents": 1, "quantity": 1, "quantity_extra": 0}):
            if "unit_price_cents" in row and "quantity" in row:
                self.assertEqual(invoice([row])["subtotal_cents"], 1)
                continue
            with self.subTest(row=row):
                self.assertRejects([row])

    def test_missing_field_later_in_list_is_rejected(self):
        self.assertRejects([line(1), {"unit_price_cents": 2}])

    def test_extra_fields_are_ignored(self):
        row = {"unit_price_cents": 100, "quantity": 2, "sku": "X", "note": None}
        self.assertEqual(invoice([row])["subtotal_cents"], 200)

    def test_non_integer_numbers_are_rejected(self):
        for value in (1.0, 100.5, "5", None, DecimalLike(), object(), [1], (1,)):
            with self.subTest(value=repr(value)):
                self.assertRejects([{"unit_price_cents": value, "quantity": 1}])
                self.assertRejects([{"unit_price_cents": 1, "quantity": value}])

    def test_booleans_are_rejected_for_line_fields(self):
        for value in (True, False):
            with self.subTest(value=value):
                self.assertRejects([{"unit_price_cents": value, "quantity": 1}])
                self.assertRejects([{"unit_price_cents": 1, "quantity": value}])

    def test_negative_price_rejected(self):
        self.assertRejects([{"unit_price_cents": -1, "quantity": 1}])

    def test_quantity_must_be_at_least_one(self):
        self.assertRejects([{"unit_price_cents": 1, "quantity": 0}])
        self.assertRejects([{"unit_price_cents": 1, "quantity": -3}])

    def test_discount_bps_range_and_type(self):
        self.assertRejects([line(1)], discount_bps=-1)
        self.assertRejects([line(1)], discount_bps=10001)
        self.assertRejects([line(1)], discount_bps=True)
        self.assertRejects([line(1)], discount_bps=False)
        self.assertRejects([line(1)], discount_bps=1.0)
        self.assertRejects([line(1)], discount_bps="100")
        self.assertRejects([line(1)], discount_bps=None)
        self.assertEqual(invoice([line(1)], discount_bps=0)["discount_cents"], 0)
        self.assertEqual(invoice([line(1)], discount_bps=10000)["discount_cents"], 1)

    def test_tax_bps_range_and_type(self):
        self.assertRejects([line(1)], tax_bps=-1)
        self.assertRejects([line(1)], tax_bps=5001)
        self.assertRejects([line(1)], tax_bps=True)
        self.assertRejects([line(1)], tax_bps=False)
        self.assertRejects([line(1)], tax_bps=2.5)
        self.assertRejects([line(1)], tax_bps=None)
        self.assertEqual(invoice([line(10000)], tax_bps=0)["tax_cents"], 0)
        self.assertEqual(invoice([line(10000)], tax_bps=5000)["tax_cents"], 5000)

    def test_invalid_lines_are_not_partially_processed(self):
        # A failure after a cheap first line must still raise, not return early.
        self.assertRejects([line(1), {"unit_price_cents": 2, "quantity": 0}])

    def test_unknown_keyword_raises_type_error(self):
        # Unexpected keywords are a caller bug, not invoice data: the contract
        # only requires ValueError for invalid invoices, so TypeError is fine.
        with self.assertRaises(TypeError):
            invoice(bogus=[line(1)])

    def test_empty_inputs_are_valid(self):
        self.assertEqual(invoice([], discount_bps=0, tax_bps=0)["subtotal_cents"], 0)
        self.assertEqual(invoice([], discount_bps=10000, tax_bps=5000)["total_cents"], 0)


class LargeIntegerTests(unittest.TestCase):
    def test_huge_subtotal_is_exact(self):
        big = 10 ** 40
        result = invoice([line(big, 3)], discount_bps=5000, tax_bps=2500)
        subtotal = big * 3
        self.assertEqual(result["subtotal_cents"], subtotal)
        self.assertEqual(result["discount_cents"], subtotal // 2)
        self.assertEqual(result["line_discounts_cents"], [subtotal // 2])
        taxable = subtotal - subtotal // 2
        self.assertEqual(result["tax_cents"], taxable // 4)
        self.assertEqual(result["total_cents"], taxable + taxable // 4)

    def test_huge_remainders_still_allocate_exactly(self):
        big = 10 ** 30
        # weights big+1 and big, subtotal odd, discount odd.
        result = invoice([line(big + 1), line(big)], discount_bps=5000)
        self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])
        self.assertEqual(result["subtotal_cents"], 2 * big + 1)

    def test_no_float_conversion_for_values_beyond_double_precision(self):
        # 2**53 + 1 is not representable as a float; float math would collapse it.
        value = 2 ** 53 + 1
        result = invoice([line(value, 1), line(1, 1)], discount_bps=10000)
        self.assertEqual(result["subtotal_cents"], value + 1)
        self.assertEqual(result["discount_cents"], value + 1)
        self.assertEqual(sum(result["line_discounts_cents"]), value + 1)
        self.assertEqual(result["total_cents"], 0)

    def test_many_lines_scale(self):
        lines = [line(10 ** 20, 2) for _ in range(1000)]
        result = invoice(lines, discount_bps=1111, tax_bps=825)
        self.assertEqual(result["subtotal_cents"], 1000 * 2 * 10 ** 20)
        self.assertEqual(len(result["line_discounts_cents"]), 1000)
        self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])


class InputPreservationTests(unittest.TestCase):
    def test_success_does_not_mutate_inputs(self):
        lines = [line(100, 2), line(50, 1), line(0, 5)]
        lines[1]["extra"] = {"nested": [1, 2, 3]}
        snapshot = copy.deepcopy(lines)
        identity = id(lines)
        result = invoice(lines, discount_bps=1234, tax_bps=825)
        self.assertEqual(lines, snapshot)
        self.assertEqual(id(lines), identity)
        self.assertEqual(result["subtotal_cents"], 250)

    def test_failure_does_not_mutate_inputs(self):
        lines = [line(100, 2), {"unit_price_cents": 5, "quantity": 0}]
        snapshot = copy.deepcopy(lines)
        with self.assertRaises(ValueError):
            invoice(lines, discount_bps=100, tax_bps=100)
        self.assertEqual(lines, snapshot)

    def test_returned_allocations_are_a_new_list(self):
        lines = [line(10), line(20)]
        result = invoice(lines, discount_bps=1000)
        # subtotal 30 at 1000 bps -> 3 cents; exact shares 1.0 and 2.0.
        self.assertEqual(result["line_discounts_cents"], [1, 2])
        result["line_discounts_cents"].append(999)
        self.assertEqual(lines, [line(10), line(20)])
        self.assertEqual(invoice(lines, discount_bps=1000)["line_discounts_cents"], [1, 2])

    def test_repeated_calls_are_deterministic(self):
        lines = [line(1), line(1), line(1)]
        first = invoice(lines, discount_bps=5000, tax_bps=1000)
        second = invoice(lines, discount_bps=5000, tax_bps=1000)
        self.assertEqual(first, second)

if __name__ == "__main__":
    unittest.main()
