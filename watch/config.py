"""Every assumption in one place."""

# Source: Iowa Liquor Sales, Iowa Data Hub (data.iowa.gov), 2025 and 2026 tables, CSV export.
# Every row is one invoice line: a store ordering a supplier's product through the state,
# which is the wholesaler. Here a supplier (vendor) stands in for a food brand, a store for a
# restaurant account, and the state for the distributor. Volume is counted in 9-liter cases.
HUB_URL = "https://data.iowa.gov/catalog/dataset/1262"   # Iowa Liquor Sales, 2025 (dataset 1263 is 2026)
START = "2025-01-01T00:00:00"   # 2025 and 2026 tables: a year of history for year-over-year on the program weeks
VENDOR_RANKS = (11, 30)         # mid-size suppliers by 2025 sales: the 20 the build tracks
EXCLUDE_VENDORS = {"301"}        # a second vendor number for the rank-6 supplier, so not mid-size
PROGRAM_SUPPLIERS = 8           # of those, the ones that get a growth program and a weekly note
LITERS_PER_CASE = 9.0

# Program: a PROGRAM_WEEKS program whose halfway point is the last complete week in the data.
# Goal = the same weeks a year earlier, plus GROWTH_GOAL, paced week by week on last year's shape.
PROGRAM_WEEKS = 26              # a half-year program, read at its halfway week
GROWTH_GOAL = 0.08
PACE_ALERT = 0.95               # alert when cases to date are under 95% of the goal to date

# Alert rules (the code side, no model).
RECENT_WEEKS = 4                # "the last 4 weeks"
LAPSE_LOOKBACK = 13             # weeks before the recent window used to call an account regular
LAPSE_MIN_WEEKS = 6             # regular = ordered this supplier in at least 6 of those 13 weeks
LAPSE_MIN_CASES = 6.0           # ...and at least 6 cases in them (smaller accounts order too sporadically to alert on)
MARKET_STEADY = (0.85, 1.15)    # a county's all-supplier volume counts as steady in this band (recent vs prior)
DROP_PRIOR_WEEKS = 8
DROP_RATIO = 0.75               # territory alert: last 4 weeks at or under 75% of the prior 8 weeks' pace
DROP_MIN_CASES = 8.0            # territory must average at least this many cases a week before
NOTE_ACT_MAX = 4                # places named in a weekly note; the rest are counted
NATURAL_PER_RULE = 3            # real (unseeded) alerts kept per supplier per rule, largest first

# Seeded issues: planted in the real data so each one has a known cause.
SEED = 11
SEEDS_PER_TYPE = 1              # per program supplier, per type

MODEL = "claude-opus-5-5"
EFFORT = "low"

GAP_SHARE = 0.7                 # a feed gap drops this share of a county's stores for its last 2 weeks
GAP_ALERTS_KEPT = 3             # graded alerts kept per store or county gap (one gap fires for many suppliers)

VERDICTS = ["act", "route_to_ops", "no_action"]
CAUSES = ["lost_to_competitor", "account_stopped_everything", "territory_decline",
          "data_feed_gap", "seasonal_pattern", "other"]
OWNERS = ["supplier_rep", "distributor_rep", "platform_ops", "none"]

# What a correct triage looks like for each planted issue.
TRUTH = {
    "lost_to_competitor": {"cause": "lost_to_competitor", "verdicts": ["act"]},
    "account_stopped_everything": {"cause": "account_stopped_everything", "verdicts": ["route_to_ops", "act"]},
    "territory_decline": {"cause": "territory_decline", "verdicts": ["act"]},
    "data_feed_gap": {"cause": "data_feed_gap", "verdicts": ["route_to_ops"]},
    "seasonal_pattern": {"cause": "seasonal_pattern", "verdicts": ["no_action"]},
}
# A critical miss: a real issue called no_action, or a feed gap / seasonal dip sent to the supplier as act.
CRITICAL = {
    "lost_to_competitor": ["no_action"], "territory_decline": ["no_action"],
    "account_stopped_everything": ["no_action"],
    "data_feed_gap": ["act"], "seasonal_pattern": ["act"],
}

# Incrementality readout (code only).
LIFT_TEST_COUNTIES = 10
LIFT_TRIALS = 200
LIFT_CALL = 0.05                # a readout "claims lift" above +5%
LIFT_TRUE = 0.10                # planted true lift for the power check
