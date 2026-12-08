"""The code side of the watchtower: weeks, program pacing, alert rules, planted issues,
and the context each alert carries to the triage step. No model calls here."""
import re
import gzip
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C


# ---------- loading ----------

def load(root):
    root = Path(root)
    panel = pd.read_csv(root / "data/panel.csv.gz", dtype={"vendor": str, "store": str, "category": str})
    # the state spells two categories both ways ("... & LIQUEUR" and "... & LIQUEURS")
    panel["category"] = panel["category"].fillna("").str.replace(r"CORDIALS & LIQUEURS$", "CORDIALS & LIQUEUR", regex=True)
    sw = pd.read_csv(root / "data/store_week.csv.gz", dtype={"store": str})
    stores = json.loads((root / "data/stores.json").read_text())
    meta = json.loads((root / "data/vendors.json").read_text())
    return panel, sw, stores, meta


FIX = {"Us": "US", "Usa": "USA", "Llc": "LLC", "Ll": "LLC", "Mccormick": "McCormick", "Usdp": "USDP", "Mhw": "MHW",
       "Ltd": "Ltd", "E": "E", "J": "J", "Iv": "IV", "Ii": "II", "Mcnally": "McNally"}


def pretty(name):
    """State vendor names are upper case; title-case them and fix the obvious acronyms."""
    def cap(w):          # capitalize each hyphen part; leave letters after an apostrophe alone (Sam's, not Sam'S)
        return re.sub(r"[^-/]+", lambda m: m.group(0)[:1].upper() + m.group(0)[1:].lower(), w)
    words = name.replace("&AMP;", "&").split(" ")
    out = []
    for i, w in enumerate(words):
        t = cap(w)
        core = t.rstrip(",.")
        core = FIX.get(core, core)
        if i and core.lower() in SMALL:
            core = core.lower()
        out.append(core + ("," if t.endswith(",") else ""))
    return " ".join(out).strip()


SMALL = {"and", "of", "the", "on", "at"}


def complete_weeks(sw, max_day):
    """Every Monday in the data, dropping a last week whose orders are not in yet (Friday not reached)."""
    weeks = sorted(sw["week"].unique())
    last = date.fromisoformat(weeks[-1])
    if date.fromisoformat(max_day) < last + timedelta(days=4):
        weeks = weeks[:-1]
    return weeks


def ly(week):
    """The same week a year earlier (52 weeks, so weekdays line up)."""
    return (date.fromisoformat(week) - timedelta(days=364)).isoformat()


class Frame:
    """Week windows shared by every rule."""

    def __init__(self, weeks):
        self.weeks = weeks
        self.recent = weeks[-C.RECENT_WEEKS:]
        self.prior = weeks[-C.RECENT_WEEKS - C.DROP_PRIOR_WEEKS:-C.RECENT_WEEKS]
        self.lookback = weeks[-C.RECENT_WEEKS - C.LAPSE_LOOKBACK:-C.RECENT_WEEKS]
        half = C.PROGRAM_WEEKS // 2
        self.elapsed = weeks[-half:]                       # program started `half` weeks ago
        start = date.fromisoformat(self.elapsed[0])
        self.program = [(start + timedelta(weeks=i)).isoformat() for i in range(C.PROGRAM_WEEKS)]
        self.remaining = self.program[half:]
        self.view = weeks[-(C.RECENT_WEEKS + C.LAPSE_LOOKBACK):]  # weeks shown in an alert's table: every week the rules read

    def to_dict(self):
        return {"recent": self.recent, "prior": self.prior, "lookback": self.lookback,
                "program": self.program, "elapsed": self.elapsed, "as_of": self.weeks[-1]}


# ---------- choosing program suppliers ----------

def program_suppliers(panel, meta):
    """The tracked suppliers with the widest store reach that share a category with another tracked supplier."""
    vs = {v["vendor"]: v for v in meta["vendors"]}
    tracked = [v for v in meta["tracked"] if v not in C.EXCLUDE_VENDORS]
    cats = {v: set(vs[v]["categories"][:3]) for v in tracked if v in vs}
    ok = [v for v in tracked if v in cats and any(cats[v] & cats[w] for w in cats if w != v)]
    ok.sort(key=lambda v: (-vs[v]["stores_2025"], v))
    return ok[:C.PROGRAM_SUPPLIERS]


# ---------- helpers on the panel ----------

def with_county(panel, stores):
    p = panel.copy()
    p["county"] = p["store"].map(lambda s: stores.get(s, {}).get("county", ""))
    return p


def weekly(p, weeks, by):
    """cases per (by..., week) for the given weeks, as a pivot with zero-filled weeks."""
    q = p[p["week"].isin(weeks)].groupby(by + ["week"])["cases"].sum().unstack("week")
    return q.reindex(columns=weeks).fillna(0.0)


def store_county(sw, stores):
    s = sw.copy()
    s["county"] = s["store"].map(lambda x: stores.get(x, {}).get("county", ""))
    return s


# ---------- planted issues ----------

def plant(panel, sw, stores, F, programs, vnames, rng):
    """Plant known issues in a copy of the real data. Returns (panel, sw, seeds)."""
    p = with_county(panel, stores)
    sw = store_county(sw, stores)
    seeds = []
    used_stores, used_counties = set(), set()
    regular = {}
    county_pace = {}
    cw = sw[sw["week"].isin(F.prior + F.recent)].groupby(["county", "week"])["cases_all"].sum().unstack(fill_value=0.0)
    m_ratio = cw.reindex(columns=F.recent, fill_value=0.0).mean(axis=1) / \
        cw.reindex(columns=F.prior, fill_value=0.0).mean(axis=1).replace(0, np.nan)
    market_ok = set(m_ratio[m_ratio.between(*C.MARKET_STEADY)].index)
    for v in programs:
        pv = p[p["vendor"] == v]
        look = weekly(pv, F.lookback, ["store"])
        rec = weekly(pv, F.recent, ["store"])
        n_look = (look > 0).sum(axis=1)
        n_rec = (rec > 0).sum(axis=1).reindex(n_look.index).fillna(0)
        regular[v] = set(n_look[(n_look >= C.LAPSE_MIN_WEEKS) & (look.sum(axis=1) >= C.LAPSE_MIN_CASES) & (n_rec >= 3)].index)
        cp = weekly(pv, F.prior + F.recent, ["county"])
        pri = cp[F.prior].mean(axis=1)
        ratio = cp[F.recent].mean(axis=1) / pri.replace(0, np.nan)
        lyw = [ly(w) for w in F.prior + F.recent]
        cly = weekly(pv, lyw, ["county"]).reindex(cp.index).fillna(0)
        ly_ratio = cly[lyw[-C.RECENT_WEEKS:]].mean(axis=1) / cly[lyw[:-C.RECENT_WEEKS]].mean(axis=1).replace(0, np.nan)
        steady = (pri >= C.DROP_MIN_CASES) & ratio.between(0.85, 1.3) & ly_ratio.between(0.8, 1.3)
        county_pace[v] = sorted((c for c in steady[steady].index if c in market_ok), key=lambda c: -pri[c])

    def pick(cands):
        cands = sorted(cands)
        return cands[int(rng.integers(len(cands)))] if cands else None

    # 1) accounts that stopped ordering from everyone (closure or a feed problem at one store)
    counts = {}
    for v in programs:
        for s in regular[v]:
            counts[s] = counts.get(s, 0) + 1
    multi = [s for s, n in counts.items() if n >= 2]
    for _ in range(3):
        s = pick([x for x in multi if x not in used_stores])
        if s is None:
            break
        used_stores.add(s)
        m = p["store"].eq(s) & p["week"].isin(F.recent)
        p = p[~m]
        sw.loc[sw["store"].eq(s) & sw["week"].isin(F.recent), "cases_all"] = 0.0
        seeds.append({"type": "account_stopped_everything", "store": s, "county": stores[s]["county"],
                      "suppliers": sorted(v for v in programs if s in regular[v])})
    # 2) feed gaps: a county's last 2 weeks came in for no supplier
    gap_weeks = F.recent[-2:]
    shared = {}
    for v in programs:
        for c in county_pace[v]:
            shared[c] = shared.get(c, 0) + 1
    gap_cands = [c for c, n in shared.items() if n >= 2 and c not in {stores[s]["county"] for s in used_stores}]
    for _ in range(3):
        c = pick([x for x in gap_cands if x not in used_counties])
        if c is None:
            break
        used_counties.add(c)
        in_c = sorted(set(sw.loc[sw["county"].eq(c), "store"]))
        lost = set(rng.choice(in_c, size=max(1, int(round(C.GAP_SHARE * len(in_c)))), replace=False))
        p = p[~(p["store"].isin(lost) & p["week"].isin(gap_weeks))]
        sw.loc[sw["store"].isin(lost) & sw["week"].isin(gap_weeks), "cases_all"] = 0.0
        seeds.append({"type": "data_feed_gap", "county": c, "weeks": gap_weeks,
                      "suppliers": sorted(v for v in programs if c in county_pace[v])})
    # 3) per supplier: one account lost to a competitor, one territory decline, one seasonal dip
    for v in programs:
        pv = p[p["vendor"] == v]
        # lost to competitor
        cands = []
        for s in sorted(regular[v] - used_stores):
            if counts.get(s, 0) > 1:
                continue
            cat_cases = pv[pv["store"].eq(s) & pv["week"].isin(F.lookback)].groupby("category")["cases"].sum()
            if cat_cases.empty:
                continue
            cat = cat_cases.idxmax()
            rivals = sorted(set(p.loc[p["category"].eq(cat) & ~p["vendor"].eq(v), "vendor"]))
            county = stores[s]["county"]
            share = cat_cases.sum() / max(1e-9, pv[pv["county"].eq(county) & pv["week"].isin(F.lookback)]["cases"].sum())
            rec_cases = pv[pv["store"].eq(s) & pv["week"].isin(F.recent)]["cases"].sum()
            lw = pv[pv["store"].eq(s) & pv["week"].isin(F.lookback)].groupby("week")["cases"].sum()
            if lw.max() > 0.35 * lw.sum():          # one stocking buy dominates: a gap here would look normal
                continue
            if (rivals and share < 0.2 and cat_cases.max() >= C.LAPSE_MIN_CASES and rec_cases >= 2.0
                    and county not in used_counties):
                cands.append((s, cat, rivals))
        if cands:
            s, cat, rivals = cands[int(rng.integers(len(cands)))]
            w = rivals[int(rng.integers(len(rivals)))]
            m = p["vendor"].eq(v) & p["store"].eq(s) & p["week"].isin(F.recent)
            moved = p[m].copy()                      # the rival takes the whole account
            p = p[~m]
            moved["vendor"] = w
            moved["cases"] = (moved["cases"] * 0.85).round(3)
            moved["dollars"] = (moved["dollars"] * 0.85).round(2)
            p = pd.concat([p, moved], ignore_index=True)
            used_stores.add(s)
            seeds.append({"type": "lost_to_competitor", "supplier": v, "store": s, "county": stores[s]["county"],
                          "category": cat, "competitor": w, "competitor_name": vnames.get(w, w)})
        # territory decline and seasonal dip, in two different steady counties
        free = [c for c in county_pace[v] if c not in used_counties
                and c not in {stores[s]["county"] for s in used_stores}]
        for kind in ("territory_decline", "seasonal_pattern"):
            c = pick(free)
            if c is None:
                continue
            free.remove(c)
            used_counties.add(c)
            weeks = list(F.recent) + ([ly(w) for w in F.recent] if kind == "seasonal_pattern" else [])
            m = p["vendor"].eq(v) & p["county"].eq(c) & p["week"].isin(weeks)
            p.loc[m, "cases"] = (p.loc[m, "cases"] * 0.5).round(3)
            p.loc[m, "dollars"] = (p.loc[m, "dollars"] * 0.5).round(2)
            seeds.append({"type": kind, "supplier": v, "county": c})
    return p.drop(columns=["county"]), sw.drop(columns=["county"]), seeds


# ---------- rules ----------

def pacing(p, F, v):
    pv = p[p["vendor"] == v]
    by_week = pv.groupby("week")["cases"].sum()
    actual = [float(by_week.get(w, 0.0)) for w in F.elapsed]
    base = [float(by_week.get(ly(w), 0.0)) for w in F.program]
    goal = [b * (1 + C.GROWTH_GOAL) for b in base]
    half = len(F.elapsed)
    to_date, goal_to_date = sum(actual), sum(goal[:half])
    ly_to_date = sum(base[:half])
    trend = to_date / ly_to_date if ly_to_date else 0.0
    projected = to_date + trend * sum(base[half:])
    return {"weeks": F.program, "actual": [round(a, 1) for a in actual], "goal": [round(g, 1) for g in goal],
            "last_year": [round(b, 1) for b in base], "cases_to_date": round(to_date), "goal_to_date": round(goal_to_date),
            "pace": round(to_date / goal_to_date, 3) if goal_to_date else None,
            "program_goal": round(sum(goal)), "projected": round(projected),
            "yoy_to_date": round(trend - 1, 3), "behind": bool(goal_to_date and to_date < C.PACE_ALERT * goal_to_date)}


def rule_alerts(p, sw, stores, F, programs):
    """Fire the two account/territory rules for every program supplier. No limits, no triage."""
    pc = with_county(p, stores)
    out = []
    for v in programs:
        pv = pc[pc["vendor"] == v]
        look = weekly(pv, F.lookback, ["store"])
        rec = weekly(pv, F.recent, ["store"]).reindex(look.index).fillna(0)
        n_look = (look > 0).sum(axis=1)
        lapsed = n_look[(n_look >= C.LAPSE_MIN_WEEKS) & (look.sum(axis=1) >= C.LAPSE_MIN_CASES) & (rec.sum(axis=1) == 0)]
        for s in lapsed.index:
            out.append({"rule": "lapsed_account", "supplier": v, "store": s, "county": stores.get(s, {}).get("county", ""),
                        "weeks_ordered": int(n_look[s]), "lookback_cases": round(float(look.loc[s].sum()), 1),
                        "size": float(look.loc[s].sum())})
        cp = weekly(pv, F.prior + F.recent, ["county"])
        pri = cp[F.prior].mean(axis=1)
        rcn = cp[F.recent].mean(axis=1)
        hit = (pri >= C.DROP_MIN_CASES) & (rcn <= C.DROP_RATIO * pri)
        for c in cp.index[hit]:
            out.append({"rule": "territory_drop", "supplier": v, "county": c, "prior_avg": round(float(pri[c]), 1),
                        "recent_avg": round(float(rcn[c]), 1), "change": round(float(rcn[c] / pri[c] - 1), 3),
                        "size": float(pri[c])})
    return out


def label(alert, seeds):
    """The planted cause behind an alert, or None for a real (unplanted) alert. 'conflict' = touched by a plant
    in a way that makes the cause ambiguous, so it is neither graded nor shown as real."""
    for s in seeds:
        t = s["type"]
        if t == "account_stopped_everything":
            if alert["rule"] == "lapsed_account" and alert.get("store") == s["store"]:
                return t
            if alert["rule"] == "territory_drop" and alert["county"] == s["county"]:
                return "conflict"
        elif t == "data_feed_gap":
            if alert["county"] == s["county"]:
                return t if alert["rule"] == "territory_drop" else "conflict"
        elif alert["supplier"] == s.get("supplier"):
            if t == "lost_to_competitor":
                if alert.get("store") == s["store"]:
                    return t
                if alert["rule"] == "territory_drop" and alert["county"] == s["county"]:
                    return "conflict"
            elif alert["rule"] == "territory_drop" and alert["county"] == s["county"]:
                return t
            elif alert["county"] == s["county"]:
                return "conflict"
    return None


def alert_key(a):
    return (a["rule"], a["supplier"], a.get("store") if a["rule"] == "lapsed_account" else a["county"])


def select(alerts, seeds, fired_before=()):
    """Every planted alert, plus the largest real alerts per supplier and rule. An alert that already fired
    on the untouched data was not caused by the plant, so its planted label would be a guess: it is dropped."""
    graded, real, conflicts = [], [], 0
    before = set(fired_before)
    gap = {}
    for a in sorted(alerts, key=lambda a: -a["size"]):
        lab = label(a, seeds)
        if lab and lab != "conflict" and alert_key(a) in before:
            lab = "conflict"
        if lab == "conflict":
            conflicts += 1
        elif lab in ("data_feed_gap", "account_stopped_everything"):
            k = (lab, a.get("store") if lab == "account_stopped_everything" else a["county"])
            gap[k] = gap.get(k, 0) + 1
            if gap[k] <= C.GAP_ALERTS_KEPT:
                graded.append({**a, "truth": lab})
        elif lab:
            graded.append({**a, "truth": lab})
        else:
            real.append(a)
    keep = []
    for key in sorted({(a["supplier"], a["rule"]) for a in real}):
        group = sorted([a for a in real if (a["supplier"], a["rule"]) == key], key=lambda a: -a["size"])
        keep += group[:C.NATURAL_PER_RULE]
    return graded, keep, conflicts


# ---------- what the triage step sees ----------

def holidays(year):
    def nth(month, weekday, n):
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    may31 = date(year, 5, 31)
    return {"New Year": date(year, 1, 1), "Memorial Day": may31 - timedelta(days=may31.weekday()),
            "Independence Day": date(year, 7, 4), "Labor Day": nth(9, 0, 1), "Thanksgiving": nth(11, 3, 4),
            "Christmas": date(year, 12, 25)}


def holiday_weeks(weeks):
    out = {}
    for w in weeks:
        d0 = date.fromisoformat(w)
        for y in (d0.year, d0.year + 1):
            for name, h in holidays(y).items():
                if d0 <= h < d0 + timedelta(days=7):
                    out[w] = name
    return out


def context(alert, p, sw, stores, F, vnames):
    """Plain-text brief for one alert: the numbers a sales-ops analyst would pull before deciding."""
    v = alert["supplier"]
    pc = with_county(p, stores)
    swc = store_county(sw, stores)
    view = F.view
    lyv = [ly(w) for w in view]
    if alert["rule"] == "lapsed_account":
        s = alert["store"]
        st = stores.get(s, {})
        where = pc["store"].eq(s)
        all_here = swc[swc["store"].eq(s)].groupby("week")["cases_all"].sum()
        head = (f"Alert: account went quiet. {st.get('name', s)}, {st.get('city', '')} ({st.get('county', '')} County) "
                f"ordered {vnames[v]} in {alert['weeks_ordered']} of the {len(F.lookback)} weeks before the last "
                f"{len(F.recent)} weeks ({alert['lookback_cases']:,.1f} cases), and has not ordered it since.")
        unit = "this account"
    else:
        c = alert["county"]
        where = pc["county"].eq(c)
        all_here = swc[swc["county"].eq(c)].groupby("week")["cases_all"].sum()
        head = (f"Alert: territory drop. {vnames[v]} cases in {c} County averaged {alert['recent_avg']:,.1f} a week "
                f"over the last {len(F.recent)} weeks, {abs(alert['change']) * 100:.0f}% under the "
                f"{alert['prior_avg']:,.1f} a week of the {len(F.prior)} weeks before.")
        unit = f"{c} County"
    mine = pc[where & pc["vendor"].eq(v)]
    mw = mine.groupby("week")["cases"].sum()
    cats = (mine[mine["week"].isin(F.lookback + F.recent)].groupby("category")["cases"].sum()
            .sort_values(ascending=False).index[:2].tolist())
    hol = holiday_weeks(view + lyv)
    lines = [head, "",
             f"Weekly cases, {unit} (9-liter cases; 'all suppliers' counts every supplier the state ships, not just the tracked ones):",
             "week | " + vnames[v] + " | same week last year | all suppliers | all suppliers last year | note"]
    for w, l in zip(view, lyv):
        note = ", ".join(x for x in (hol.get(w, ""), ("last year: " + hol[l]) if l in hol else "") if x)
        lines.append(f"{w} | {mw.get(w, 0.0):,.1f} | {mw.get(l, 0.0):,.1f} | {all_here.get(w, 0.0):,.1f} | "
                     f"{all_here.get(l, 0.0):,.1f} | {note}")
    if cats:
        others = pc[where & ~pc["vendor"].eq(v) & pc["category"].isin(cats) & pc["week"].isin(view)]
        top = others.groupby("vendor")["cases"].sum().sort_values(ascending=False).index[:3].tolist()
        # also the rival whose orders grew most in the last weeks, as an analyst would check
        rec = others[others["week"].isin(F.recent)].groupby("vendor")["cases"].sum() / len(F.recent)
        bef = others[others["week"].isin(F.lookback)].groupby("vendor")["cases"].sum() / len(F.lookback)
        gain = rec.sub(bef, fill_value=0.0).sort_values(ascending=False)
        if len(gain) and gain.iloc[0] > 0 and gain.index[0] not in top:
            top.append(gain.index[0])
        lines += ["", f"Other tracked suppliers in {vnames[v]}'s main categories here ({', '.join(cats)}), weekly cases:",
                  "week | " + " | ".join(vnames.get(x, x) for x in top) if top else "none order these categories here"]
        if top:
            ow = others.groupby(["vendor", "week"])["cases"].sum()
            for w in view:
                lines.append(w + " | " + " | ".join(f"{ow.get((x, w), 0.0):,.1f}" for x in top))
    return "\n".join(lines)
