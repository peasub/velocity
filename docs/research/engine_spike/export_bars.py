"""Export the spike's bars from the local store (~/velocity-data/bars.duckdb) to <folder>/bars.csv. Read-only."""
import csv, pathlib, sys
import duckdb

out = pathlib.Path(sys.argv[1]) / "bars.csv"
con = duckdb.connect(str(pathlib.Path.home() / "velocity-data/bars.duckdb"), read_only=True)
rows = con.execute("""
  select security_id, symbol, session, open, high, low, close, volume from daily_bar
  where security_id in ('NYSE:LHX','NYSE:VRT','NASDAQ:PACB','NYSE:ETN') and session between '2025-09-01' and '2026-10-09'
  qualify row_number() over (partition by security_id, session order by known_at desc) = 1
  order by session, security_id""").fetchall()
with out.open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["security_id", "symbol", "session", "open", "high", "low", "close", "volume"])
    for r in rows:
        w.writerow([r[0], r[1], r[2].isoformat(), str(r[3]), str(r[4]), str(r[5]), str(r[6]), r[7]])
print(out, len(rows))
