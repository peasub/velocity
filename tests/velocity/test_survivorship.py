"""S05-P08: the survivorship measure on a small, known case."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from velocity.studies.survivorship import DELISTED, delisted_frame, signals, weekly_bias


def frame(security_id: str, closes: list[float], start: str = "2018-01-01") -> pd.DataFrame:
    days = pd.bdate_range(start, periods=len(closes))
    return pd.DataFrame({"security_id": security_id, "session": days, "open": closes, "high": closes, "low": closes,
                         "close": closes, "volume": 1_000_000.0})


def test_a_delisted_stock_exits_at_its_last_close_and_the_bias_is_survivors_minus_all() -> None:
    survivor = frame("NYSE:S", [20.0] * 400)
    sinking = frame(DELISTED + "D", [20.0] * 300 + [0.5] * 5)  # collapses to $0.50, then its prices end
    sig = signals(pd.concat([survivor, sinking]), "2018-12-01", "2019-12-31")
    d = sig[sig["security_id"] == DELISTED + "D"]
    assert (d["net_last"] < -0.9).any()  # a hold over the collapse exits at the last close, $0.50 from $20
    assert (d["net_haircut"] <= d["net_last"]).all() and (d["net_haircut"] < d["net_last"]).any()  # below $1: x 0.70
    week = weekly_bias(sig, weight=5.51, column="net_last")
    hit = week[week["any_delisted"]]
    assert (hit["bias"] > -1e-12).all() and (hit["bias"] > 0.01).any()  # leaving it out flatters the survivors
    assert week.loc[~week["any_delisted"], "bias"].abs().max() == pytest.approx(0.0)


def test_tiingo_files_become_adjusted_frames_on_ibkr_s_volume_scale(tmp_path: Path) -> None:
    path = tmp_path / "ZUO.json"
    path.write_text(json.dumps({"sample": {"symbol": "ZUO"}, "prices": [
        {"date": "2023-12-14T00:00:00.000Z", "adjOpen": 4.0, "adjHigh": 5.0, "adjLow": 3.0, "adjClose": 4.84,
         "adjVolume": 2080, "close": 4.84, "open": 4.0, "volume": 2080}]}), encoding="utf-8")
    f = delisted_frame(path, volume_divisor=2.08)
    assert f["security_id"].iloc[0] == DELISTED + "ZUO" and f["close"].iloc[0] == 4.84
    assert f["volume"].iloc[0] == pytest.approx(1000.0)



def test_only_holds_cut_by_the_delisting_exit_at_the_last_close_and_the_weight_counts() -> None:
    """Juno's S05-P08 review, F6: a delisted stock's signals long before its delisting exit normally after 20 sessions;
    the weight decides how much the delisted signals pull the week's mean."""
    survivor = frame("NYSE:S", [20.0] * 400)
    rising = frame(DELISTED + "R", [20.0 + 0.1 * i for i in range(300)])  # bought out at a premium, then gone
    sig = signals(pd.concat([survivor, rising]), "2018-12-01", "2019-12-31")
    r = sig[sig["security_id"] == DELISTED + "R"].sort_values("session")
    assert r["net_last"].iloc[0] < 0.06  # an early signal: a normal hold (about +4%), not the last close (about +10%)
    week = weekly_bias(sig, weight=5.51, column="net_last")
    once = weekly_bias(sig, weight=1.0, column="net_last")
    shared = week.index.intersection(once.index)[week.loc[week.index.intersection(once.index), "any_delisted"]]
    assert (week.loc[shared, "bias"].abs() > once.loc[shared, "bias"].abs()).all()  # weight 5.51 pulls harder
