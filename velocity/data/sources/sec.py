"""SEC EDGAR as a free, point-in-time source (S05-P07; S05-P06 pick #1, ADR-011).

- **Results as filed:** every XBRL fact (us-gaap and dei) with the filing it came from.
- **Earnings-release times:** 8-K filings with item 2.02.
- **Delisting notices:** Form 25 and 25-NSE.
- **Filing documents:** a filing's main document as filed, for text that is not tagged (S06-P08).

**Point in time:** a fact is known from its filing's EDGAR acceptance time. When the filing is not in the
company's filing index, Velocity uses the start of the day after the filing date (New York), which is
never early.

**Fair access** (SEC "Accessing EDGAR Data"):
- every request names a contact in its User-Agent (operator's permission, S05-P06; stored only in
  ``~/velocity-data/settings.toml``);
- at most about 8 requests a second, with retries on 429, 403 and 5xx.

Network access goes through an injectable ``opener``, so tests run on recorded responses.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import re
import time
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
SETTINGS = Path.home() / "velocity-data" / "settings.toml"
TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/{name}"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
DELISTING_FORMS = frozenset({"25", "25-NSE"})


def user_agent(path: Path = SETTINGS) -> str:
    """The contact SEC requires, from local settings (never from the repo)."""
    if not path.exists():
        raise RuntimeError(f"no SEC contact: add [sec] user_agent to {path}")
    ua = tomllib.loads(path.read_text(encoding="utf-8")).get("sec", {}).get("user_agent", "")
    if "@" not in ua:
        raise RuntimeError("the SEC user_agent must include a contact email")
    return ua


Opener = Callable[[urllib.request.Request, float], Any]


def _urlopen(req: urllib.request.Request, timeout: float) -> Any:
    import ssl
    ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem") if Path("/etc/ssl/cert.pem").exists() else None
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


class SecClient:
    def __init__(self, ua: str, *, opener: Opener = _urlopen, min_interval: float = 0.125, attempts: int = 4,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.ua, self.opener, self.min_interval, self.attempts = ua, opener, min_interval, attempts
        self.sleep, self.clock, self._last, self.calls = sleep, clock, -1e9, 0

    def get_json(self, url: str) -> Any:
        body = self.get(url)
        return None if body is None else json.loads(body)

    def get_text(self, url: str) -> str | None:
        body = self.get(url)
        return None if body is None else body.decode("utf-8", errors="replace")

    def get(self, url: str) -> bytes | None:
        """One paced request, with backoff on 403, 429 and 5xx; None for a 404."""
        for attempt in range(self.attempts):
            wait = self.min_interval - (self.clock() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = self.clock()
            self.calls += 1
            req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept-Encoding": "gzip"})
            try:
                with self.opener(req, 30) as resp:
                    body = resp.read()
                    if resp.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    return body
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                if exc.code not in (403, 429, 500, 502, 503, 504) or attempt == self.attempts - 1:
                    raise
                self.sleep(2 ** attempt * 2)  # back off: SEC asks clients to slow down, never to retry hard
        return None


@dataclass(frozen=True)
class Company:
    cik: int
    name: str
    ticker: str
    exchange: str | None


def companies(client: SecClient) -> dict[str, Company]:
    """Ticker -> company, from SEC's company_tickers_exchange.json."""
    data = client.get_json(TICKERS_URL)
    i = {name: n for n, name in enumerate(data["fields"])}
    return {row[i["ticker"]]: Company(int(row[i["cik"]]), row[i["name"]], row[i["ticker"]], row[i["exchange"]])
            for row in data["data"]}


@dataclass(frozen=True)
class Filing:
    accession: str
    form: str
    filed: dt.date
    accepted: dt.datetime | None  # UTC
    items: tuple[str, ...]
    primary_document: str | None = None  # the main document's file name in the filing's folder (S06-P08)


def _accepted(value: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except (ValueError, AttributeError):
        return None


def _rows(block: dict[str, list]) -> list[Filing]:
    out = []
    for n, acc in enumerate(block.get("accessionNumber", [])):
        items = tuple(x for x in (block.get("items", [""] * (n + 1))[n] or "").split(",") if x)
        out.append(Filing(acc, block["form"][n], dt.date.fromisoformat(block["filingDate"][n]),
                          _accepted(block.get("acceptanceDateTime", [""] * (n + 1))[n]), items,
                          block.get("primaryDocument", [""] * (n + 1))[n] or None))
    return out


def filings(client: SecClient, cik: int) -> list[Filing]:
    """Every filing in the company's EDGAR index (the recent block plus the older pages), oldest first."""
    sub = client.get_json(SUBMISSIONS_URL.format(name=f"CIK{cik:010d}.json"))
    if not sub:
        return []
    out = _rows(sub["filings"]["recent"])
    for page in sub["filings"].get("files", []):
        out += _rows(client.get_json(SUBMISSIONS_URL.format(name=page["name"])) or {})
    return sorted(out, key=lambda f: (f.filed, f.accession))


INDEX_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{accession}-index.htm"
_ACCEPTED = re.compile(r"Accepted</div>\s*<div class=\"info\">(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)<")
DOCUMENT_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{document}"


def document_url(cik: int, filing: Filing) -> str | None:
    """Where a filing's main document is in the EDGAR archive, or None when the index names none."""
    if not filing.primary_document:
        return None
    return DOCUMENT_URL.format(cik=cik, folder=filing.accession.replace("-", ""), document=filing.primary_document)


def document(client: SecClient, cik: int, filing: Filing) -> str | None:
    """A filing's main document as filed (its HTML), or None. EDGAR corrects a filing with a new one (an amendment)
    rather than changing it, so the text read today is taken as the text public from the filing's ``known_at``
    (INFERRED from EDGAR practice; the reader still keeps only filings public before the moment it checks)."""
    url = document_url(cik, filing)
    return None if url is None else client.get_text(url)


def page_accepted(html: str) -> dt.datetime | None:
    """The "Accepted" time on a filing's EDGAR index page, which EDGAR shows in New York time, in UTC. For some filers
    the submissions JSON is 4-5 hours later than this page (Juno's S11-P05 review, F1; PROVEN on Apple and Amazon)."""
    m = _ACCEPTED.search(html)
    if m is None:
        return None
    return dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=NY).astimezone(dt.timezone.utc)


def index_accepted(client: SecClient, cik: int, accession: str) -> dt.datetime | None:
    html = client.get_text(INDEX_URL.format(cik=cik, folder=accession.replace("-", ""), accession=accession))
    return None if html is None else page_accepted(html)


def true_acceptance(stored: dt.datetime, shifted: bool) -> dt.datetime:
    """The true acceptance time. For a shifted filer EDGAR's JSON holds the true UTC time plus the New York offset
    (Apple: page 16:30:28 New York, JSON 00:30:28 UTC the next day), so the true UTC time is the stored time's New York
    wall clock (S11-P05, Juno's review F1; offsets measured: 240 or 300 minutes, never anything else)."""
    if not shifted:
        return stored
    return stored.astimezone(NY).replace(tzinfo=dt.timezone.utc)


def known_at(filed: dt.date, accepted: dt.datetime | None) -> dt.datetime:
    """When a filing became public: EDGAR's acceptance time, or else the start of the next New York day."""
    if accepted is not None:
        return accepted
    return dt.datetime.combine(filed + dt.timedelta(days=1), dt.time(0, 0), NY).astimezone(dt.timezone.utc)


def earnings_releases(fs: Iterable[Filing]) -> list[Filing]:
    return [f for f in fs if f.form in ("8-K", "8-K/A") and "2.02" in f.items]


def delistings(fs: Iterable[Filing]) -> list[Filing]:
    return [f for f in fs if f.form in DELISTING_FORMS]


@dataclass(frozen=True)
class Fact:
    cik: int
    taxonomy: str
    concept: str
    unit: str
    period_start: dt.date | None
    period_end: dt.date
    value: Decimal
    form: str
    fiscal_year: int | None
    fiscal_period: str | None
    accession: str
    known_at: dt.datetime


def _number(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def facts(client: SecClient, cik: int, index: dict[str, Filing]) -> list[Fact]:
    """Every us-gaap and dei fact, each known from its own filing's acceptance time."""
    data = client.get_json(FACTS_URL.format(cik=cik))
    if not data:
        return []
    out = []
    for taxonomy in ("us-gaap", "dei"):
        for concept, body in data.get("facts", {}).get(taxonomy, {}).items():
            for unit, rows in body.get("units", {}).items():
                for r in rows:
                    value = _number(r.get("val"))
                    if value is None or not r.get("end") or not r.get("filed"):
                        continue
                    filing = index.get(r.get("accn", ""))
                    filed = dt.date.fromisoformat(r["filed"])
                    out.append(Fact(cik, taxonomy, concept, unit,
                                    dt.date.fromisoformat(r["start"]) if r.get("start") else None,
                                    dt.date.fromisoformat(r["end"]), value, r.get("form", ""), r.get("fy"),
                                    r.get("fp"), r.get("accn", ""), known_at(filed, filing.accepted if filing else None)))
    return out
