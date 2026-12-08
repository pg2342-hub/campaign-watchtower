"""A small fake export in the Iowa Data Hub CSV layout, for tests only (never shipped as results)."""
import csv
from datetime import date, timedelta

import numpy as np

COLS = ["invoice_id", "ordered_on", "store_no", "store_name", "store_address", "store_city", "store_zip_code",
        "county_fips_code", "county_name", "category_code", "category_name", "vendor_number", "vendor_name",
        "item_no", "im_desc", "pack", "bottle_volume_ml", "state_bottle_cost", "state_bottle_retail",
        "sales_bottles", "sales_dollars", "sales_liters", "sales_gallons"]
CATS = ["AMERICAN VODKAS", "CANADIAN WHISKIES", "SPICED RUM", "TEQUILA", "STRAIGHT BOURBON WHISKIES", "CREAM LIQUEURS"]


def write(path, start=date(2025, 1, 6), end=date(2026, 11, 27), n_vendors=32, n_stores=240, n_counties=8, seed=3):
    rng = np.random.default_rng(seed)
    vendors = [(f"{100 + i}", f"VENDOR {i:02d} SPIRITS", CATS[i % len(CATS)], CATS[(i + 2) % len(CATS)],
                3.0 / (1 + i) ** 0.6) for i in range(n_vendors)]
    stores = [(f"{2000 + s}", f"STORE {s:03d}", f"TOWN{s % 20}", f"COUNTY{s % n_counties}") for s in range(n_stores)]
    size = rng.lognormal(0, 0.6, n_stores)
    n = 0
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        d = start
        while d <= end:
            season = 1 + 0.25 * np.sin((d.timetuple().tm_yday / 365) * 2 * np.pi)
            for si, (sn, name, city, county) in enumerate(stores):
                for vi, (vn, vname, c1, c2) in enumerate([v[:4] for v in vendors]):
                    lam = vendors[vi][4] * size[si] * season
                    if rng.random() > min(0.9, lam):
                        continue
                    cat = c1 if rng.random() < 0.7 else c2
                    bottles = int(rng.integers(6, 48))
                    liters = bottles * 0.75
                    n += 1
                    w.writerow([f"INV{n}", (d + timedelta(days=int(rng.integers(0, 5)))).isoformat(), sn, name, "",
                                city, "50000", "19001", county, "1", cat, vn, vname, "1", "X", 12, 750, 10, 15,
                                bottles, bottles * 15.0, liters, liters / 3.785])
            d += timedelta(days=7)
    return n
