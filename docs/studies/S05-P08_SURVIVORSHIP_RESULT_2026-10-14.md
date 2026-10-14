# S05-P08 survivorship bias (2026-10-14, UTC)

Run by `scripts/run_survivorship.py`. Pre-registration: `docs/studies/SURVIVORSHIP_PREREG.md`, SHA-256 `41a0059a18820c11f9d073e058155469b9dfc2ba6dcdfffd4ee5f5cab8decf0c`. Signals 2019-01-01 to 2026-09-30; survivors: 3,904 stocks, 745,875 signals; each delisted stock weighs 5.51.

Bias = survivors' mean net return per 20-session trade minus the mean with the delisted sample, per signal week; week-clustered 95% interval (bootstrap).

| Volume scale | Delisting exit | Bias, pp per trade | 95% interval | Weeks | Weeks with a delisted signal | Delisted stocks signalled | Delisted signals |
|---|---|---|---|---|---|---|---|
| primary, volume / 2.08 | last close | -0.046 | -0.071 to -0.021 | 402 | 98% | 168 | 14,893 |
| primary, volume / 2.08 | last close x 0.70 below $1 | -0.046 | -0.071 to -0.021 | 402 | 98% | 168 | 14,893 |
| volume not divided | last close | -0.047 | -0.078 to -0.017 | 402 | 99% | 203 | 18,869 |
| volume not divided | last close x 0.70 below $1 | -0.047 | -0.078 to -0.017 | 402 | 99% | 203 | 18,869 |

**Caveats:** the delisted side uses Tiingo's dividend-adjusted prices and the survivors IBKR's price-only bars, so the bias shown is smaller than the true one (the prereg's conservative direction); the 0.70 haircut is from the literature, not tested here; split basis as in every VH report.

## Reading (📊 Quinn, 2026-10-14)

- **The measured bias is slightly negative:** −0.046 percentage points per 20-session trade (95% week-clustered interval −0.071 to −0.021, 402 weeks). Adding the delisted sample raises the mean a little, so in this design the survivors-only data did not flatter results over 2019-2026 (PROVEN for this sample and design).
- **Why it may not be negative in truth** (INFERRED):
  - the delisted side earns dividends (Tiingo's adjusted prices) and the survivors do not (IBKR's price-only bars). The prereg names this the conservative direction: the true bias is higher than the measured one, by up to a dividend payer's 20-session yield, roughly 0.1 to 0.2 pp;
  - many delistings are takeovers and SPAC mergers, which tend to end at a premium.
- **The haircut sensitivity changes nothing:** no delisted signal (price ≥ $5 at entry) fell below $1 before its prices ended inside a hold. **The volume scale barely matters either:** −0.047 when not divided.
- **For later reports:** survivorship flattery in this design is small, likely under about 0.2 pp per 20-session trade (INFERRED: the measured bound plus the dividend asymmetry). Every VH report's caveat cites this result.
