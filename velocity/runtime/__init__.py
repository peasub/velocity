"""Velocity's runtime on the iMac (S18-P02; ARCHITECTURE §6): the folder layout, the one entry point launchd starts,
the single-instance lock, the crash-loop stop and the research-load job.

- ``layout``: where the code, venv, logs, lock, restart record and allocator high-water mark live, outside
  ``~/Documents`` and apart from the ledger's folder;
- ``service`` (run as ``python -m velocity.runtime --mode PAPER``): every start, first or restart, takes the lock,
  passes the crash-loop guard and runs the whole start sequence before the day;
- ``lock``: one process at a time, by an exclusive ``flock``; never a sweep of processes by name;
- ``restarts``: launchd restarts after a crash; this record stops a crash loop and alerts (fail closed);
- ``research_job``: the research loads' own job, outside the daily decision window (ADR-014 rule 4);
- ``backup`` (S18-P05): daily backup sets (the ledgers with their ``.head``, the stores, the research archive, the
  masked settings, the halt files, the allocator's marks kept apart), a rehearsal restore into a scratch folder, and
  the operator's ledger restore, which never rolls the allocator's high-water mark back;
- ``logrotate`` (S18-P05): the jobs' and the paper Gateway's logs copied through ``redact`` by day, never the ledger.

The launchd templates are ``ops/imac/com.velocity.paper.plist``, ``com.velocity.rehearsal.plist``,
``com.velocity.research-load.plist`` and ``com.velocity.housekeeping.plist`` (``scripts/velocity_backup.py daily``).
Nothing here connects to IBKR or sends an order.
"""
