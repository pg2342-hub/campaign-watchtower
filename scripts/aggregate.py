"""Roll the Iowa Liquor Sales CSV exports up to weekly cases by supplier, store and category.

    python scripts/aggregate.py data/raw/*.csv

Source: the Iowa Data Hub (data.iowa.gov) tables "Iowa Liquor Sales, 2025" and
"Iowa Liquor Sales, 2026", exported with the hub's "Download as CSV" button (the old
Socrata API for dataset m3tr-qhgy was retired in 2026). Standard library only, streamed,
so it runs on a laptop on two years of invoice lines.

Writes:
  data/vendors.json         every supplier with 2025 sales, stores reached and categories
  data/panel.csv.gz         week, vendor, store, category, cases, dollars (tracked suppliers only)
  data/store_week.csv.gz    week, store, cases from ALL suppliers (to tell a quiet account from a quiet feed)
  data/stores.json          store number -> name, city, county
"""
import csv
import gzip
import hashlib
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from watch import config as C  # noqa: E402

START = date.fromisoformat(C.START[:10])


def monday(d):
    return d - timedelta(days=d.weekday())


def line_key(r):
    """Every field but invoice_id. From Sep 2025 the invoice_id names a whole invoice, not one line, and the
    Oct to Dec 2025 export repeats lines under a second invoice. Lines identical on every other field are rare
    in clean months (about 450 a month), so this drops the repeats and very little else."""
    return hashlib.blake2b("\x1f".join(v or "" for k, v in r.items() if k != "invoice_id").encode(), digest_size=12).digest()


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def rows(paths):
    for p in paths:
        with open(p, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                yield r


def main(paths):
    paths = sorted(paths)
    if not paths:
        sys.exit("give the CSV exports as arguments")
    seen = set()
    vend = defaultdict(lambda: {"name": "", "dollars_2025": 0.0, "liters_2025": 0.0, "stores": set(), "cats": defaultdict(float)})
    # first pass: vendors (2025) and store-week totals for every supplier
    store_week = defaultdict(float)
    stores = {}
    max_day = None
    n = dup = 0
    for r in rows(paths):
        d = date.fromisoformat((r.get("ordered_on") or "")[:10])
        k = line_key(r)  # late 2025 lines appear twice under new invoice numbers; count each line once
        if k in seen:
            dup += 1
            continue
        seen.add(k)
        n += 1
        max_day = d if max_day is None or d > max_day else max_day
        liters = num(r.get("sales_liters"))
        st = (r.get("store_no") or "").strip()
        if d >= START and st:
            store_week[(monday(d).isoformat(), st)] += liters / C.LITERS_PER_CASE
            stores[st] = {"name": (r.get("store_name") or "").strip(), "city": (r.get("store_city") or "").strip().title(),
                          "county": (r.get("county_name") or "").strip().title()}
        if d.year == 2025:
            v = vend[(r.get("vendor_number") or "").strip()]
            v["name"] = (r.get("vendor_name") or "").strip()
            v["dollars_2025"] += num(r.get("sales_dollars"))
            v["liters_2025"] += liters
            v["stores"].add(st)
            v["cats"][(r.get("category_name") or "").strip()] += liters
    ranked = sorted(vend.items(), key=lambda kv: -kv[1]["dollars_2025"])
    out_v = []
    for i, (k, v) in enumerate(ranked, 1):
        out_v.append({"rank": i, "vendor": k, "name": v["name"], "dollars_2025": round(v["dollars_2025"]),
                      "cases_2025": round(v["liters_2025"] / C.LITERS_PER_CASE), "stores_2025": len(v["stores"]),
                      "categories": [c for c, _ in sorted(v["cats"].items(), key=lambda x: -x[1])[:6]]})
    lo, hi = C.VENDOR_RANKS
    tracked = {v["vendor"] for v in out_v[lo - 1:hi]}
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data/vendors.json").write_text(json.dumps({"rows_read": n, "duplicate_lines": dup, "max_day": max_day.isoformat(),
                                                         "files": [Path(p).name for p in paths], "tracked": sorted(tracked),
                                                         "vendors": out_v[:60]}, indent=1))
    # second pass: the panel for tracked suppliers
    panel = defaultdict(lambda: [0.0, 0.0])
    seen.clear()
    for r in rows(paths):
        vn = (r.get("vendor_number") or "").strip()
        if vn not in tracked:
            continue
        d = date.fromisoformat((r.get("ordered_on") or "")[:10])
        k = line_key(r)
        if k in seen:
            continue
        seen.add(k)
        if d < START:
            continue
        key = (monday(d).isoformat(), vn, (r.get("store_no") or "").strip(), (r.get("category_name") or "").strip())
        panel[key][0] += num(r.get("sales_liters")) / C.LITERS_PER_CASE
        panel[key][1] += num(r.get("sales_dollars"))
    with gzip.open(ROOT / "data/panel.csv.gz", "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["week", "vendor", "store", "category", "cases", "dollars"])
        for k in sorted(panel):
            w.writerow([*k, round(panel[k][0], 3), round(panel[k][1], 2)])
    with gzip.open(ROOT / "data/store_week.csv.gz", "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["week", "store", "cases_all"])
        for k in sorted(store_week):
            w.writerow([*k, round(store_week[k], 3)])
    (ROOT / "data/stores.json").write_text(json.dumps(stores, indent=0, sort_keys=True))
    print(f"{n:,} lines ({dup:,} duplicates skipped), latest order {max_day}, "
          f"{len(panel):,} panel rows for {len(tracked)} suppliers, {len(stores):,} stores")


if __name__ == "__main__":
    main(sys.argv[1:])
