"""Build docs/index.html from runs/results.json (the page is rendered in the browser from embedded data).

    python scripts/build_demo.py
"""
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "campaign-watchtower"
RULE_NAMES = {"lapsed_account": "Account went quiet", "territory_drop": "Territory drop"}
CAUSE_NAMES = {"lost_to_competitor": "Lost to a competitor", "account_stopped_everything": "Account stopped everything",
               "territory_decline": "Territory decline", "data_feed_gap": "Data feed gap",
               "seasonal_pattern": "Seasonal pattern", "other": "Other"}
VERDICT_NAMES = {"act": "Act", "route_to_ops": "Check data first", "no_action": "No action"}


def day(w):
    d = date.fromisoformat(w)
    return f"{d:%b} {d.day}, {d.year}"


def clean(s):
    s = re.sub(r"(\d)\s*[–—]\s*(\d)", r"\1 to \2", s or "")
    return re.sub(r"\s*[–—]\s*", ", ", s)


def main():
    R = json.loads((ROOT / "runs/results.json").read_text())
    prep, runs = R["prep"], R["runs"]
    if not runs:
        sys.exit("no runs scored yet")
    G = R["graded"]
    # headline run: the weakest (fewest passed, then most critical)
    hr = min(range(len(runs)), key=lambda i: (runs[i]["passed"], -runs[i]["critical"]))
    run = runs[hr]
    alerts = R["alerts"]
    sup = []
    for v in prep["programs"]:
        d = R["dashboard"][v]
        mine = [a for a in alerts if a["supplier"] == v]
        counts = {k: sum(1 for a in mine if run["triage"].get(a["id"], {}).get("verdict") == k) for k in VERDICT_NAMES}
        note = run["notes"].get(v, {})
        sup.append({"v": v, "name": d["name"], "pace": d["pace"], "to_date": d["cases_to_date"], "goal_to_date": d["goal_to_date"],
                    "goal": d["program_goal"], "projected": d["projected"], "yoy": d["yoy_to_date"], "actual": d["actual"],
                    "goal_w": d["goal"], "ly_w": d["last_year"], "weeks": d["weeks"], "behind": d["behind"], "counts": counts,
                    "alerts": len(mine), "note": {k: clean(x) for k, x in note.get("note", {}).items()},
                    "note_pass": note.get("pass"), "note_check": {k: note.get(k) for k in ("stray_numbers", "missing_act", "named_held", "words")},
                    "lift": R["lift"][v]})
    rows = []
    for a in alerts:
        t = run["triage"].get(a["id"], {})
        where = (f"{a['store_name']}, {a['county']} County" if a["rule"] == "lapsed_account" else f"{a['county']} County")
        cases = [c for c in run["cases"] if c["id"] == a["id"]]
        across = [next((c for c in r["cases"] if c["id"] == a["id"]), None) for r in runs]
        rows.append({"id": a["id"], "v": a["supplier"], "supplier": a["supplier_name"], "rule": RULE_NAMES[a["rule"]], "where": where,
                     "truth": a["truth"], "truth_name": CAUSE_NAMES.get(a["truth"], "") if a["truth"] else "",
                     "cause": CAUSE_NAMES.get(t.get("cause"), t.get("error", "")), "verdict": VERDICT_NAMES.get(t.get("verdict"), ""),
                     "vkey": t.get("verdict"), "owner": t.get("owner"), "next": clean(t.get("next_step", "")),
                     "reason": clean(t.get("reason", "")), "conf": t.get("confidence"), "brief": a["brief"],
                     "pass": cases[0]["pass"] if cases else None, "crit": cases[0]["critical"] if cases else None,
                     "runs_pass": [c["pass"] if c else None for c in across]})
    total = {k: sum(s["counts"][k] for s in sup) for k in VERDICT_NAMES}
    min_pass = min(r["passed"] for r in runs)
    max_crit = max(r["critical"] for r in runs)
    notes_min = min(r["notes_passed"] for r in runs)
    cost = sum(r["cost_usd"] for r in runs)
    F = prep["frame"]
    data = {"sup": sup, "rows": rows, "graded": G, "runs": [{"passed": r["passed"], "critical": r["critical"],
                                                              "notes": r["notes_passed"]} for r in runs],
            "total": total, "n_alerts": len(alerts), "baseline": R["baseline"], "truth_counts": R["truth_counts"],
            "as_of": day(F["as_of"]), "cause_names": CAUSE_NAMES, "nsup": len(sup)}
    n_runs = len(runs)
    noise_planted = R["baseline"]["graded_false_alarms"]
    held = total["route_to_ops"] + total["no_action"]
    lead = ("Simple rules watch a supplier's growth program account by account and county by county, and they fire on noise as "
            "often as on real problems. Claude triages each alert before it reaches the supplier: what caused it, who should act, "
            "and the next step. Then it writes the supplier's weekly note from what is left.")
    desc = (f"Alert triage for supplier growth programs on real Iowa liquor sales data: {min_pass} of {G} planted issues "
            f"triaged right in the weakest of {n_runs} runs, {max_crit} critical misses.")
    html = TEMPLATE
    for k, val in {"__DESC__": desc, "__LEAD__": lead, "__DATA__": json.dumps(data).replace("</", "<\\/"),
                   "__ASOF__": day(F["as_of"]), "__NALERTS__": str(len(alerts)), "__HELD__": str(held),
                   "__NOISE__": str(noise_planted), "__G__": str(G), "__MINPASS__": str(min_pass), "__MAXCRIT__": str(max_crit),
                   "__NRUNS__": str(n_runs), "__NOTESMIN__": str(notes_min), "__NSUP__": str(len(sup)),
                   "__COST__": f"${cost:.2f}", "__FIRED__": f"{prep['alerts_fired']:,}", "__ROWS__": f"{prep['rows_read']:,}",
                   "__MAXDAY__": day(prep["max_day"]), "__STORES__": f"{prep['stores']:,}",
                   "__PROGWEEKS__": str(len(F["program"])), "__DONEWEEKS__": str(len(F["elapsed"])),
                   "__REPO__": REPO, "__MODEL__": R["model"]}.items():
        html = html.replace(k, val)
    assert not re.search("[–—]", re.sub(r"<script.*?</script>", "", html, flags=re.S)), "dash in visible text"
    (ROOT / "docs").mkdir(exist_ok=True)
    out = ROOT / "docs/index.html"
    out.write_text(html)
    subprocess.run([sys.executable, str(ROOT / "scripts/demo_chrome.py"), str(out), "--repo", REPO], check=True)
    print(f"wrote {out} (headline run {hr + 1}: {run['passed']}/{G})")


TEMPLATE = (ROOT / "docs/template.html").read_text() if (ROOT / "docs/template.html").exists() else ""

if __name__ == "__main__":
    main()
