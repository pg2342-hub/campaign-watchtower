"""Claude writes each supplier's weekly note from that run's dashboard and triaged alerts.

    python scripts/notes.py --runs 3           # runs/notes/run1.json .. (needs runs/triage/runK.json)

Every number the note may use is handed over as a ready-made string; score.py checks
that every number in the note is one of them.
"""
import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from watch import config as C, llm  # noqa: E402

OUT = ROOT / "runs/notes"
MAX_WORDS = 160

SYSTEM = f"""You write the weekly program note that a growth platform sends to a food and beverage supplier's VP of Sales. The supplier pays for a growth program run through its distributor and reads this note on Monday morning.

Write it from the facts you are given, in plain sentences:
1. Where the program stands against its case goal and what that projects to.
2. Each account or territory to act on this week, with the next step in one short clause. Name each one exactly as written in its "where" field (you may drop the part in parentheses). Name every one you are given and no others. If more_places_on_dashboard is not "0", say that many more are on the dashboard.
3. One or two sentences on how the program will prove what it added, using the test-and-learn facts.

Rules:
- Use only numbers that appear in the facts, written exactly as given. No other numbers, no arithmetic of your own, no dates other than the ones given.
- Never name an account or county that is held for an internal data check, and do not describe those as the supplier's problem. You may say how many alerts are held back while the data is checked.
- At most {MAX_WORDS} words in the body. No bullet points, no headings, no sign-off name. No dashes between clauses.
- Calm and specific. Say what is happening and what happens next; do not sell."""


def schema():
    return {"type": "object", "additionalProperties": False, "required": ["subject", "body"],
            "properties": {"subject": {"type": "string"}, "body": {"type": "string"}}}


def store_label(name):
    """State store names are upper case with a '/ CITY' suffix; write them the way a person would."""
    from watch.engine import pretty
    base = (name or "").split("/")[0].strip()
    return pretty(base) if base else (name or "")


def pct(x):
    return f"{x * 100:.0f}%"


def day(w):
    d = date.fromisoformat(w)
    return f"{d:%B} {d.day}"


def facts(v, dash, lift, alerts, triage, prep):
    d, L = dash[v], lift[v]
    mine = [a for a in alerts if a["supplier"] == v]
    act, held, quiet = [], 0, 0
    sizes = {a["id"]: i for i, a in enumerate(mine)}
    for a in mine:
        t = triage.get(a["id"], {})
        if t.get("verdict") == "act":
            where = (f"{store_label(a['store_name'])} ({a['county']} County)" if a["rule"] == "lapsed_account"
                     else f"{a['county']} County")
            act.append({"where": where, "cause": t.get("cause"), "next_step": t.get("next_step"), "_rank": sizes[a["id"]]})
        elif t.get("verdict") == "route_to_ops":
            held += 1
        else:
            quiet += 1
    act.sort(key=lambda x: x.pop("_rank"))
    more = max(0, len(act) - C.NOTE_ACT_MAX)
    act = act[:C.NOTE_ACT_MAX]
    F = prep["frame"]
    return {
        "supplier": d["name"],
        "week_of": day(F["as_of"]),
        "program": {"length_weeks": str(C.PROGRAM_WEEKS), "weeks_done": str(len(F["elapsed"])),
                    "growth_goal": pct(C.GROWTH_GOAL), "program_goal_cases": f"{d['program_goal']:,}",
                    "cases_to_date": f"{d['cases_to_date']:,}", "goal_to_date_cases": f"{d['goal_to_date']:,}",
                    "pace_vs_goal": pct(d["pace"]), "vs_last_year_to_date": f"{d['yoy_to_date'] * 100:+.0f}%",
                    "projected_cases_at_current_trend": f"{d['projected']:,}"},
        "act_this_week": act,
        "more_places_on_dashboard": str(more),
        "alerts_held_for_data_check": str(held),
        "alerts_needing_no_action": str(quiet),
        "test_and_learn": {"test_counties": str(L["test_counties"]),
                           "before_after_false_lift_rate": pct(L["naive_false_claims"]),
                           "vs_control_false_lift_rate": pct(L["did_false_claims"]),
                           "true_lift_tested": pct(C.LIFT_TRUE), "vs_control_catch_rate": pct(L["did_caught"]),
                           "lift_threshold": pct(C.LIFT_CALL)},
    }


def prompt_hash(payloads):
    return hashlib.sha256((SYSTEM + json.dumps(schema()) + C.MODEL + C.EFFORT
                           + json.dumps(payloads, sort_keys=True)).encode()).hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    args = ap.parse_args()
    prep = json.loads((ROOT / "data/prep.json").read_text())
    dash = json.loads((ROOT / "data/dashboard.json").read_text())
    lift = json.loads((ROOT / "data/lift.json").read_text())
    alerts = json.loads((ROOT / "data/alerts.json").read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    import anthropic
    client = anthropic.Anthropic()
    for k in range(1, args.runs + 1):
        tri = json.loads((ROOT / f"runs/triage/run{k}.json").read_text())["results"]
        payloads = {v: facts(v, dash, lift, alerts, tri, prep) for v in prep["programs"]}
        h = prompt_hash(payloads)
        path = OUT / f"run{k}.json"
        if path.exists() and json.loads(path.read_text()).get("prompt") == h:
            print(f"notes run{k}: reusing (prompt {h})")
            continue
        items = [(f"N{v}", llm.params(C.MODEL, C.EFFORT, SYSTEM, schema(),
                                     "Facts for this week's note:\n" + json.dumps(f, indent=1), max_tokens=3000))
                 for v, f in payloads.items()]
        out, usage, cost = llm.run_batch(client, items)
        path.write_text(json.dumps({"prompt": h, "model": C.MODEL, "effort": C.EFFORT, "usage": usage, "cost_usd": cost,
                                    "facts": payloads, "results": {k2[1:]: r for k2, r in out.items()}}, indent=1))
        print(f"notes run{k}: {len(out)} notes, ${cost:.2f}")


if __name__ == "__main__":
    main()
