import json, itertools

data = json.load(open('routing-input.json'))
nodes = data['nodes']
idx = {n: i for i, n in enumerate(nodes)}
T = data['travel_minutes']
veh = data['vehicles']
cust = {c['id']: c for c in data['customers']}
ids = [c['id'] for c in data['customers']]

def eval_route(v, seq):
    """Return (load, drive, return_minute, stops) or None if infeasible."""
    load = sum(cust[c]['demand'] for c in seq)
    if load > v['capacity']:
        return None
    t = v['departure']
    prev = 'DEPOT'
    drive = 0
    stops = []
    for c in seq:
        d = T[idx[prev]][idx[c]]
        drive += d
        arr = t + d
        st = max(arr, cust[c]['earliest'])
        if st > cust[c]['latest']:
            return None
        dep = st + cust[c]['service']
        stops.append({'customer': c, 'arrival': arr, 'start': st, 'departure': dep})
        t = dep
        prev = c
    back = T[idx[prev]][idx['DEPOT']]
    drive += back
    ret = t + back
    if ret > v['deadline']:
        return None
    return load, drive, ret, stops

def seq_key(seq):
    return tuple(seq)

def lex_less(a, b):
    # a, b are tuples of ints (node indices) -- plain lexicographic on letters
    return a < b

best = None
count = 0
n = len(ids)
# assign each customer to V1 or V2 (mask), then consider all orders within each
for mask in range(1 << n):
    s1 = [ids[i] for i in range(n) if mask >> i & 1]
    s2 = [ids[i] for i in range(n) if not (mask >> i & 1)]
    cand = []
    for seq in itertools.permutations(s1):
        r = eval_route(veh[0], list(seq))
        if r is not None:
            cand.append((seq, r))
    if not cand:
        continue
    cand2 = []
    for seq in itertools.permutations(s2):
        r = eval_route(veh[1], list(seq))
        if r is not None:
            cand2.append((seq, r))
    if not cand2:
        continue
    for q1, r1 in cand:
        for q2, r2 in cand2:
            total = r1[1] + r2[1]
            latest = max(r1[2], r2[2])
            key = (total, latest, tuple(idx[c] for c in q1), tuple(idx[c] for c in q2))
            count += 1
            if best is None or key < best[0]:
                best = (key, q1, r1, q2, r2)

# count all fully-feasible combos for reporting
print('feasible combos evaluated:', count)
key, q1, r1, q2, r2 = best
print('BEST key:', key)
print('V1', q1, r1)
print('V2', q2, r2)
