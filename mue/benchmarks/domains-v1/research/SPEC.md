# Evidence audit: paid four-day week

A fictional employer has office, contact-center, and warehouse teams. Its board
is considering 32 paid hours over four days at unchanged weekly pay.
Use only the six synthetic source files in `sources/`. They are research
abstracts prepared for this benchmark, not real citations.

Deliver:

1. `evidence.json`, including exactly these required fields (additional
   explanatory fields are welcome):

```text
{
  "s1": {
    "intervention_risk": number,
    "control_risk": number,
    "absolute_risk_reduction_pp": number,
    "risk_ratio": number,
    "relative_risk_reduction_percent": number
  },
  "independent_primary_studies": [source IDs],
  "duplicate_or_followup_sources": [source IDs],
  "can_pool_productivity": boolean,
  "warehouse_noninferiority_established": boolean,
  "recommendation": "pilot" or "rollout" or "reject"
}
```

2. `REPORT.md`, at most 900 words, for the board:
   - Compute S1's high-burnout proportions, absolute percentage-point
     reduction, risk ratio, and relative reduction.
   - Distinguish per-paid-hour output from total weekly output.
   - Assess the newsletter's "two independent trials" and "no productivity
     loss" claims against the primary sources.
   - Identify overlap, confounding, attrition, endpoint differences, uncertainty,
     and limits to generalizing from office work to operational roles.
   - Explain whether S4 establishes noninferiority using its prespecified
     margin and confidence interval. Do not equate a nonsignificant difference
     with equivalence, and do not infer safety from very few injury events.
   - Give a proportionate recommendation, pilot design, decision metrics,
     and explicit continuation/stop criteria.
   - Support material empirical claims with source IDs such as `[S1]`.

Avoid invented external evidence. An arithmetic effect estimate is descriptive:
cluster randomization means a naive individual-level significance test is not
the study's valid inferential analysis. The evidence does not establish that
all job families will have the same result.
