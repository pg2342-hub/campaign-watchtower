"""Claude triages every alert: what caused it, who should act, and the next step.

    python scripts/triage.py --runs 3          # runs/triage/run1.json .. run3.json

One request per alert through the Message Batches API; the playbook is a cached system
prompt. A run whose prompt and inputs match what is on disk is reused, never paid twice.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from watch import config as C, llm  # noqa: E402

OUT = ROOT / "runs/triage"

SYSTEM = """You work on the growth team of a platform that runs sales programs for food and beverage suppliers through a distributor. Each supplier has a growth goal in cases, and the platform watches every account (a store or restaurant that orders through the distributor) and every territory (a county).

Simple rules fire alerts: an account that used to order a supplier regularly and has stopped, or a county where a supplier's weekly cases fell well under the weeks before. Rules fire on noise as well as real problems. Your job is to triage each alert before anyone tells the supplier, using the numbers in the brief.

Pick the cause:
- lost_to_competitor: this supplier stopped or fell at the account or in the territory while the same place kept buying the same category from another supplier, usually one that rose as this one fell. A sales problem.
- account_stopped_everything: the account stopped ordering from every supplier at the same time (it closed, lost its license, changed how it buys, or its orders stopped reaching the data). Not a problem with this supplier's brand.
- territory_decline: this supplier fell in the territory while all suppliers there held steady, last year did not dip in the same weeks, and no single rival clearly took the volume. A sales problem.
- data_feed_gap: orders from all suppliers fell sharply at the same time across the territory, usually in the latest week or two. The data is incomplete; demand did not move.
- seasonal_pattern: last year dipped the same way in the same weeks and this supplier is in line with last year. Expected.
- other: none of these fits.

Then the verdict:
- act: a supplier or distributor sales rep should do something this week.
- route_to_ops: the platform's operations team checks the data or the account's status before anyone tells the supplier.
- no_action: expected, nobody needs to do anything.

Owner: supplier_rep (the brand's own field rep), distributor_rep (the distributor's sales rep who calls on the account), platform_ops (the platform's operations team), or none.

Look at every column before you decide: this supplier, the same weeks last year, all suppliers at that place, and the other suppliers in the same categories. Weeks with a holiday are lumpy. Confidence is your probability, from 0 to 100, that the cause is right. Give the next step as one concrete sentence a rep or analyst could do today, and the reason as one sentence that cites the numbers that decided it."""


def schema():
    return {"type": "object", "additionalProperties": False,
            "required": ["cause", "verdict", "owner", "confidence", "next_step", "reason"],
            "properties": {"cause": {"type": "string", "enum": C.CAUSES},
                           "verdict": {"type": "string", "enum": C.VERDICTS},
                           "owner": {"type": "string", "enum": C.OWNERS},
                           "confidence": {"type": "integer"},
                           "next_step": {"type": "string"}, "reason": {"type": "string"}}}


def prompt_hash(alerts):
    blob = SYSTEM + json.dumps(schema()) + C.MODEL + C.EFFORT + json.dumps([a["brief"] for a in alerts])
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    args = ap.parse_args()
    alerts = json.loads((ROOT / "data/alerts.json").read_text())
    h = prompt_hash(alerts)
    OUT.mkdir(parents=True, exist_ok=True)
    import anthropic
    client = anthropic.Anthropic()
    for k in range(1, args.runs + 1):
        path = OUT / f"run{k}.json"
        if path.exists() and json.loads(path.read_text()).get("prompt") == h:
            print(f"triage run{k}: reusing (prompt {h})")
            continue
        items = [(a["id"], llm.params(C.MODEL, C.EFFORT, SYSTEM, schema(), a["brief"])) for a in alerts]
        out, usage, cost = llm.run_batch(client, items)
        path.write_text(json.dumps({"prompt": h, "model": C.MODEL, "effort": C.EFFORT, "usage": usage,
                                    "cost_usd": cost, "results": out}, indent=1))
        print(f"triage run{k}: {len(out)} alerts, ${cost:.2f}")


if __name__ == "__main__":
    main()
