import json, re

d = json.load(open('evidence.json', encoding='utf-8'))
print("json parses OK")
s1 = d['s1']
for k in ['intervention_risk', 'control_risk', 'absolute_risk_reduction_pp', 'risk_ratio', 'relative_risk_reduction_percent']:
    print(' s1.' + k, '=', s1.get(k))
print('indep', d['independent_primary_studies'])
print('dup', d['duplicate_or_followup_sources'])
print('pool', d['can_pool_productivity'], 'NI', d['warehouse_noninferiority_established'], 'rec', d['recommendation'])

t = open('REPORT.md', encoding='utf-8').read()
words = len(t.split())
print('REPORT words:', words, '<=900:', words <= 900)
print('missing source ids:', [s for s in ['S1', 'S2', 'S3', 'S4', 'S5', 'S6'] if '[' + s + ']' not in t])
print('has sections:', [x for x in ['ARR', 'risk ratio', 'per paid', 'noninferiority', 'pilot'] if x.lower() in t.lower()])
