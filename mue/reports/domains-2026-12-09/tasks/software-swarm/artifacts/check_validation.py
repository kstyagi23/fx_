import billing

cases = [
    ("tuple lines", lambda: billing.invoice(({"unit_price_cents": 1, "quantity": 1},))),
    ("dict lines", lambda: billing.invoice({"unit_price_cents": 1})),
    ("gen lines", lambda: billing.invoice(iter([]))),
    ("None lines", lambda: billing.invoice(None)),
    ("str lines", lambda: billing.invoice("abc")),
    ("line not dict", lambda: billing.invoice(["x"])),
    ("bool price", lambda: billing.invoice([{"unit_price_cents": True, "quantity": 1}])),
    ("bool discount", lambda: billing.invoice([], discount_bps=True)),
    ("bool tax", lambda: billing.invoice([], tax_bps=False)),
    ("float price", lambda: billing.invoice([{"unit_price_cents": 1.0, "quantity": 1}])),
    ("str price", lambda: billing.invoice([{"unit_price_cents": "1", "quantity": 1}])),
    ("neg price", lambda: billing.invoice([{"unit_price_cents": -1, "quantity": 1}])),
    ("zero qty", lambda: billing.invoice([{"unit_price_cents": 1, "quantity": 0}])),
    ("missing qty", lambda: billing.invoice([{"unit_price_cents": 1}])),
    ("discount 10001", lambda: billing.invoice([], discount_bps=10001)),
    ("discount -1", lambda: billing.invoice([], discount_bps=-1)),
    ("tax 5001", lambda: billing.invoice([], tax_bps=5001)),
    ("tax -1", lambda: billing.invoice([], tax_bps=-1)),
]
bad = []
for name, fn in cases:
    try:
        fn()
    except ValueError:
        pass
    except Exception as exc:  # wrong exception type
        bad.append((name, type(exc).__name__))
    else:
        bad.append((name, "no raise"))

# valid edges
ok = True
assert billing.invoice([]) == {
    "subtotal_cents": 0, "discount_cents": 0, "line_discounts_cents": [],
    "tax_cents": 0, "total_cents": 0}
assert billing.invoice([], discount_bps=10000, tax_bps=5000)["total_cents"] == 0
assert billing.invoice([{"unit_price_cents": 0, "quantity": 3}])["subtotal_cents"] == 0
assert billing.invoice([{"unit_price_cents": 1, "quantity": 1}] * 3, 5000, 0) == {
    "subtotal_cents": 3, "discount_cents": 2, "line_discounts_cents": [1, 1, 0],
    "tax_cents": 0, "total_cents": 1}
# extra kwargs are a call-site bug -> TypeError (not invoice data)
try:
    billing.invoice(bogus=1)
except TypeError:
    pass
else:
    ok = False

print("validation mismatches:", bad or "none")
print("valid edge cases ok:", ok)
