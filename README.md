# campaign-watchtower

Demo page: https://pranavgudise.dev/campaign-watchtower/

A supplier growth program is watched account by account and territory by territory. Simple rules fire alerts when a regular account goes quiet or a county falls off, and they fire on noise as often as on real problems. This build puts Claude between the rules and the supplier: it triages every alert (cause, verdict, owner, next step), then writes each supplier's weekly program note from what is left.

1. **Real orders.** The Iowa Data Hub's Iowa Liquor Sales tables for 2025 and 2026: every Iowa store's orders of every supplier's products through the state, which acts as the wholesaler. A supplier stands in for a food brand, a store for a restaurant account, a county for a territory. Volume is in 9 liter cases.
2. **Programs.** Eight mid-size suppliers each get a 26 week program with a goal of last year's same weeks plus 8%, read at its halfway week.
3. **Rules.** An account that ordered a supplier in 6 of 13 weeks and none in the last 4; a county where the last 4 weeks ran at 75% or less of the 8 weeks before.
4. **Planted issues.** Known causes are planted in the real orders so triage can be graded: an account lost to a rival, an account that stopped buying from everyone, a territory decline, a two week feed gap, and a seasonal dip that also happened last year. The brief Claude reads never names the cause (see `tests/`).
5. **Triage and notes.** Claude reads each alert's numbers and picks cause, verdict and next step. Only alerts it marks act reach the weekly note; code checks that every number in a note comes from the facts it was given.
6. **Proving lift.** Code only: 200 fake programs per supplier on the real orders show how often a before and after readout claims lift that is not there, against a readout with a control group.

## Run

```
pip install -r requirements.txt
python scripts/aggregate.py data/raw/*.csv   # the hub's CSV exports -> weekly panel
python scripts/prepare.py                    # plant, fire rules, briefs, pacing, lift readout
python scripts/triage.py --runs 3            # Message Batches API (ANTHROPIC_API_KEY)
python scripts/notes.py --runs 3
python scripts/score.py                      # runs/results.json
python scripts/build_demo.py                 # docs/index.html
pytest -q
```

The `record` workflow runs everything after `aggregate.py` in GitHub Actions and publishes the page. The raw CSVs are not in the repo (about a gigabyte); `data/` holds the weekly panel built from them.
