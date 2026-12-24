from decimal import Decimal as D, ROUND_HALF_UP

ev = [
    ('e01', 'sale', 'web', 'o01', 10000, 10000), ('e02', 'sale', 'store', 'o02', 8000, 11000),
    ('e03', 'sale', 'partner', 'o03', 6000, 12500), ('e06', 'sale', 'web', 'o05', 3333, 11000),
    ('e07', 'sale', 'store', 'o06', 4101, 12400), ('e08', 'sale', 'web', 'o07', 12000, 10000),
    ('e09', 'sale', 'partner', 'o08', 9001, 10900), ('e10', 'sale', 'store', 'o09', 7000, 12400),
    ('e14', 'sale', 'web', 'o12', 13500, 10000), ('e15', 'sale', 'store', 'o13', 10000, 10800),
    ('e16', 'sale', 'partner', 'o14', 5000, 12600), ('e19', 'sale', 'web', 'o15', 1, 10800),
    ('e23', 'sale', 'web', 'o07', 2500, 10000), ('e24', 'sale', 'store', 'o19', 125, 12600),
    ('e25', 'sale', 'partner', 'o20', 0, 10000), ('e05', 'refund', 'web', 'o01', 1500, 10000),
    ('e11', 'refund', 'store', 'o02', 2000, 10900), ('e17', 'refund', 'partner', 'o03', 1500, 12600),
    ('e18', 'refund', 'web', 'o07', 12000, 10000), ('e26', 'refund', 'partner', 'o21', 99, 10900),
]
g = r = D(0); gr = rr = 0
for e, k, c, o, a, m in ev:
    ex = D(a) * D(m) / D(10000)
    rd = int(ex.quantize(D('1'), rounding=ROUND_HALF_UP))
    if k == 'sale': g += ex; gr += rd
    else: r += ex; rr += rd
    if ex != rd: print('round', e, k, str(ex), '->', rd)
print('exact_gross', g, 'rounded', gr, 'drift', D(gr) - g)
print('exact_ref', r, 'rounded', rr, 'drift', D(rr) - r)
print('exact_net', g - r, 'rounded_net', gr - rr)
print('web_gross_share_pct', round(D(41667) / D(98801) * 100, 2))
print('refund_rate_pct', round(D(17678) / D(98801) * 100, 2))
print('web_net_minus_store_net', 28167 - 31343, 'store_net_minus_web', 31343 - 28167)
print('d3_e18_share_of_refunds_pct', round(D(12000) / D(13890) * 100, 2))
print('d3_net_vs_d2_net_delta', 16869 - 35788)
print('o07_net', 12000 + 2500 - 12000)
print('usd_gross', 10000 + 12000 + 13500 + 2500 + 0, 'fx_gross', 8800 + 7500 + 3666 + 5085 + 9811 + 8680 + 10800 + 6300 + 1 + 158)
