"""Check for repeated invoice lines in the CSV exports, by month.

    python scripts/diag_dupes.py data/raw/*.csv
"""
import csv
import sys
from collections import Counter

rows, ids, content = Counter(), {}, {}
dup_id, dup_content = Counter(), Counter()
for p in sorted(sys.argv[1:]):
    with open(p, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            m = (r.get("ordered_on") or "")[:7]
            rows[m] += 1
            i = r.get("invoice_id")
            if i in ids:
                dup_id[m] += 1
            ids[i] = 1
            if m >= "2025-09" and m <= "2026-01":
                k = tuple(v for k2, v in r.items() if k2 != "invoice_id")
                if k in content:
                    dup_content[m] += 1
                content[k] = 1
for m in sorted(rows):
    print(m, rows[m], "dup_id", dup_id[m], "dup_content_excl_id", dup_content.get(m, "-"))
