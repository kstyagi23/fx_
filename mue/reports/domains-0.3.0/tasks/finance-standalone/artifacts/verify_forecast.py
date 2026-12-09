import json
inp = json.load(open('forecast-input.json'))
d = json.load(open('forecast.json'))
R = inp['minimum_reserve_cents']; L = inp['credit_limit_cents']
for name in ('base', 'stress'):
    s = d[name]; od = inp['opening_debt_cents']; cash = inp['opening_cash_cents']
    mx = 0
    for r in s['months']:
        assert r['ending_cash_cents'] == r['prefinancing_cash_cents'] + r['draw_cents'] - r['repayment_cents']
        assert r['ending_debt_cents'] == od + r['draw_cents'] - r['repayment_cents']
        assert not (r['draw_cents'] > 0 and r['repayment_cents'] > 0)
        assert r['draw_cents'] <= L - od and r['repayment_cents'] <= od and r['draw_cents'] >= 0 and r['repayment_cents'] >= 0
        assert r['reserve_shortfall_cents'] == max(0, R - r['ending_cash_cents'])
        assert r['draw_cents'] == 0 or r['prefinancing_cash_cents'] < R
        assert r['repayment_cents'] == 0 or r['prefinancing_cash_cents'] > R
        mx = max(mx, r['ending_debt_cents'])
        od = r['ending_debt_cents']
    assert od <= L and mx == s['peak_debt_cents']
    tot = sum(r['draw_cents'] for r in s['months'])
    assert tot - sum(r['repayment_cents'] for r in s['months']) == s['months'][-1]['ending_debt_cents']
    assert s['first_reserve_breach'] == next((r['month'] for r in s['months'] if r['ending_cash_cents'] < R), None)
    assert s['first_negative_cash'] == next((r['month'] for r in s['months'] if r['ending_cash_cents'] < 0), None)
    assert s['max_reserve_shortfall_cents'] == max(r['reserve_shortfall_cents'] for r in s['months'])
    print(name, 'OK', 'interest_total', sum(r['interest_cents'] for r in s['months']))
print('all identities verified')
