# afterbell-hip3-radar

Open-source holiday oracle-freeze monitor, margin-mode auditor, protocol specification, and independent Hyperliquid `builder_fills` verifier for **HIP-3 `dex=xyz` (`trade.xyz`)** perpetual markets.

- **Live Non-US Terminal**: https://afterbell.fastmesh.dev *(HTTP 451 enforced at Cloudflare edge for US, CA-ON, and OFAC jurisdictions)*
- **Live Audit Endpoint**: https://afterbell.fastmesh.dev/api/audit
- **Active Mainnet Builder Address**: `0x8c0734ece873c40c545bda3de6ca2f4eff5124fa` (`builderStatus: "active"`, `105.28 USDC` Perps, `userAbstraction: "disabled"` Standard/manual mode; baseline `builderRewards: "0.0"`)
- **Standalone Verifier**: https://afterbell.fastmesh.dev/verify_afterbell.py (`SHA-256: 122c1066bd1c52882a5f39ecdd7f1211393cef1c6d07a285759c87dae621aa3e`)
- **Self-Hosted TV Webhook Repo**: https://github.com/pjrpjr/tradingview-hyperliquid-webhook *(free `$0/mo` Cloudflare Worker + 4 PineScript v6 templates + holiday oracle-freeze guards)*
- **External Geo-Fence Proof (2026-12-23)**: https://check-host.net/check-report/6290d089k7c (`15/15 PASS` — US-LA/DAL/NY, RU-MOW, IR-THR return `451`; CA-BC, SG, JP, HK, DE, GB, FR, CH, NL, UA-Kyiv return `200`; `CA-ON` & remaining OFAC regions verified in unit tests)

## Contents

| File | Description |
|---|---|
| `verify_afterbell.py` | Zero-dependency Python 3.9+ independent auditor (built-in pure-stdlib LZ4 Frame decoder, 14-col `builder_fills` CSV parser with self/wash-pair exclusion, `userAbstraction in ("default", "disabled")` check, v3 dual-track fee gate `0 / 2.0 bps ($5k cap) / 0.02%` + `60/40` KOL Signal Direct, 7-day stop-loss tracker `2026-12-30T18:30Z`, `/api/markets/all` + `/api/webhook/invalid` 404 + `/api/webhooks` 451 checks, SHA-256 manifest) |
| `docs/CONTRACT.md` | Single-source-of-truth Hyperliquid HIP-3 `dex=xyz` protocol specification (`assetId` formula, exact Growth Mode / Non-GM fees, EIP-712 `ApproveBuilderFee` & msgpack L1 Phantom Agent byte ordering, 2026-12-23..2027-01-05 holiday schedule, geo-fence policy) |
| `docs/xyz_ticker_map.json` | All 159 `xyz:*` tickers (`140 active` / `19 delisted`) mapped to `{region, exposureRegion, exchange, assetClass, scheduleGroup, dualListingRef, fxConvertedOracle}` |
| `LICENSE` | MIT License |

## Why This Exists

Traditional equity and futures venues close for holidays (Christmas Eve 2026-12-24 early closes: HKEX 04:00/04:10 UTC, LSE 12:30 UTC, Euronext 13:05 UTC, NYSE/Nasdaq 18:00 UTC, CME Equity 18:15 UTC, CME Energy/Metals/FX 18:45 UTC; Christmas Day 2026-12-25 closed everywhere except **TSE** and **SSE**) while 24/7 Hyperliquid HIP-3 perpetuals keep trading under internal orderbook-EMA pricing.

`afterbell-hip3-radar` gives non-US APAC and European traders transparent, reproducible visibility into:

1. **Exchange Close & Oracle-Freeze Countdowns** (NYSE/Nasdaq, CME Equity, CME Energy/Metals/FX, LSE, Euronext, HKEX, KRX, TSE, TWSE, SSE, NSE).
2. **Per-Contract Growth Mode vs Standard Fee Status** (`134/140` active GM at `0.3 bps` maker / `0.9 bps` taker vs `6/140` active non-GM — `GOLD`, `MSTR`, `PURRDAT`, `STRC`, `BMNR`, `WULF` — at `3.0 bps` maker / `9.0 bps` taker; `148/159` total incl. 19 delisted; `deployerFeeScale = "1.0"`).
3. **Margin-Mode Gap Exposure** (`118/140` active `noCross` + `22/140` active cross-capable; all `9` `strictIsolated` contracts are delisted).
4. **Listed-Equity Clarity** (via Hyperliquid `perpAnnotation`: `xyz:ANT`, `xyz:SPCX`, `xyz:CBRS`, `xyz:QNT`, `xyz:SHEIN`, `xyz:PURRDAT`, `xyz:STRC`, `xyz:DRAM` are listed equities, NOT pre-IPO).
5. **30-Day Real Settled Funding & Top-20 L2Book `$10k–$1M` Slippage Snapshots**.
6. **Cryptographically Independent Builder-Fee Verification** (`verify_afterbell.py`).

## Verify Independently (Zero Trust)

```bash
python3 verify_afterbell.py \
  --builder 0x8c0734ece873c40c545bda3de6ca2f4eff5124fa \
  --endpoint https://afterbell.fastmesh.dev \
  --days 7
```

`verify_afterbell.py` independently queries `https://api.hyperliquid.xyz/info`, downloads daily `https://stats-data.hyperliquid.xyz/Mainnet/builder_fills/{builder_lower}/{YYYYMMDD}.csv.lz4` archives (14 cols, snake_case `builder_fee` in USD/USDC; uppercase builder returns HTTP 403; note `tid`/`oid`/`hash` live only on `/info` `userFills`), excludes self-fills/wash pairs, checks HTTP 451 geo-fence behavior, and writes a deterministic SHA-256 manifest. It exits non-zero whenever any verification gate is unmet — including honest `RC=1` on fresh launch day when `referral_rewards = 0.0` and `0` external wallets have traded yet.

## Transparent Fee Disclosure (v3 Dual-Track)

- **Exchange / HIP-3 base fee** applies separately (Growth Mode tier 0: `0.3 bps` maker / `0.9 bps` taker; Non-GM tier 0: `3.0 bps` maker / `9.0 bps` taker; subject to user VIP/staking/referral discounts).
- **AfterBell personal self-use** (`0x8c0734ece873c40c545bda3de6ca2f4eff5124fa`): **Maker (`Alo` Post-Only) `0.0 bps` forever** (`builder` omitted on-chain); **Taker / Crossing (`Market`, `Ioc`, `Gtc`) `0.0 bps` on first `$5,000` cumulative volume per wallet**, then **`2.0 bps` (`f=20`)** (`ApproveBuilderFee` `maxFeeRate: "0.02%"`). Note: `Gtc` orders may cross immediately as taker; only `Alo` Post-Only guarantees `0.0 bps` maker.
- **KOL Signal Direct** (`?ref=<kol>&bps=<2..6>`): explicit user-signed `2–6 bps` (`0.02%–0.06%`), each subscriber binds their own webhook URL to their own TradingView Alert (zero 1-to-N fan-out), split **`60% KOL / 40% AfterBell`**, reconciled strictly from Hyperliquid `builder_fills` CSV archives.
- **Custody**: Zero custody for browser trades; TV Webhook cloud execution uses only limited **API Agent Keys** (`extraAgents` verified, cannot withdraw, AES-256-GCM encrypted).
- **7-Day Stop-Loss Target (`2026-12-30T18:30:00Z`)**: `>= 10` external wallets `ApproveBuilderFee` AND `> $100` net builder fees.

## Jurisdiction & Risk Notice

Not available in the United States, Ontario (Canada), or OFAC comprehensively sanctioned jurisdictions (`CU`, `IR`, `KP`, `SY`, `RU`, `BY`, and occupied `UA` regions Crimea/Sevastopol/Donetsk/Luhansk). Perpetual futures carry high risk of total margin loss, particularly during holiday internal-oracle windows and exchange reopens. Nothing here is investment advice.

## License

MIT — see [LICENSE](./LICENSE).
