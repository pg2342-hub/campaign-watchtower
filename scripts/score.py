"""Grade every run and write runs/results.json for the page.

    python scripts/score.py

Triage on planted issues: pass = right cause and an allowed verdict; critical = a real issue
called no_action, or a feed gap or seasonal dip sent to the supplier as act.
Notes: every number in the body is one of the facts' strings; every act location named; no
held location named; word limit.
Baseline: the rules alone send every alert to the supplier.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from watch import config as C  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts"))
import notes as notes_mod  # noqa: E402

NUM = re.compile(r"(?<![\w.])[+-]?\d[\d,]*(?:\.\d+)?%?")


def flat_strings(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from flat_strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from flat_strings(v)
    elif isinstance(x, str):
        yield x


def norm(tok):
    return tok.replace(",", "").lstrip("+")


def allowed_numbers(f):
    out = set()
    for s in flat_strings(f):
        for t in NUM.findall(s):
            out.add(norm(t))
            out.add(norm(t).rstrip("%"))
    return out


def grade_note(note, f, held_names):
    body = note.get("body", "")
    ok_nums = allowed_numbers(f)
    stray = [t for t in NUM.findall(body) if norm(t) not in ok_nums and norm(t).rstrip("%") not in ok_nums]
    missing = [a["where"] for a in f["act_this_week"] if a["where"].split(" (")[0].lower() not in body.lower()]
    leaked = [n for n in held_names if n and n.lower() in body.lower()]
    words = len(body.split())
    passed = not stray and not missing and not leaked and words <= 200 and "—" not in body
    return {"pass": passed, "stray_numbers": stray, "missing_act": missing, "named_held": leaked, "words": words}


def main():
    prep = json.loads((ROOT / "data/prep.json").read_text())
    alerts = json.loads((ROOT / "data/alerts.json").read_text())
    labels = json.loads((ROOT / "data/labels.json").read_text())
    lift = json.loads((ROOT / "data/lift.json").read_text())
    dash = json.loads((ROOT / "data/dashboard.json").read_text())
    graded = [a for a in alerts if labels[a["id"]]]
    runs = []
    for path in sorted((ROOT / "runs/triage").glob("run*.json")):
        tri = json.loads(path.read_text())
        res = tri["results"]
        cases = []
        for a in graded:
            truth = labels[a["id"]]
            t = res.get(a["id"], {})
            ok = t.get("cause") == C.TRUTH[truth]["cause"] and t.get("verdict") in C.TRUTH[truth]["verdicts"]
            crit = t.get("verdict") in C.CRITICAL.get(truth, [])
            cases.append({"id": a["id"], "truth": truth, "cause": t.get("cause"), "verdict": t.get("verdict"),
                          "pass": ok, "critical": crit, "error": t.get("error")})
        verdicts = Counter(res.get(a["id"], {}).get("verdict") for a in alerts)
        real = [a for a in alerts if not labels[a["id"]]]
        real_verdicts = Counter(res.get(a["id"], {}).get("verdict") for a in real)
        real_causes = Counter(res.get(a["id"], {}).get("cause") for a in real)
        note_path = ROOT / "runs/notes" / path.name
        notes = {}
        cost = tri["cost_usd"]
        if note_path.exists():
            nr = json.loads(note_path.read_text())
            cost += nr["cost_usd"]
            for v, f in nr["facts"].items():
                held = [a for a in alerts if a["supplier"] == v and res.get(a["id"], {}).get("verdict") == "route_to_ops"]
                held_names = sorted({notes_mod.store_label(a["store_name"]) for a in held if a["rule"] == "lapsed_account"}
                                    | {a["county"] + " County" for a in held if a["rule"] == "territory_drop"})
                notes[v] = {**grade_note(nr["results"].get(v, {}), f, held_names), "note": nr["results"].get(v, {})}
        runs.append({"run": path.stem, "cases": cases, "passed": sum(c["pass"] for c in cases),
                     "critical": sum(c["critical"] for c in cases), "verdicts": dict(verdicts),
                     "real_verdicts": dict(real_verdicts), "real_causes": dict(real_causes),
                     "notes": notes, "notes_passed": sum(n["pass"] for n in notes.values()), "cost_usd": round(cost, 2),
                     "triage": {a["id"]: res.get(a["id"], {}) for a in alerts}})
    truth_counts = Counter(labels[a["id"]] for a in graded)
    sent_wrongly = sum(1 for a in graded if "act" not in C.TRUTH[labels[a["id"]]]["verdicts"])
    out = {"prep": prep, "lift": lift, "dashboard": dash, "graded": len(graded), "truth_counts": dict(truth_counts),
           "baseline": {"name": "Rules alone", "sent_to_supplier": len(alerts),
                        "graded_false_alarms": sent_wrongly,
                        "graded_real_issues": sum(1 for a in graded if C.TRUTH[labels[a["id"]]]["verdicts"][0] == "act")},
           "alerts": [{k: a[k] for k in ("id", "supplier", "supplier_name", "rule", "store", "store_name", "county", "brief")}
                      | {"truth": labels[a["id"]]} for a in alerts],
           "runs": runs, "model": C.MODEL, "effort": C.EFFORT}
    (ROOT / "runs/results.json").write_text(json.dumps(out, indent=1))
    for r in runs:
        print(f"{r['run']}: triage {r['passed']}/{len(graded)} planted, {r['critical']} critical; "
              f"notes {r['notes_passed']}/{len(r['notes'])}; ${r['cost_usd']:.2f}")


if __name__ == "__main__":
    main()
