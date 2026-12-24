import json, subprocess, sys, os, tempfile
os.chdir(os.path.dirname(os.path.abspath(__file__)))
lines = open('events.csv').read().splitlines()
fx = open('fx.csv').read()
d = tempfile.mkdtemp()
p = os.path.join(d, 'e.csv')
open(p, 'w', newline='').write('\n'.join(lines[:1] + [l for l in lines[1:] if not l.startswith('e01') and not l.startswith('e27')]) + '\n')
out = os.path.join(d, 'a.json')
r = subprocess.run([sys.executable, 'analyze.py', p, 'fx.csv', out], capture_output=True, text=True)
print('rc', r.returncode, r.stderr[:200])
j = json.load(open(out))
print('rows', j['rows_read'], 'dups', j['duplicates_removed'], 'excl', j['excluded'], 'inc', j['included_events'], 'orders', j['sale_orders'])
print('gross', j['gross_usd_cents'], 'refund', j['refund_usd_cents'], 'net', j['net_usd_cents'])
print('daily dates', [x['date'] for x in j['daily']])
print('channels', [x['channel'] for x in j['channels']])
assert j['gross_usd_cents'] - j['refund_usd_cents'] == j['net_usd_cents']
assert sum(x['gross_usd_cents'] for x in j['daily']) == j['gross_usd_cents']
assert sum(x['refund_usd_cents'] for x in j['channels']) == j['refund_usd_cents']
# empty-window robustness: only 11-01 events
open(p, 'w', newline='').write('\n'.join(lines[:1] + [l for l in lines[1:] if '2026-11-01T09' in l]) + '\n')
r = subprocess.run([sys.executable, 'analyze.py', p, 'fx.csv', out], capture_output=True, text=True)
j = json.load(open(out))
print('subset daily', [(x['date'], x['gross_usd_cents'], x['sale_orders']) for x in j['daily']])
# empty file
open(p, 'w', newline='').write(lines[0] + '\n')
r = subprocess.run([sys.executable, 'analyze.py', p, 'fx.csv', out], capture_output=True, text=True)
print('empty rc', r.returncode)
j = json.load(open(out)); print('empty', j['rows_read'], j['included_events'], j['net_usd_cents'], len(j['daily']), j['channels'])
