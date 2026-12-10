"""S14-P01 K1: every start refuses a knob whose registry value is not its code constant (ADR-002 rule 6, change of
2026-12-10: Rowan's decision on Juno's S14-P01 review P2-2 (a) and her diff-check F2).

``velocity.config.loader.load()`` compares each of the 19 ``code`` knobs with the constant it names, in every mode,
numerically (``Decimal(str(constant)) == Decimal(str(value))``, as ``tests/velocity/test_knobs.py`` does, with the same
reader). The five ``ceiling`` knobs (``live_*``) are not compared; only they carry a ``ceiling``, each exactly its own
D18 key (Juno's K1 review, F1). One ``ConfigError`` names every mismatch with both values; a knob with neither
reference or both, a reference outside ``velocity.<module>:<attribute>`` (a part starting with ``_`` included, F3), one
that cannot be read and a constant that is text (F4) refuse too. Nothing turns the check off. Scratch copies of
``config/`` only; no network, no IBKR.
"""

from __future__ import annotations

import inspect
import re
import shutil
import sys
import tomllib
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from velocity.config import ConfigError, Mode, load, loader
from velocity.config.loader import CODE_RULE, RECEIPT_KEY, code_value

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = tomllib.loads((ROOT / "config" / "knobs.toml").read_text(encoding="utf-8"))["knobs"]
FAKE_LIVE = "U1234567"  # a made-up live id
FAKE_KEY = "fake-receipt-key-for-tests-only-0123456789"
SECRETS = (lambda name: FAKE_KEY if name == RECEIPT_KEY else "fake-token-for-tests")
PROBE = "kai_k1_probe_module"  # a module outside velocity that records being imported

# knob: (a different registry literal, the same value as a constant, as one commit would set both). Each passes the
# loader's other checks (ranges, stop slippage >= slippage), so only the code check can refuse it.
CHANGES: dict[str, tuple[str, Any]] = {
    "research_stale_days": ("10", 10),
    "forecast_probability_tolerance": ('"0.4"', Decimal("0.4")),
    "research_clock_tolerance_minutes": ("6", 6),
    "earnings_blackout_sessions": ("10", 10),
    "earnings_overdue_cap_sessions": ("15", 15),
    "earnings_calendar_max_age_days": ("4", 4),
    "report_request_repeat_hours": ("12", 12),
    "report_request_answer_days": ("5", 5),
    "price_close_stamp_seconds": ("30", 30),
    "botdata_no_run_warning_days": ("8", 8),
    "slow_publish_minutes": ("30", 30),
    "fill_participation": ('"0.05"', Decimal("0.05")),
    "slippage_bps": ('"8"', Decimal("8")),
    "stop_slippage_bps": ('"12"', Decimal("12")),
    "min_slippage_ticks": ('"1"', Decimal("1")),
    "ibkr_volume_lot": ("1", 1),
    "liquidity_min_price": ('"6"', Decimal("6")),
    "liquidity_min_dollar_volume_20d": ('"4000000"', Decimal("4000000")),
    "pending_result_alert_minutes": ("20", 20),
}
LOADER_READ = set(loader.KNOB_DEFAULTS.values())
# the team's D18 limits, written out here rather than read from the code under test (Juno's K1 review, F1)
TEAM_D18 = ("daily_halt_usd", "max_position_usd", "max_positions", "planned_loss_per_trade_usd", "total_halt_usd")


@pytest.fixture()
def cfg(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    return d


@pytest.fixture()
def local(tmp_path: Path) -> Path:
    p = tmp_path / "settings.toml"
    p.write_text(f'[account]\nlive_allow_list = ["{FAKE_LIVE}"]\n', encoding="utf-8")
    return p


def load_mode(mode: Mode | str, cfg: Path, local: Path):
    return load(mode, live_flag=Mode(mode) is Mode.LIVE, config_dir=cfg, local_path=local, secrets=SECRETS)


def set_field(cfg: Path, name: str, field: str, literal: str | None) -> None:
    """Set (or with None remove) ``field`` of ``[knobs.<name>]`` in the scratch registry; add it when absent."""
    path = cfg / "knobs.toml"
    text = path.read_text(encoding="utf-8")
    start = text.index(f"[knobs.{name}]")
    end = text.find("\n[", start + 1)
    end = len(text) if end < 0 else end
    block = text[start:end]
    line = re.compile(rf"(?m)^{field} = .*\n?")
    if literal is None:
        block = line.sub("", block, count=1)
    elif line.search(block):
        block = line.sub(lambda _: f"{field} = {literal}\n", block, count=1)  # no escapes in the literal
    else:
        block = block.rstrip("\n") + f"\n{field} = {literal}\n"
    path.write_text(text[:start] + block + text[end:], encoding="utf-8")


def mismatch(name: str, shown: str) -> str:
    ref = REGISTRY[name]["code"]
    return f"knobs.{name} = {shown}, but the code runs {ref} = {code_value(ref)}"


def shown(literal: str) -> str:
    return literal.strip('"')


# --- the table covers the registry ------------------------------------------------------------------------------

def test_the_table_is_every_code_knob_and_no_ceiling_knob() -> None:
    """The decision names 19 ``code`` knobs and 5 ``ceiling`` knobs; a knob added later must join the table."""
    code = {n for n, k in REGISTRY.items() if "code" in k}
    ceiling = {n for n, k in REGISTRY.items() if "ceiling" in k}
    assert set(CHANGES) == code and not code & ceiling and code | ceiling == set(REGISTRY)
    assert ceiling == set(loader.LIVE_RISK_KNOBS.values()) and LOADER_READ <= code
    assert "pending_result_alert_minutes" in code and REGISTRY["pending_result_alert_minutes"]["owner"] == "RISK"
    assert loader.CEILING_REFS == {n: REGISTRY[n]["ceiling"] for n in ceiling} == {
        f"live_{k}": f"velocity.risk.ceiling:D18.{k}" for k in TEAM_D18}


# --- a registry value alone refuses, in every mode ----------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(CHANGES))
def test_each_code_knob_edited_alone_refuses_naming_it_with_both_values(cfg: Path, local: Path, name: str) -> None:
    literal, _ = CHANGES[name]
    set_field(cfg, name, "value", literal)
    with pytest.raises(ConfigError) as err:
        load_mode(Mode.PAPER, cfg, local)
    assert str(err.value) == f"knobs.toml: {mismatch(name, shown(literal))}; {CODE_RULE}"


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("name", ["earnings_blackout_sessions", "slippage_bps", "pending_result_alert_minutes"])
def test_the_check_runs_in_every_mode(cfg: Path, local: Path, mode: Mode, name: str) -> None:
    """DEV and BACKTEST too: a BACKTEST's config_loaded is study evidence (ADR-002 rule 6, 2026-12-10)."""
    load_mode(mode, cfg, local)  # the committed registry loads in this mode
    set_field(cfg, name, "value", CHANGES[name][0])
    with pytest.raises(ConfigError, match=re.escape(mismatch(name, shown(CHANGES[name][0])))):
        load_mode(mode, cfg, local)


def test_the_old_case_refuses_with_the_adr_s_words(cfg: Path, local: Path) -> None:
    """Juno's probe (S14-P01 review, P2-2): an uncommitted 21 -> 10 was recorded while every decision ran 21."""
    set_field(cfg, "earnings_blackout_sessions", "value", "10")
    with pytest.raises(ConfigError) as err:
        load_mode(Mode.BACKTEST, cfg, local)
    assert str(err.value) == (
        "knobs.toml: knobs.earnings_blackout_sessions = 10, but the code runs "
        "velocity.data.earnings:EARNINGS_BLACKOUT_SESSIONS = 21; a knob changes only with its code constant, in one "
        "commit (ADR-002 rule 6). Refusing to start.")


def test_two_mismatches_are_both_named_in_one_error_sorted_by_knob(cfg: Path, local: Path) -> None:
    for name in ("slippage_bps", "earnings_blackout_sessions", "pending_result_alert_minutes"):
        set_field(cfg, name, "value", CHANGES[name][0])
    with pytest.raises(ConfigError) as err:
        load_mode(Mode.PAPER, cfg, local)
    assert str(err.value) == ("knobs.toml: " + "; ".join(mismatch(n, shown(CHANGES[n][0])) for n in (
        "earnings_blackout_sessions", "pending_result_alert_minutes", "slippage_bps")) + f"; {CODE_RULE}")


@pytest.mark.parametrize("name, literal", [
    ("stop_slippage_bps", '"10.0001"'), ("slippage_bps", '"9.9999"'), ("fill_participation", '"0.1000001"'),
    ("fill_participation", '"0.0999999"'), ("earnings_blackout_sessions", "21.000001"),
    ("earnings_blackout_sessions", "20.999999"), ("liquidity_min_dollar_volume_20d", '"5000000.01"'),
])
def test_any_difference_either_way_refuses_no_tolerance(cfg: Path, local: Path, name: str, literal: str) -> None:
    set_field(cfg, name, "value", literal)
    with pytest.raises(ConfigError, match=re.escape(mismatch(name, shown(literal)))):
        load_mode(Mode.PAPER, cfg, local)


@pytest.mark.parametrize("name, literal", [("earnings_blackout_sessions", "21.0"), ("slippage_bps", '"10.00"'),
                                           ("fill_participation", '"0.1"'), ("min_slippage_ticks", "0.5"),
                                           ("liquidity_min_dollar_volume_20d", '"5E+6"')])
def test_a_value_numerically_equal_to_its_constant_loads(cfg: Path, local: Path, name: str, literal: str) -> None:
    """A numeric compare, not text: 21.0 is 21 (the registry keeps the text it was given in knob_values)."""
    set_field(cfg, name, "value", literal)
    settings = load_mode(Mode.PAPER, cfg, local)
    assert str(settings.knob_values[name]) == shown(literal)


@pytest.mark.parametrize("literal, constant, runs", [("true", None, "60"), ('"Infinity"', Decimal("Infinity"), "Infinity"),
                                                     ('"NaN"', None, "60"), ('"ten"', None, "60"),
                                                     ('"ten"', "ten", "a str"), ("60", "60", "a str")])
def test_a_value_or_constant_that_is_not_a_finite_number_refuses(cfg: Path, local: Path, knob_constant, literal: str,
                                                                  constant: Any, runs: str) -> None:
    """Fail closed: true/false, text and a non-finite number never count as equal, even to the same constant. A
    constant that is not a number is named by its type, never printed; a text constant that reads as the registry's
    number is still text, not what a decision computes with (Juno's K1 review, F4)."""
    if constant is not None:
        knob_constant("slow_publish_minutes", constant)
    set_field(cfg, "slow_publish_minutes", "value", literal)  # a knob no setting reads: only this check sees it
    with pytest.raises(ConfigError, match=re.escape(
            f"knobs.slow_publish_minutes = {shown(literal).replace('true', 'True')}, but the code runs "
            f"velocity.research.history:SLOW_PUBLISH_MINUTES = {runs} (both must be finite numbers); {CODE_RULE}")):
        load_mode(Mode.PAPER, cfg, local)


# --- a knob and its constant changed together load, and the change is recorded ------------------------------------

@pytest.mark.parametrize("name", sorted(CHANGES))
def test_a_knob_changed_with_its_constant_loads_and_config_changed_lists_it(cfg: Path, local: Path, knob_constant,
                                                                            name: str) -> None:
    before = load_mode(Mode.PAPER, cfg, local)
    literal, constant = CHANGES[name]
    set_field(cfg, name, "value", literal)
    knob_constant(name, constant)
    after = load_mode(Mode.PAPER, cfg, local)
    change = loader.changed_record(before.loaded_record(), after.loaded_record(), risk_knobs=after.risk_knob_names)
    assert change is not None
    if name in after.risk_knob_names:  # the RISK knob shows only as the flag (ADR-002 rule 3)
        assert change["changed_keys"] == [] and change["risk_hash_changed"]
    else:
        old = REGISTRY[name]["value"]
        assert change["changed_values"][f"knobs.{name}"] == {"old": old, "new": tomllib.loads(f"v = {literal}")["v"]}
        assert set(change["changed_keys"]) - {f"knobs.{name}"} <= {".".join(k) for k in loader.KNOB_DEFAULTS}
        assert (len(change["changed_keys"]) == 2) == (name in LOADER_READ) and not change["risk_hash_changed"]


def test_a_ceiling_knob_change_still_loads_outside_the_live_contract(cfg: Path, local: Path) -> None:
    """The live_* knobs have no constant; _check_team_limits holds them under D18 in LIVE and LIVE_READ_ONLY."""
    set_field(cfg, "live_max_position_usd", "value", '"140"')
    for mode in (Mode.DEV, Mode.BACKTEST, Mode.PAPER):
        assert load_mode(mode, cfg, local).mode is mode
    with pytest.raises(ConfigError, match="above its RISK knob live_max_position_usd = 140"):  # not the code check
        load_mode(Mode.LIVE, cfg, local)


# --- every knob has exactly one reference, of one shape -----------------------------------------------------------

def test_a_knob_with_neither_reference_refuses(cfg: Path, local: Path) -> None:
    set_field(cfg, "slow_publish_minutes", "code", None)
    with pytest.raises(ConfigError, match=r"knobs\.slow_publish_minutes needs a code or a ceiling reference, not "
                                          r"neither"):
        load_mode(Mode.DEV, cfg, local)


def test_a_made_up_knob_with_no_reference_refuses(cfg: Path, local: Path) -> None:
    with (cfg / "knobs.toml").open("a", encoding="utf-8") as f:
        f.write('\n[knobs.made_up_knob]\nsection = "research"\nowner = "RESEARCH"\nvalue = 3\n')
    with pytest.raises(ConfigError, match=r"knobs\.made_up_knob needs a code or a ceiling reference, not neither"):
        load_mode(Mode.BACKTEST, cfg, local)


@pytest.mark.parametrize("name, field, literal", [
    ("slow_publish_minutes", "ceiling", '"velocity.risk.ceiling:D18.max_positions"'),
    ("live_max_position_usd", "code", '"velocity.risk.ceiling:D18.max_position_usd"'),
])
def test_a_knob_with_both_references_refuses(cfg: Path, local: Path, name: str, field: str, literal: str) -> None:
    set_field(cfg, name, field, literal)
    with pytest.raises(ConfigError, match=rf"knobs\.{name} needs a code or a ceiling reference, not both"):
        load_mode(Mode.PAPER, cfg, local)


# --- a ceiling only on the team's D18 limits, each exactly its own (Juno's K1 review, F1) -------------------------

NOT_A_TEAM_LIMIT = ("knobs.toml: knobs.earnings_blackout_sessions: a ceiling reference is only for the team's D18 "
                    "limits (" + ", ".join(sorted(f"live_{k}" for k in TEAM_D18)) + "); every other knob names its "
                    "code constant, so no knob runs unchecked (ADR-002 rule 6). Refusing to start.")


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("literal", ['"velocity.risk.ceiling:D18.max_positions"', '"anything at all"', "5"])
def test_a_code_swapped_for_a_ceiling_refuses_in_every_mode_naming_the_knob(cfg: Path, local: Path, mode: Mode,
                                                                           literal: str) -> None:
    """Juno's probe 4: value 10 with any ``ceiling`` in place of its ``code`` started in all five modes, so
    ``config_loaded`` recorded 10 while every decision ran 21."""
    set_field(cfg, "earnings_blackout_sessions", "value", "10")
    set_field(cfg, "earnings_blackout_sessions", "code", None)
    set_field(cfg, "earnings_blackout_sessions", "ceiling", literal)
    with pytest.raises(ConfigError) as err:
        load_mode(mode, cfg, local)
    assert str(err.value) == NOT_A_TEAM_LIMIT


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("field, literal", [
    ("ceiling", '"velocity.risk.ceiling:D18.max_position_usd"'),  # another D18 key: still a reference of the shape
    ("ceiling", '"velocity.risk.ceiling:D18.max_positions "'), ("ceiling", '"anything at all"'), ("ceiling", "2"),
    ("code", '"velocity.risk.ceiling:D18.max_positions"'),  # compared with D18's own 2, it loaded before F1
])
def test_a_team_d18_limit_needs_exactly_its_own_ceiling_in_every_mode(cfg: Path, local: Path, mode: Mode, field: str,
                                                                      literal: str) -> None:
    load_mode(mode, cfg, local)  # the committed registry loads in this mode
    if field == "code":
        set_field(cfg, "live_max_positions", "ceiling", None)
    set_field(cfg, "live_max_positions", field, literal)
    with pytest.raises(ConfigError) as err:
        load_mode(mode, cfg, local)
    assert str(err.value) == ('knobs.toml: knobs.live_max_positions is a team D18 limit: it needs ceiling = '
                              '"velocity.risk.ceiling:D18.max_positions" and no code reference (ADR-002 rule 6). '
                              'Refusing to start.')


BAD_REFS = ['"os:sep"', f'"{PROBE}:VALUE"', '"velocity"', '"velocity:MIN_PRICE"', '"velocity.data.universe"',
            '"velocity.data.universe:"', '"velocityx.data.universe:MIN_PRICE"', '"velocity_x.universe:MIN_PRICE"',
            '"velocity.data.universe:MIN PRICE"', '" velocity.data.universe:MIN_PRICE"',
            '"velocity.data.universe:MIN_PRICE\\n"', '"velocity/data/universe:MIN_PRICE"',
            '"velocity..data.universe:MIN_PRICE"', '"velocity.data.universe:MIN_PRICE()"', '""', "5", "true",
            '"velocity.engine.costs:Schedule.__init__"', '"velocity.data.universe:_same_name"',
            '"velocity.runtime.__main__:X"', '"velocity._x:Y"']  # a module part never starts with _ (K1 review, F3)


@pytest.mark.parametrize("literal", BAD_REFS)
def test_a_reference_of_another_shape_refuses_before_anything_is_imported(cfg: Path, local: Path, tmp_path: Path,
                                                                         monkeypatch: pytest.MonkeyPatch,
                                                                         literal: str) -> None:
    """``velocity.<module>:<attribute>`` only: a module outside velocity is never imported (the probe below would
    record it), and the shapes of all references are checked before any module is (the bad one is on a knob that
    sorts last, so a check made knob by knob would import the others first)."""
    (tmp_path / f"{PROBE}.py").write_text("import pathlib\nVALUE = 5_000_000\n"
                                          "pathlib.Path(__file__).with_suffix('.ran').touch()\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    imported: list[str] = []

    def record(name: str, *args: Any) -> Any:
        imported.append(name)
        raise AssertionError(f"imported {name}")

    monkeypatch.setattr(loader, "importlib", SimpleNamespace(import_module=record))
    assert sorted(REGISTRY)[-1] == "stop_slippage_bps" and "code" in REGISTRY["stop_slippage_bps"]
    set_field(cfg, "stop_slippage_bps", "code", literal)
    with pytest.raises(ConfigError, match=r"knobs\.stop_slippage_bps: code = .* is not a "
                                          r"velocity\.<module>:<attribute> reference"):
        load_mode(Mode.PAPER, cfg, local)
    assert imported == [] and PROBE not in sys.modules and not (tmp_path / f"{PROBE}.ran").exists()


def test_the_probe_module_would_record_an_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The control for the test above: importing the probe leaves its mark."""
    import importlib
    (tmp_path / f"{PROBE}.py").write_text("import pathlib\npathlib.Path(__file__).with_suffix('.ran').touch()\n",
                                          encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        importlib.import_module(PROBE)
        assert (tmp_path / f"{PROBE}.ran").exists()
    finally:
        sys.modules.pop(PROBE, None)


@pytest.mark.parametrize("ref, words", [
    ("velocity.data.universe:NO_SUCH_CONSTANT", "cannot read velocity.data.universe:NO_SUCH_CONSTANT (AttributeError)"),
    ("velocity.no_such_module:MIN_PRICE", "cannot read velocity.no_such_module:MIN_PRICE (ModuleNotFoundError)"),
    ("velocity.risk.ceiling:D18.no_such_key", "cannot read velocity.risk.ceiling:D18.no_such_key (KeyError)"),
    ("velocity.engine.costs:Schedule.no_such_field", "(AttributeError)"),
    ("velocity.config.loader:subprocess.os.environ.HOME",  # never through another module to the environment
     "cannot read velocity.config.loader:subprocess.os.environ.HOME: subprocess is a module, not a constant"),
    ("velocity.config.loader:importlib", "importlib is a module, not a constant"),
])
def test_a_reference_that_cannot_be_read_refuses_naming_the_knob(cfg: Path, local: Path, ref: str, words: str) -> None:
    set_field(cfg, "liquidity_min_price", "code", f'"{ref}"')
    with pytest.raises(ConfigError, match=r"knobs\.liquidity_min_price: .*" + re.escape(words)):
        load_mode(Mode.BACKTEST, cfg, local)


def test_code_value_is_the_one_reader_and_refuses_a_bad_shape_itself() -> None:
    """test_knobs.py reads constants with this same function (CI and every start compare alike)."""
    import test_knobs
    assert test_knobs.code_value is code_value
    assert code_value("velocity.engine.costs:Schedule.slippage_bps") == Decimal("10")
    assert code_value("velocity.risk.ceiling:D18.max_positions") == 2
    with pytest.raises(ConfigError, match="is not a velocity.<module>:<attribute> reference"):
        code_value("os:sep")


# --- a malformed value keeps its own message; nothing turns the check off ----------------------------------------

def test_a_malformed_value_keeps_its_own_message(cfg: Path, local: Path) -> None:
    set_field(cfg, "earnings_blackout_sessions", "value", "[10]")
    with pytest.raises(ConfigError, match=r"knobs\.earnings_blackout_sessions: a value must be text"):
        load_mode(Mode.PAPER, cfg, local)


def test_no_parameter_turns_the_check_off() -> None:
    """ADR-002 rule 5: a mode and --live, nothing else (no flag, setting or environment variable for this check)."""
    assert list(inspect.signature(load).parameters) == ["mode", "live_flag", "config_dir", "local_path", "secrets"]
    assert list(inspect.signature(loader._check_code_knobs).parameters) == ["knobs"]
