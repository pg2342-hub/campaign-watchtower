"""Incrementality readout, code only: how often a test-territory readout claims lift that is not there.

For each program supplier, run LIFT_TRIALS fake programs on the real (unplanted) data: pick
LIFT_TEST_COUNTIES counties at random as the "test" territory during the program's elapsed weeks,
with no program at all. Two readouts:
  before/after : test counties this year vs the same weeks last year
  vs control   : that growth minus the growth of every other county (difference in differences)
A readout "claims lift" above LIFT_CALL. The power check plants a true LIFT_TRUE lift in the test
counties and counts how often each readout sees it.
"""
import numpy as np

from . import config as C
from .engine import ly, weekly, with_county


def readout(panel, stores, F, v, rng):
    pv = with_county(panel[panel["vendor"] == v], stores)
    now = weekly(pv, F.elapsed, ["county"]).sum(axis=1)
    before = weekly(pv, [ly(w) for w in F.elapsed], ["county"]).sum(axis=1)
    counties = sorted(c for c in set(now.index) | set(before.index) if before.get(c, 0) >= 5 * len(F.elapsed))
    now = now.reindex(counties).fillna(0.0)
    before = before.reindex(counties).fillna(0.0)
    k = min(C.LIFT_TEST_COUNTIES, max(1, len(counties) // 3))
    naive, did, naive_p, did_p = [], [], [], []
    for _ in range(C.LIFT_TRIALS):
        test = rng.choice(len(counties), size=k, replace=False)
        mask = np.zeros(len(counties), bool)
        mask[test] = True
        t_now, t_before = now[mask].sum(), before[mask].sum()
        c_now, c_before = now[~mask].sum(), before[~mask].sum()
        g_t, g_c = t_now / t_before - 1, c_now / c_before - 1
        naive.append(g_t)
        did.append(g_t - g_c)
        g_tp = t_now * (1 + C.LIFT_TRUE) / t_before - 1
        naive_p.append(g_tp)
        did_p.append(g_tp - g_c)
    naive, did, naive_p, did_p = map(np.array, (naive, did, naive_p, did_p))
    market = now.sum() / before.sum() - 1
    return {"counties": len(counties), "test_counties": k, "trials": C.LIFT_TRIALS, "market_yoy": round(float(market), 3),
            "naive_false_claims": round(float((naive > C.LIFT_CALL).mean()), 3),
            "did_false_claims": round(float((did > C.LIFT_CALL).mean()), 3),
            "naive_caught": round(float((naive_p > C.LIFT_CALL).mean()), 3),
            "did_caught": round(float((did_p > C.LIFT_CALL).mean()), 3),
            "naive_spread": [round(float(np.percentile(naive, q)), 3) for q in (5, 50, 95)],
            "did_spread": [round(float(np.percentile(did, q)), 3) for q in (5, 50, 95)]}
