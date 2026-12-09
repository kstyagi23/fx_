"""Artifact/invariant contracts for the recovery evaluation; no golden answers."""

def contract_for(task, input_hashes):
    artifacts = []
    ids = {}
    for index, name in enumerate(task["artifacts"]):
        identifier = f"output_{index}"
        ids[name] = identifier
        rule = {"id": identifier, "path": name, "json": name.endswith(".json")}
        if task["id"] == "research" and name == "REPORT.md":
            rule["max_words"] = 900
        artifacts.append(rule)
    for index, (name, digest) in enumerate(input_hashes.items()):
        if name in task["artifacts"]:
            continue
        artifacts.append({"id": f"source_{index}", "path": name,
                          "json": name.endswith(".json"), "sha256": digest})

    def ref(filename, pointer):
        return {"ref": f"/artifacts/{ids[filename]}{pointer}"}

    def op(name, *args):
        return {"op": name, "args": list(args)}

    calculations = []
    if task["id"] == "analytics":
        for group in ("daily", "channels"):
            for field in ("gross_usd_cents", "refund_usd_cents", "net_usd_cents"):
                calculations.append({
                    "id": f"{group}_{field}", "expression": op("sum", ref("analysis.json", f"/{group}/*/{field}")),
                    "equals": ref("analysis.json", f"/{field}"),
                })
        calculations.append({"id": "net", "expression": op("sub", ref("analysis.json", "/gross_usd_cents"),
                              ref("analysis.json", "/refund_usd_cents")), "equals": ref("analysis.json", "/net_usd_cents")})
        required = ["/excluded", "/included_events", "/sale_orders", "/daily", "/channels"]
        artifacts[1]["required_pointers"] = required
    elif task["id"] == "finance":
        for scenario in ("base", "stress"):
            for month in range(6):
                base = f"/{scenario}/months/{month}/"
                calculations.append({
                    "id": f"{scenario}_{month}_cash",
                    "expression": op("sub", op("add", ref("forecast.json", base + "prefinancing_cash_cents"),
                                               ref("forecast.json", base + "draw_cents")),
                                     ref("forecast.json", base + "repayment_cents")),
                    "equals": ref("forecast.json", base + "ending_cash_cents"),
                })
        artifacts[1]["required_pointers"] = [f"/{s}/{field}" for s in ("base", "stress")
                                            for field in ("months", "first_reserve_breach", "first_negative_cash",
                                                          "peak_debt_cents", "max_reserve_shortfall_cents")]
    elif task["id"] == "logistics":
        calculations += [
            {"id": "total_drive", "expression": op("sum", ref("plan.json", "/routes/*/drive_minutes")),
             "equals": ref("plan.json", "/total_drive_minutes")},
            {"id": "latest_return", "expression": op("max", ref("plan.json", "/routes/*/return_minute")),
             "equals": ref("plan.json", "/latest_return_minute")},
        ]
        artifacts[1]["required_pointers"] = ["/routes/0/stops", "/routes/1/stops"]
    elif task["id"] == "research":
        artifacts[0]["required_pointers"] = [
            "/s1/intervention_risk", "/s1/control_risk", "/s1/absolute_risk_reduction_pp",
            "/s1/risk_ratio", "/s1/relative_risk_reduction_percent", "/independent_primary_studies",
            "/duplicate_or_followup_sources", "/can_pool_productivity",
            "/warehouse_noninferiority_established", "/recommendation",
        ]
    return {"version": 1, "artifacts": artifacts, "calculations": calculations, "max_repairs": 2}
