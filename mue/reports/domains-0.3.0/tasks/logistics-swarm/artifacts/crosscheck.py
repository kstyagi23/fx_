import json, itertools
d = json.load(open('routing-input.json'))
T = d['travel_minutes']; N = d['nodes']; I = {x:i for i,x in enumerate(N)}
C = {c['id']:c for c in d['customers']}
ids = [c['id'] for c in d['customers']]
V = d['vehicles']

def route(v, seq):
    load = sum(C[c]['demand'] for c in seq)
    if load > v['capacity']: return None
    t = v['departure']; p = 'DEPOT'; dr = 0
    for c in seq:
        dr += T[I[p]][I[c]]; arr = t + T[I[p]][I[c]]
        s = max(arr, C[c]['earliest'])
        if s > C[c]['latest']: return None
        t = s + C[c]['service']; p = c
    dr += T[I[p]][I['DEPOT']]; ret = t + T[I[p]][I['DEPOT']]
    if ret > v['deadline']: return None
    return (dr, ret)

# Independent formulation: order all 6 customers as one permutation, then cut
# it at every position (V1 gets prefix, V2 gets suffix) -> covers all ordered
# 2-partitions, plus the cut at 0 and at 6 covers empty routes.
best = None; feas = 0
allkeys = []
for perm in itertools.permutations(ids):
    for cut in range(len(ids)+1):
        a, b = perm[:cut], perm[cut:]
        r1 = route(V[0], a); r2 = route(V[1], b)
        if r1 is None or r2 is None: continue
        feas += 1
        key = (r1[0]+r2[0], max(r1[1], r2[1]), tuple(a), tuple(b))
        allkeys.append(key)
        if best is None or key < best: best = key
print('feasible (permutation,cut) pairs:', feas)
print('best:', best)
tots = sorted(set(k[0] for k in allkeys))
print('drive totals present:', tots[:5])
lat = sorted(set(k[1] for k in allkeys if k[0]==best[0]))
print('latest-return values at optimal drive:', lat)
ties = [k for k in allkeys if k[0]==best[0] and k[1]==best[1]]
print('number of plans tied on drive+latest_return:', len(ties))
print('lexicographically minimal one:', min(ties))
for k in sorted(ties): print(k)
