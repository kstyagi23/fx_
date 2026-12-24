#!/usr/bin/env python3
"""Executable regression tests for billing.invoice (see SPEC.md).

Run with:  python -m unittest -v test_billing
"""

import copy
import random
import unittest

from billing import invoice

KEYS = {
    "subtotal_cents",
    "discount_cents",
    "line_discounts_cents",
    "tax_cents",
    "total_cents",
}


def line(price, quantity=1, **extra):
    row = {"unit_price_cents": price, "quantity": quantity}
    row.update(extra)
    return row


class SpecExampleTest(unittest.TestCase):
    def test_spec_example(self):
        result = invoice(
            [line(1), line(1), line(1)], discount_bps=5000, tax_bps=0
        )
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


class RoundingTest(unittest.TestCase):
    def test_discount_half_cent_rounds_up(self):
        # 10 * 500 / 10000 == 0.5 -> 1 (banker's rounding would give 0)
        result = invoice([line(10)], discount_bps=500)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1])

    def test_discount_just_below_half_cent_rounds_down(self):
        # 10 * 499 / 10000 == 0.499 -> 0
        result = invoice([line(10)], discount_bps=499)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0])

    def test_discount_just_above_half_cent_rounds_up(self):
        # 10 * 501 / 10000 == 0.501 -> 1
        result = invoice([line(10)], discount_bps=501)
        self.assertEqual(result["discount_cents"], 1)

    def test_tax_half_cent_rounds_up(self):
        # taxable 10, tax 500 bps == 0.5 -> 1
        result = invoice([line(10)], tax_bps=500)
        self.assertEqual(result["tax_cents"], 1)
        self.assertEqual(result["total_cents"], 11)

    def test_tax_just_below_half_cent_rounds_down(self):
        result = invoice([line(10)], tax_bps=499)
        self.assertEqual(result["tax_cents"], 0)

    def test_one_cent_discount_at_half_bps(self):
        # 1 * 5000 / 10000 == 0.5 -> 1
        result = invoice([line(1)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1])
        self.assertEqual(result["total_cents"], 0)

    def test_discount_rounds_once_at_invoice_level_not_per_line(self):
        # 3 lines of 1 cent at 1667 bps:
        # exact invoice discount = 3 * 1667 / 10000 = 0.5001 -> 1.
        # Per-line rounding would yield three separate 0.1667 -> 0 shares.
        result = invoice([line(1), line(1), line(1)], discount_bps=1667)
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1, 0, 0])


class TaxTest(unittest.TestCase):
    def test_tax_is_on_discounted_subtotal(self):
        # subtotal 1000, discount 10% = 100, taxable 900, tax 10% = 90
        result = invoice([line(1000)], discount_bps=1000, tax_bps=1000)
        self.assertEqual(result["subtotal_cents"], 1000)
        self.assertEqual(result["discount_cents"], 100)
        self.assertEqual(result["tax_cents"], 90)
        self.assertEqual(result["total_cents"], 990)

    def test_full_discount_leaves_zero_taxable_and_zero_tax(self):
        result = invoice([line(999, 3)], discount_bps=10000, tax_bps=5000)
        self.assertEqual(result["subtotal_cents"], 2997)
        self.assertEqual(result["discount_cents"], 2997)
        self.assertEqual(result["line_discounts_cents"], [2997])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)

    def test_default_bps_are_zero(self):
        result = invoice([line(250, 2)])
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 500)


class AllocationTest(unittest.TestCase):
    def test_allocations_sum_to_invoice_discount(self):
        result = invoice([line(100), line(200), line(300)], discount_bps=1234)
        # subtotal 600, discount = round_half_up(600*1234/10000) = 74 (74.04)
        self.assertEqual(result["subtotal_cents"], 600)
        self.assertEqual(result["discount_cents"], 74)
        self.assertEqual(sum(result["line_discounts_cents"]), 74)
        # exact shares: 74*100/600=12.33, 74*200/600=24.67, 74*300/600=37.0
        self.assertEqual(result["line_discounts_cents"], [12, 25, 37])

    def test_full_discount_bps_allocates_extended_prices(self):
        # At 10000 bps, discount == subtotal so shares are exact: [300, 200, 100]
        result = invoice([line(300), line(200), line(100)], discount_bps=10000)
        self.assertEqual(result["discount_cents"], 600)
        self.assertEqual(result["line_discounts_cents"], [300, 200, 100])

    def test_largest_remainder_not_round_robin(self):
        # subtotal 600, 1667 bps -> discount 100.02 -> 100
        # exact shares: 100*300/600=50, 100*200/600=33.33, 100*100/600=16.67
        # floors [50, 33, 16] = 99, leftover 1 -> largest remainder (index 2)
        result = invoice([line(300), line(200), line(100)], discount_bps=1667)
        self.assertEqual(result["discount_cents"], 100)
        self.assertEqual(result["line_discounts_cents"], [50, 33, 17])

    def test_ties_go_to_earlier_indexes(self):
        # four equal 25-cent lines, discount 2 -> remainders all equal
        result = invoice([line(25)] * 4, discount_bps=200)
        self.assertEqual(result["discount_cents"], 2)
        self.assertEqual(result["line_discounts_cents"], [1, 1, 0, 0])

    def test_single_leftover_goes_to_first_index(self):
        result = invoice([line(1), line(1), line(1)], discount_bps=3333)
        # discount = 3*3333/10000 = 0.9999 -> 1
        self.assertEqual(result["discount_cents"], 1)
        self.assertEqual(result["line_discounts_cents"], [1, 0, 0])

    def test_multiple_leftovers_skip_zero_remainders(self):
        # extended [10, 20, 30], subtotal 60, discount at 833 bps = 5
        # shares: 5*10/60=0.83 rem 50/60, 5*20/60=1.67 rem 40/60,
        #         5*30/60=2.5 rem 30/60
        # floors [0, 1, 2] = 3, leftover 2 -> indexes 0 and 1
        result = invoice([line(10), line(20), line(30)], discount_bps=833)
        self.assertEqual(result["discount_cents"], 5)
        self.assertEqual(result["line_discounts_cents"], [1, 2, 2])

    def test_allocation_order_matches_input_order(self):
        result = invoice(
            [line(1), line(2), line(3)], discount_bps=5000, tax_bps=0
        )
        # subtotal 6, discount 3, shares exact: 0.5, 1, 1.5 -> floors [0,1,1]
        # leftover 1 -> remainder of index 0 is 3/6, index 2 is 3/6 -> tie, index 0
        self.assertEqual(result["line_discounts_cents"], [1, 1, 1])
        self.assertEqual(result["discount_cents"], 3)

    def test_quantity_multiplies_extended_price(self):
        result = invoice(
            [line(100, 3), line(150, 1)], discount_bps=5000, tax_bps=1000
        )
        # extended [300, 150], subtotal 450, discount 225
        # shares exact: 150 and 75 -> [150, 75]
        self.assertEqual(result["subtotal_cents"], 450)
        self.assertEqual(result["discount_cents"], 225)
        self.assertEqual(result["line_discounts_cents"], [150, 75])
        self.assertEqual(result["tax_cents"], 23)  # 2250 / 10000 = 22.5 -> 23
        self.assertEqual(result["total_cents"], 450 - 225 + 23)

    def test_extra_fields_are_ignored(self):
        rows = [line(500, 2, description="widget", sku="W-1", unit_price=9.99)]
        result = invoice(rows, discount_bps=1000, tax_bps=1000)
        self.assertEqual(result["subtotal_cents"], 1000)
        self.assertEqual(result["discount_cents"], 100)
        self.assertEqual(result["tax_cents"], 90)
        self.assertEqual(result["total_cents"], 990)


class ZeroValueTest(unittest.TestCase):
    def test_empty_lines(self):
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

    def test_empty_lines_with_nonzero_bps(self):
        result = invoice([], discount_bps=10000, tax_bps=5000)
        self.assertEqual(result["subtotal_cents"], 0)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)

    def test_zero_price_lines(self):
        result = invoice(
            [line(0), line(0, 5)], discount_bps=10000, tax_bps=5000
        )
        self.assertEqual(result["subtotal_cents"], 0)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])
        self.assertEqual(result["tax_cents"], 0)
        self.assertEqual(result["total_cents"], 0)

    def test_zero_price_line_mixed_with_priced_line(self):
        result = invoice(
            [line(0), line(7), line(0)], discount_bps=10000, tax_bps=0
        )
        self.assertEqual(result["subtotal_cents"], 7)
        self.assertEqual(result["discount_cents"], 7)
        self.assertEqual(result["line_discounts_cents"], [0, 7, 0])
        self.assertEqual(result["total_cents"], 0)

    def test_zero_discount_bps(self):
        result = invoice([line(3), line(4)], discount_bps=0, tax_bps=0)
        self.assertEqual(result["discount_cents"], 0)
        self.assertEqual(result["line_discounts_cents"], [0, 0])
        self.assertEqual(result["total_cents"], 7)


class LargeIntegerTest(unittest.TestCase):
    def test_no_float_precision_loss(self):
        # 2**53 + 1 is not representable as a float; arithmetic must be exact.
        price = 2 ** 53 + 1
        result = invoice([line(price)], discount_bps=0, tax_bps=0)
        self.assertEqual(result["subtotal_cents"], price)
        self.assertEqual(result["total_cents"], price)
        self.assertIsInstance(result["subtotal_cents"], int)

    def test_huge_values_round_and_allocate_exactly(self):
        price = 10 ** 30
        row = line(price, 3)
        result = invoice([row], discount_bps=3333, tax_bps=1667)
        subtotal = price * 3
        # exact half-up: floor((subtotal*3333*2 + 10000) / 20000)
        discount = (2 * subtotal * 3333 + 10000) // 20000
        taxable = subtotal - discount
        tax = (2 * taxable * 1667 + 10000) // 20000
        self.assertEqual(result["subtotal_cents"], subtotal)
        self.assertEqual(result["discount_cents"], discount)
        self.assertEqual(result["line_discounts_cents"], [discount])
        self.assertEqual(result["tax_cents"], tax)
        self.assertEqual(result["total_cents"], taxable + tax)

    def test_huge_values_split_across_lines(self):
        big = 10 ** 40
        rows = [line(big, 1), line(big + 1, 1), line(big + 2, 1)]
        result = invoice(rows, discount_bps=1234, tax_bps=2500)
        subtotal = 3 * big + 3
        discount = (2 * subtotal * 1234 + 10000) // 20000
        self.assertEqual(result["subtotal_cents"], subtotal)
        self.assertEqual(result["discount_cents"], discount)
        allocations = result["line_discounts_cents"]
        self.assertEqual(len(allocations), 3)
        self.assertEqual(sum(allocations), discount)
        for share in allocations:
            self.assertGreaterEqual(share, 0)
            self.assertLessEqual(share, discount)
        taxable = subtotal - discount
        tax = (2 * taxable * 2500 + 10000) // 20000
        self.assertEqual(result["tax_cents"], tax)

    def test_large_quantity_is_exact(self):
        result = invoice([line(10 ** 18, 10 ** 18)], discount_bps=5000)
        subtotal = 10 ** 36
        self.assertEqual(result["subtotal_cents"], subtotal)
        self.assertEqual(result["discount_cents"], subtotal // 2)
        self.assertEqual(result["line_discounts_cents"], [subtotal // 2])

    def test_float_would_fail_this_rounding(self):
        # subtotal = 2**53 + 1, discount_bps = 1 -> exact 0.9007... -> 1
        # (float math would round subtotal to 2**53 = ...992, still 0.9007)
        # Use bps 5000 instead: exact half is 4503599627370496.5 -> half-up
        # gives 4503599627370497; banker's/float route gives ...496.
        price = 2 ** 53 + 1
        result = invoice([line(price)], discount_bps=5000)
        self.assertEqual(result["discount_cents"], price // 2 + 1)
        self.assertEqual(result["line_discounts_cents"], [price // 2 + 1])


class ValidationTest(unittest.TestCase):
    def assertRejects(self, *args, **kwargs):
        with self.assertRaises(ValueError):
            invoice(*args, **kwargs)

    def test_lines_container_type(self):
        self.assertRejects(None)
        self.assertRejects("abc")
        self.assertRejects(123)
        self.assertRejects({"unit_price_cents": 1, "quantity": 1})
        self.assertRejects(({"unit_price_cents": 1, "quantity": 1},))
        self.assertRejects(iter([line(1)]))

    def test_line_entry_type(self):
        self.assertRejects([1])
        self.assertRejects([None])
        self.assertRejects(["x"])
        self.assertRejects([(1, 1)])
        self.assertRejects([line(1), 5])

    def test_missing_fields(self):
        self.assertRejects([{"unit_price_cents": 1}])
        self.assertRejects([{"quantity": 1}])
        self.assertRejects([{}])
        self.assertRejects([line(1), {"unit_price_cents": 2}])

    def test_unit_price_validation(self):
        self.assertRejects([line(-1)])
        self.assertRejects([line(1.0)])
        self.assertRejects([line(1.5)])
        self.assertRejects([line("1")])
        self.assertRejects([line(None)])
        self.assertRejects([line(True)])
        self.assertRejects([line(False)])
        self.assertRejects([line([1])])
        self.assertRejects([line(1), line(-5)])

    def test_quantity_validation(self):
        self.assertRejects([line(1, 0)])
        self.assertRejects([line(1, -1)])
        self.assertRejects([line(1, 1.0)])
        self.assertRejects([line(1, 2.5)])
        self.assertRejects([line(1, "2")])
        self.assertRejects([line(1, None)])
        self.assertRejects([line(1, True)])
        self.assertRejects([line(1, False)])

    def test_discount_bps_validation(self):
        self.assertRejects([line(1)], discount_bps=-1)
        self.assertRejects([line(1)], discount_bps=10001)
        self.assertRejects([line(1)], discount_bps=1.0)
        self.assertRejects([line(1)], discount_bps="100")
        self.assertRejects([line(1)], discount_bps=None)
        self.assertRejects([line(1)], discount_bps=True)
        self.assertRejects([line(1)], discount_bps=False)

    def test_tax_bps_validation(self):
        self.assertRejects([line(1)], tax_bps=-1)
        self.assertRejects([line(1)], tax_bps=5001)
        self.assertRejects([line(1)], tax_bps=1.0)
        self.assertRejects([line(1)], tax_bps="100")
        self.assertRejects([line(1)], tax_bps=None)
        self.assertRejects([line(1)], tax_bps=True)
        self.assertRejects([line(1)], tax_bps=False)

    def test_boundary_bps_are_accepted(self):
        low = invoice([line(1)], discount_bps=0, tax_bps=0)
        self.assertEqual(low["discount_cents"], 0)
        high = invoice([line(1)], discount_bps=10000, tax_bps=5000)
        self.assertEqual(high["discount_cents"], 1)
        self.assertEqual(high["tax_cents"], 0)

    def test_invalid_input_does_not_partially_validate_silently(self):
        # Second line invalid: whole call must fail, first line untouched.
        rows = [line(5), line(-1)]
        snapshot = copy.deepcopy(rows)
        self.assertRejects(rows, discount_bps=100, tax_bps=100)
        self.assertEqual(rows, snapshot)

    def test_errors_are_value_errors_not_type_or_key_errors(self):
        cases = [
            (([{"unit_price_cents": 1}],), {}),
            ((None,), {}),
            (([line(1)],), {"discount_bps": "x"}),
            (([line(1)],), {"tax_bps": object()}),
        ]
        for args, kwargs in cases:
            try:
                invoice(*args, **kwargs)
            except ValueError:
                pass
            except Exception as exc:  # pragma: no cover - failure path
                self.fail(
                    "expected ValueError, got %s: %s" % (type(exc).__name__, exc)
                )
            else:
                self.fail("expected ValueError for %r %r" % (args, kwargs))


class InputPreservationTest(unittest.TestCase):
    def test_inputs_are_not_mutated(self):
        rows = [
            line(125, 3, note="a"),
            line(0, 1),
            {"quantity": 2, "unit_price_cents": 250, "meta": {"k": [1, 2]}},
        ]
        snapshot = copy.deepcopy(rows)
        result = invoice(rows, discount_bps=1234, tax_bps=777)
        self.assertEqual(rows, snapshot)
        self.assertEqual(sum(result["line_discounts_cents"]), result["discount_cents"])

    def test_returned_list_is_independent_of_input(self):
        row = {"unit_price_cents": 40, "quantity": 1}
        rows = [row]
        result = invoice(rows, discount_bps=5000)
        result["line_discounts_cents"].append(999)
        self.assertEqual(rows, [{"unit_price_cents": 40, "quantity": 1}])
        self.assertEqual(row, {"unit_price_cents": 40, "quantity": 1})

    def test_same_input_twice_gives_same_result(self):
        rows = [line(10, 2), line(33, 1)]
        first = invoice(rows, discount_bps=2500, tax_bps=750)
        second = invoice(rows, discount_bps=2500, tax_bps=750)
        self.assertEqual(first, second)
        self.assertEqual(rows, [line(10, 2), line(33, 1)])


class ContractShapeTest(unittest.TestCase):
    def test_exact_keys(self):
        result = invoice([line(100)], discount_bps=100, tax_bps=100)
        self.assertEqual(set(result.keys()), KEYS)
        self.assertEqual(len(result), 5)
        self.assertIsInstance(result["line_discounts_cents"], list)
        for key in ("subtotal_cents", "discount_cents", "tax_cents", "total_cents"):
            self.assertIsInstance(result[key], int)
            self.assertNotIsInstance(result[key], bool)

    def test_total_identity(self):
        result = invoice([line(123, 2), line(77, 5)], discount_bps=1875, tax_bps=825)
        self.assertEqual(
            result["total_cents"],
            result["subtotal_cents"]
            - result["discount_cents"]
            + result["tax_cents"],
        )


class PropertyTest(unittest.TestCase):
    def test_deterministic_sweep(self):
        rng = random.Random(20261224)
        for _ in range(500):
            count = rng.randint(0, 6)
            rows = [
                line(rng.randint(0, 5000), rng.randint(1, 20))
                for _ in range(count)
            ]
            discount_bps = rng.randint(0, 10000)
            tax_bps = rng.randint(0, 5000)
            snapshot = copy.deepcopy(rows)
            result = invoice(rows, discount_bps=discount_bps, tax_bps=tax_bps)

            self.assertEqual(rows, snapshot)
            self.assertEqual(set(result.keys()), KEYS)

            extended = [r["unit_price_cents"] * r["quantity"] for r in rows]
            subtotal = sum(extended)
            discount = (2 * subtotal * discount_bps + 10000) // 20000
            taxable = subtotal - discount
            tax = (2 * taxable * tax_bps + 10000) // 20000
            allocations = result["line_discounts_cents"]

            self.assertEqual(result["subtotal_cents"], subtotal)
            self.assertEqual(result["discount_cents"], discount)
            self.assertEqual(result["tax_cents"], tax)
            self.assertEqual(result["total_cents"], taxable + tax)
            self.assertEqual(len(allocations), count)
            self.assertEqual(sum(allocations), discount)
            if subtotal == 0:
                self.assertEqual(allocations, [0] * count)
                continue
            for share, ext in zip(allocations, extended):
                exact_floor = (discount * ext) // subtotal
                # Every share is either the floor or the floor plus one cent.
                self.assertIn(share, (exact_floor, exact_floor + 1))
                self.assertGreaterEqual(share, 0)
                if discount == 0:
                    self.assertEqual(share, 0)
            # Lines that cannot be bumped (zero remainder) never receive extra.
            bumped = 0
            for share, ext in zip(allocations, extended):
                product = discount * ext
                if share == product // subtotal + 1:
                    bumped += 1
                    self.assertNotEqual(product % subtotal, 0)
            # No more cents are handed out than the leftover from flooring.
            leftover = discount - sum(
                (discount * ext) // subtotal for ext in extended
            )
            self.assertEqual(bumped, leftover)

    def test_majority_of_cents_goes_to_larger_lines(self):
        rows = [line(900), line(100)]
        result = invoice(rows, discount_bps=1000)
        # subtotal 1000, discount 100 -> exact 90 and 10
        self.assertEqual(result["discount_cents"], 100)
        self.assertEqual(result["line_discounts_cents"], [90, 10])


if __name__ == "__main__":
    unittest.main(verbosity=2)
