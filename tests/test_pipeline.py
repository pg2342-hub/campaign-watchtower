"""End to end on a small fake export: aggregate, plant, fire, brief, grade."""
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import fixture  # noqa: E402
from watch import config as C, engine as E  # noqa: E402


@pytest.fixture(scope="module")
def work(tmp_path_factory):
    d = tmp_path_factory.mktemp("cwt")
    for sub in ("watch", "scripts"):
        shutil.copytree(ROOT / sub, d / sub)
    cfg = d / "watch/config.py"
    cfg.write_text(cfg.read_text().replace("DROP_MIN_CASES = 12.0", "DROP_MIN_CASES = 5.0"))
    (d / "data/raw").mkdir(parents=True)
    fixture.write(d / "data/raw/fake.csv")
    subprocess.run([sys.executable, "scripts/aggregate.py", "data/raw/fake.csv"], cwd=d, check=True)
    subprocess.run([sys.executable, "scripts/prepare.py"], cwd=d, check=True)
    return d


def load(d, name):
    return json.loads((d / "data" / name).read_text())


def test_plants_fire(work):
    prep = load(work, "prep.json")
    assert prep["seeds"], "no issues planted"
    assert prep["seeds_not_fired"] == []
    labels = load(work, "labels.json")
    assert {"lost_to_competitor", "account_stopped_everything", "data_feed_gap"} <= set(labels.values())


def test_no_answer_in_briefs(work):
    """The brief is all the model sees; it must not carry the planted cause or any planting words."""
    alerts = load(work, "alerts.json")
    banned = ["seed", "plant", "inject", "synthetic", "truth"] + [c for c in C.CAUSES if c != "other"]
    for a in alerts:
        text = a["brief"].lower()
        for w in banned:
            assert w not in text, (a["id"], w)
        assert set(a) == {"id", "supplier", "supplier_name", "rule", "store", "county", "store_name", "brief"}


def test_gap_capped(work):
    labels = load(work, "labels.json")
    prep = load(work, "prep.json")
    n_gaps = sum(s["type"] in ("data_feed_gap", "account_stopped_everything") for s in prep["seeds"])
    assert sum(v in ("data_feed_gap", "account_stopped_everything") for v in labels.values()) <= C.GAP_ALERTS_KEPT * n_gaps


def test_holidays():
    assert E.holidays(2026)["Thanksgiving"] == date(2026, 11, 26)
    assert E.holidays(2025)["Labor Day"] == date(2025, 9, 1)
    assert E.holiday_weeks(["2026-11-23"]) == {"2026-11-23": "Thanksgiving"}


def test_note_grader_catches_strays():
    sys.path.insert(0, str(ROOT / "scripts"))
    import score
    f = {"program": {"cases_to_date": "3,615", "pace_vs_goal": "86%"}, "act_this_week": [{"where": "Store 9 (Polk County)"}],
         "week_of": "November 23"}
    good = {"body": "Through November 23 you are at 3,615 cases, 86% of the goal. Store 9 needs a call."}
    bad = {"body": "You are at 3,700 cases. Store 9 needs a call and so does Store 4."}
    assert score.grade_note(good, f, ["Store 4"])["pass"]
    g = score.grade_note(bad, f, ["Store 4"])
    assert not g["pass"] and "3,700" in g["stray_numbers"] and g["named_held"] == ["Store 4"]
