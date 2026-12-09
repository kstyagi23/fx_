"""Independent verification of forecast.json against SPEC.md.

Re-derives every figure from forecast-input.json with a separate
implementation (fractions.Fraction for exact half-up) and asserts:
  * all field values match
  * cash / debt roll-forward identities
  * credit-limit bound and no draw+repay in one month
  * scenario summary fields
Also checks the script CLI reproduces the committed file byte-for-byte.
"""

import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUT = HERE / "forecast-input.json"
OUTPUT = HERE / "forecast.json"


def half_up(value):
    """Round a Fraction half-up (away from zero) to int."""
    n, d = value.numerator, value.denominator
    if n < 0:
        return -((-2 * n + d) // (2 * d))
    return (2 * n + d) // (2 * d)


def pct(amount, rate_bps):
    return half_up(Fraction(amount * rate_bps, 10000))


def expected(cfg, scen):
    min_res = cfg["minimum_reserve_cents"]
    limit = cfg["credit_limit_cents"]
    cash = cfg["opening_cash_cents"]
    debt = cfg["opening_debt_cents"]
    rows = []
    uncollected = None
    for m in cfg["months"]:
        sales = pct(m["sales_cents"], scen["sales_bps"])
        collected = pct(sales, scen["same_month_collection_bps"])
        receipts = collected + (
            cfg["opening_receivables_cents"] if uncollected is None else uncollected
        )
        uncollected = sales - collected
        varcost = pct(sales, cfg["variable_cost_bps"])
        interest = pct(debt, cfg["monthly_interest_bps"])
        pre = (
            cash
            + receipts
            - varcost
            - m["fixed_cost_cents"]
            - m["capex_cents"]
            - m["tax_cents"]
            - interest
        )
        draw = repay = 0
        if pre < min_res:
            draw = min(min_res - pre, limit - debt)
        elif pre > min_res:
            repay = min(pre - min_res, debt)
        cash = pre + draw - repay
        debt = debt + draw - repay
        rows.append({
            "month": m["month"], "sales_cents": sales,
            "receipts_cents": receipts, "variable_cost_cents": varcost,
            "interest_cents": interest, "prefinancing_cash_cents": pre,
            "draw_cents": draw, "repayment_cents": repay,
            "ending_cash_cents": cash, "ending_debt_cents": debt,
            "reserve_shortfall_cents": max(0, min_res - cash),
        })
    return rows


def main():
    cfg = json.loads(INPUT.read_text(encoding="utf-8"))
    got = json.loads(OUTPUT.read_text(encoding="utf-8"))
    min_res = cfg["minimum_reserve_cents"]
    limit = cfg["credit_limit_cents"]
    checks = 0

    assert set(got) == {"base", "stress"}, sorted(got)

    for name, scen in cfg["scenarios"].items():
        rows = expected(cfg, scen)
        out = got[name]
        assert out["months"] == rows, f"{name}: month rows differ"
        assert [r["month"] for r in rows] == [m["month"] for m in cfg["months"]]

        breach = next((r["month"] for r in rows if r["ending_cash_cents"] < min_res), None)
        neg = next((r["month"] for r in rows if r["ending_cash_cents"] < 0), None)
        assert out["first_reserve_breach"] == breach
        assert out["first_negative_cash"] == neg
        assert out["peak_debt_cents"] == max([cfg["opening_debt_cents"]] + [r["ending_debt_cents"] for r in rows])
        assert out["max_reserve_shortfall_cents"] == max(r["reserve_shortfall_cents"] for r in rows)

        prior_cash = cfg["opening_cash_cents"]
        prior_debt = cfg["opening_debt_cents"]
        for r in rows:
            # accounting identities
            assert r["prefinancing_cash_cents"] == (
                prior_cash + r["receipts_cents"] - r["variable_cost_cents"]
                - next(m["fixed_cost_cents"] for m in cfg["months"] if m["month"] == r["month"])
                - next(m["capex_cents"] for m in cfg["months"] if m["month"] == r["month"])
                - next(m["tax_cents"] for m in cfg["months"] if m["month"] == r["month"])
                - r["interest_cents"]
            ), f"{name} {r['month']}: prefinancing identity"
            assert r["ending_cash_cents"] == r["prefinancing_cash_cents"] + r["draw_cents"] - r["repayment_cents"]
            assert r["ending_debt_cents"] == prior_debt + r["draw_cents"] - r["repayment_cents"]
            # credit bound and no simultaneous draw/repay
            assert 0 <= r["ending_debt_cents"] <= limit, f"{name} {r['month']}: credit bound"
            assert min(r["draw_cents"], r["repayment_cents"]) == 0
            assert min(r["draw_cents"], r["repayment_cents"]) >= 0
            # a draw only occurs when prefinancing is below reserve
            if r["draw_cents"]:
                assert r["prefinancing_cash_cents"] < min_res
            if r["repayment_cents"]:
                assert r["prefinancing_cash_cents"] > min_res
            assert r["interest_cents"] == pct(prior_debt, cfg["monthly_interest_bps"])
            prior_cash, prior_debt = r["ending_cash_cents"], r["ending_debt_cents"]
            checks += 1
        print(f"{name}: {len(rows)} months OK; breach={breach} negative={neg} "
              f"peak_debt={out['peak_debt_cents']} max_shortfall={out['max_reserve_shortfall_cents']}")

    # determinism: the CLI reproduces the committed artifact exactly
    subprocess.run([sys.executable, str(HERE / "forecast.py"), str(INPUT), str(HERE / "_regen.json")], check=True)
    assert (HERE / "_regen.json").read_text(encoding="utf-8") == OUTPUT.read_text(encoding="utf-8")
    (HERE / "_regen.json").unlink()
    print(f"ALL CHECKS PASSED ({checks} month-rows verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
