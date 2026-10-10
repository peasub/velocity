"""velocity_resources - proven, tested, asset-independent building blocks from V1.

Only code that worked in V1 (or was recovered from V1's history with passing tests)
and passes this package's own test suite lives here. Each module's docstring carries
its PROVENANCE (V1 path, commit, V1 tests), CHANGES MADE, KNOWN LIMITATIONS and a
status label. Subpackages are imported explicitly; importing this package pulls in
nothing heavy:

    from velocity_resources.stats.study_stats import cluster_bootstrap_ci
    from velocity_resources.indicators import ema, rsi_wilder, atr_wilder, adx_wilder

Subpackages: stats, ml, indicators, data, persistence, identity, money, execution,
ops, ui (the ui subpackage needs the ``ui`` extra: streamlit, altair, pandas).
"""

__version__ = "0.1.2"
