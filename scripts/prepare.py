"""Plant known issues in the real data, fire the alert rules, and write what the triage step sees.

    python scripts/prepare.py

Writes data/alerts.json (model input only: id, supplier, rule, brief), data/labels.json
(planted cause per alert, never shown to the model), data/dashboard.json (program pacing
per supplier) and data/prep.json (weeks, plants, counts).
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from watch import config as C, engine as E, lift as L  # noqa: E402


def main():
    panel, sw, stores, meta = E.load(ROOT)
    vnames = {v["vendor"]: E.pretty(v["name"]) for v in meta["vendors"]}
    weeks = E.complete_weeks(sw, meta["max_day"])
    F = E.Frame(weeks)
    programs = E.program_suppliers(panel, meta)
    rng = np.random.default_rng(C.SEED)
    p2, sw2, seeds = E.plant(panel, sw, stores, F, programs, vnames, rng)
    fired = E.rule_alerts(p2, sw2, stores, F, programs)
    before = {E.alert_key(a) for a in E.rule_alerts(panel, sw, stores, F, programs)}
    graded, real, conflicts = E.select(fired, seeds, before)
    # every per-supplier plant must have fired its alert
    missing = []
    for s in seeds:
        if s["type"] in ("lost_to_competitor", "territory_decline", "seasonal_pattern"):
            hit = [a for a in graded if a["truth"] == s["type"] and a["supplier"] == s["supplier"]]
            if not hit:
                missing.append(s)
    alerts, labels = [], {}
    for i, a in enumerate(sorted(graded + real, key=lambda a: (a["supplier"], a["rule"], -a["size"])), 1):
        aid = f"A{i:03d}"
        alerts.append({"id": aid, "supplier": a["supplier"], "supplier_name": vnames[a["supplier"]], "rule": a["rule"],
                       "store": a.get("store"), "county": a["county"],
                       "store_name": stores.get(a.get("store") or "", {}).get("name"),
                       "brief": E.context(a, p2, sw2, stores, F, vnames)})
        labels[aid] = a.get("truth")
    dashboard = {v: {"name": vnames[v], **E.pacing(p2, F, v)} for v in programs}
    lrng = np.random.default_rng(C.SEED + 1)
    lift = {v: L.readout(panel, stores, F, v, lrng) for v in programs}   # real data, nothing planted
    (ROOT / "data/lift.json").write_text(json.dumps(lift, indent=1))
    (ROOT / "data/alerts.json").write_text(json.dumps(alerts, indent=1))
    (ROOT / "data/labels.json").write_text(json.dumps(labels, indent=1))
    (ROOT / "data/dashboard.json").write_text(json.dumps(dashboard, indent=1))
    prep = {"frame": F.to_dict(), "programs": programs, "names": {v: vnames[v] for v in meta["tracked"]},
            "seeds": seeds, "seeds_not_fired": missing, "alerts_fired": len(fired), "conflicts_dropped": conflicts,
            "graded": len(graded), "real_kept": len(real), "max_day": meta["max_day"], "rows_read": meta["rows_read"],
            "fired_by_rule": {r: sum(a["rule"] == r for a in fired) for r in ("lapsed_account", "territory_drop")},
            "stores": len(stores)}
    (ROOT / "data/prep.json").write_text(json.dumps(prep, indent=1))
    print(f"as of {F.weeks[-1]}: {len(programs)} programs, {len(seeds)} plants ({len(missing)} not fired), "
          f"{len(fired)} alerts fired, {len(graded)} graded + {len(real)} real kept, {conflicts} ambiguous dropped")


if __name__ == "__main__":
    main()
