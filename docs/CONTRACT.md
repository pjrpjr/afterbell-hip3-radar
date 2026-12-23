# AfterBell v3 — Technical Protocol & Compliance Contract (`CONTRACT.md`)

> **Single Source of Truth (v3: TradingView Webhook + Holiday/Oracle-Freeze Auto-Guard → Hyperliquid Full-Market Execution + 60/40 KOL Signal Direct)** for `@edge` (`worker/`), `@ui` (`frontend/`), `@verifier` (`verifier/`), and `@growth` (`growth/`).
> Every protocol field, count, fee formula, signing vector, CSV column, and holiday timestamp below was verified directly against live **Hyperliquid Mainnet & Testnet** APIs, official SDK source (`hyperliquid-dex/hyperliquid-python-sdk` & `@nktkas/hyperliquid`), live `stats-data.hyperliquid.xyz` LZ4 fills, TradingView webhook docs, and official exchange calendars (**2026-12-23..24 UTC**).

- **Companion ticker registry**: [`xyz_ticker_map.json`](./xyz_ticker_map.json) — all 159 `xyz:*` contracts mapped from live `perpDexs` + `metaAndAssetCtxs(dex="xyz")` + `perpCategories` + `perpAnnotation`.
- **Snapshot UTC**: `2026-12-23T14:22Z..14:30Z` (read-only public endpoints, zero keys, zero spend).

---

## 1. HIP-3 `dex=xyz` Metadata, Asset IDs & Fee Math

### 1.1 `perpDexs` Index & Identity
Queried via `POST https://api.hyperliquid.xyz/info` `{"type":"perpDexs"}` (11 entries: `[0]` is `null` native Hyperliquid perps, `[1..10]` are HIP-3 builder-deployed DEXs):

| Field | Value |
|---|---|
| `perpDexs` index (`perp_dex_index`) | **`1`** (`perpDexs[0] === null`, `perpDexs[1].name === "xyz"`) |
| `name` / `fullName` | `"xyz"` / `"XYZ"` (trade.xyz) |
| `deployer` | `0x88806a71d74ad0a510b350545c9ae490912f0888` |
| `feeRecipient` | `0x83ffcfb1f2ad843c474b2e28df86c721cb869d3a` |
| `oracleUpdater` | `null` (delegated to `subDeployers.setOracle`: `0x1234567890545d1df9ee64b35fdd16966e08acec`) |
| `collateralToken` | `0` (`USDC`, `tokenId: 0x6d1e7cde53ba9467b783cb7c530ce054`, `szDecimals: 8`, `weiDecimals: 8`) |
| `perpDexLimits` | `totalOiCap: $10,000,000,000`, `oiSzCapPerPerp: $20,000,000,000`, `maxTransferNtl: $3,000,000,000` (154 per-coin caps) |
| `totalNetDeposit` (`perpDexStatus`) | `$1,082,842,336.69` |

### 1.2 Exact Dynamic Multi-DEX & HIP-3 Asset ID Formula (Mainnet & Testnet)
Confirmed in `hyperliquid-python-sdk` (`hyperliquid/info.py`, `110000 + i * 10000` over `perp_dexs()[1:]`), equivalent to:

```text
// Native Core Perps (perpDexs[0] === null):
assetId = index_in_core_meta

// HIP-3 Builder-Deployed Perps (perp_dex_index >= 1):
assetId = 100000 + (perp_dex_index * 10000) + index_in_dex_meta
```

> **CRITICAL V3 RULE — NEVER hardcode `perp_dex_index` or Core `assetId`!** Always resolve dynamically via `POST /info {"type":"perpDexs"}` + `POST /info {"type":"meta","dex": dexName}` (verified live `2026-12-23T18:33Z`):
> - **Mainnet `perpDexs` (`11` entries)**: `[null, "xyz", "flx", "vntl", "hyna", "km", "abcd", "cash", "para", "mkts", "io"]`. Core meta has `235` assets (`BTC=0`, `ETH=1`, `ATOM=2`, `MATIC=3`, `DYDX=4`); `xyz` is index **`1`** (`110000..110158`).
> - **Testnet `perpDexs` (`299` entries)**: `xyz` is index **`65`** (`750000 + index_in_meta`), NOT `1`! Core meta has `213` assets (`SOL=0`, `APT=1`, `ATOM=2`, **`BTC=3`**, `ETH=4`) — `BTC` is NOT index `0` on Testnet!

Mainnet `xyz` examples: `xyz:XYZ100` → `110000`, `xyz:TSLA` → `110001`, `xyz:NVDA` → `110002`, `xyz:GOLD` → `110003`, `xyz:SKHX` → `110022`, `xyz:SMSN` → `110034`, `xyz:SP500` → `110052`, `xyz:ANT` → `110138`, `xyz:VXX` → `110158`.

*(Native perps occupy `0..9999`; spot assets occupy `10000..109999`; HIP-3 perps start at `110000`.)*

### 1.3 Live `metaAndAssetCtxs(dex="xyz")` Counts & Snapshot Metrics
- **Total contracts**: `159` (**`140` active**, **`19` delisted**)
- **24h Volume (all `xyz`)**: **`$2,393,215,008.22`** | **Total OI**: **`$4,215,119,410.09`**
- **`growthMode: "enabled"`**: **`148 / 159`** (**`134` active** + `14` delisted).
  - **`11` non-Growth-Mode**:
    - **6 active**: `xyz:GOLD` (110003), `xyz:MSTR` (110017), `xyz:PURRDAT` (110060), `xyz:STRC` (110093), `xyz:BMNR` (110118), `xyz:WULF` (110150).
    - **5 delisted**: `xyz:YMTC` (110117), `xyz:INNOLIGHT` (110130), `xyz:CATL` (110132), `xyz:DEEPSEEK` (110154), `xyz:OPENAI` (110156).
- **`deployerFeeScale`**: `"1.0"` on all **`159 / 159`** assets.
- **`onlyIsolated: true`**: **`137 / 159`** (`128` `marginMode: "noCross"` [118 active, 10 delisted]; `9` `marginMode: "strictIsolated"` [**all 9 delisted**: `URANIUM`, `ALUMINIUM`, `VIX`, `VOL`, `H100`, `IBOV`, `YMTC`, `DEEPSEEK`, `OPENAI`]).
- **Cross-capable (`onlyIsolated` absent)**: **`22 / 159`** (all active): `XYZ100`, `TSLA`, `NVDA`, `GOLD`, `INTC`, `META`, `AAPL`, `MSFT`, `GOOGL`, `AMZN`, `MU`, `SNDK`, `CRCL`, `SKHX`, `SILVER`, `CL`, `BRENTOIL`, `SP500`, `DRAM`, `SPCX`, `SKHY`, `ANT`.
- **Funding parameters** (from `perpDexs[1]`):
  - `assetToFundingMultiplier`: `0.5` for 153 listed assets (`0.005` for `xyz:OURA`, delisted).
  - `assetToFundingInterestRate`: `0.0` for FX (`xyz:EUR`, `xyz:GBP`, `xyz:JPY`, `xyz:KRW`).

### 1.4 Exact HIP-3 Base Fee Formula (Tier 0)
Live native base fees from `POST /info {"type":"userFees","user":"0x000...000"}`: `cross = 0.00045` (**4.5 bps taker**), `add = 0.00015` (**1.5 bps maker**).

From Hyperliquid HIP-3 docs, for `deployerFeeScale = s`:
```text
scaleFactor    = (s < 1.0) ? (s + 1.0) : (s * 2.0)
deployerShare  = (s < 1.0) ? (s / (1.0 + s)) : 0.5
growthModeMult = (growthMode === "enabled") ? 0.1 : 1.0

effectiveTakerBps = nativeTakerBps * scaleFactor * growthModeMult
effectiveMakerBps = nativeMakerBps * scaleFactor * growthModeMult
```

With live `s = 1.0` across all 159 `xyz` markets (`scaleFactor = 2.0`, `deployerShare = 50%` Hyperliquid / `50%` trade.xyz):

| Market Mode | Count | Base Taker Fee | Base Maker Fee | AfterBell v3 Builder Fee (Personal Track) |
|---|---|---|---|---|
| **Growth Mode (`enabled`)** | **148 / 159** (`134` active) | **0.9 bps (`0.009%`)** | **0.3 bps (`0.003%`)** | **`+0.0 bps` maker (`Alo`) / `+2.0 bps` taker (`f=20`) after `$5k`** |
| **Standard (Growth Mode off)** | **11 / 159** (`6` active) | **9.0 bps (`0.09%`)** | **3.0 bps (`0.03%`)** | **`+0.0 bps` maker (`Alo`) / `+2.0 bps` taker (`f=20`) after `$5k`** |

> **v3 Dual-Track Honest Fee Schedule**:
> - **Personal Self-Use Track**:
>   - **Maker (`Alo` Post-Only)**: **`0.0 bps` forever** (`builder` field omitted / `f=0` guaranteed on-chain).
>   - **Taker / Crossing (`Market`, `Ioc`, `Gtc`)**: **`0.0 bps` on first `$5,000` cumulative volume per user wallet**, **`2.0 bps` (`f=20`, `0.02%`)** thereafter. `ApproveBuilderFee` `maxFeeRate`: **`"0.02%"`**.
>   - **Honest `Gtc` disclosure**: `Gtc` limit orders may cross the book and execute as taker; only `Alo` (Post-Only) guarantees `0.0 bps` maker on-chain.
> - **KOL Signal Direct Track (`?ref=<kol>&bps=<2..6>`)**:
>   - User explicitly signs `ApproveBuilderFee` at **`2–6 bps` (`"0.02%"`–`"0.06%"`, `f = bps * 10`)** and binds **their own** webhook URL to **their own** TradingView Alert (**zero 1-to-N server fan-out!**). `Alo` orders continue to omit `builder` (`0.0 bps`).
>   - **Revenue Share**: net collected builder fees split **`60% KOL / 40% AfterBell`** (reconciled strictly from public `builder_fills` CSV).
> - **Separate Base Fee Disclosure**: Hyperliquid native & HIP-3 deployer base fees are charged directly by Hyperliquid and are **always displayed separately**. User VIP/staking/referral discounts reduce the base fee component on-chain.
> Note: Under Growth Mode, maker rebates, tier volume contribution, and rate-limit credits are also scaled by `0.1×` (≥90% reduction).

### 1.5 Tick & Lot Size Precision Rules
- **Size (`s`)**: round to asset's `szDecimals` (from `meta.universe[i].szDecimals`).
- **Price (`p`)**: max **5 significant figures** (integers are always allowed regardless of sig figs) AND max **`6 - szDecimals`** decimal places for perps (`8 - szDecimals` for spot).
- **Wire string (`float_to_wire`)**: strip trailing zeros, no scientific notation, `-0` → `"0"`, round to ≤8 decimals (`abs(float(rounded) - x) < 1e-12`).

---

## 2. EIP-712 `ApproveBuilderFee` Signing Spec (User-Signed Action)

Verified byte-for-byte against `hyperliquid-python-sdk/hyperliquid/utils/signing.py` and `@nktkas/hyperliquid/src/api/exchange/_methods/approveBuilderFee.ts`.

### 2.1 EIP-712 Typed Data Payload
```json
{
  "domain": {
    "name": "HyperliquidSignTransaction",
    "version": "1",
    "chainId": 42161,
    "verifyingContract": "0x0000000000000000000000000000000000000000"
  },
  "types": {
    "EIP712Domain": [
      { "name": "name", "type": "string" },
      { "name": "version", "type": "string" },
      { "name": "chainId", "type": "uint256" },
      { "name": "verifyingContract", "type": "address" }
    ],
    "HyperliquidTransaction:ApproveBuilderFee": [
      { "name": "hyperliquidChain", "type": "string" },
      { "name": "maxFeeRate", "type": "string" },
      { "name": "builder", "type": "address" },
      { "name": "nonce", "type": "uint64" }
    ]
  },
  "primaryType": "HyperliquidTransaction:ApproveBuilderFee",
  "message": {
    "hyperliquidChain": "Mainnet",
    "maxFeeRate": "0.02%",
    "builder": "0x<40-char-lowercase-hex>",
    "nonce": 1798035753000
  }
}
```

### 2.2 Critical Requirements & Gotchas
1. **Exact field order**: `hyperliquidChain` → `maxFeeRate` → `builder` → `nonce` (EIP-712 type hash depends on exact order!).
2. **`signatureChainId` vs `domain.chainId`**:
   - `action.signatureChainId` is a **lowercase hex string** (e.g. `"0xa4b1"` for Arbitrum One `42161`; Python SDK defaults to `"0x66eee"` Arbitrum Sepolia `421614` because Hyperliquid accepts any EVM chain ID for signing).
   - `domain.chainId` MUST equal the **integer** `parseInt(action.signatureChainId, 16)`.
   - **Browser wallet gotcha (MetaMask/Rabby)**: Browser wallets reject `eth_signTypedData_v4` if `domain.chainId` does not match the wallet's currently active chain! Follow `@nktkas/hyperliquid`: read the wallet's active `eth_chainId` (e.g. `"0xa4b1"`, `"0x1"`, etc.) and use that exact hex string for `signatureChainId` and its integer for `domain.chainId`.
3. **`maxFeeRate` percentage format**: string ending in `%`. Personal self-use: **`"0.02%"`** (`2.0 bps`, `f: 20`). KOL Signal Direct (`?ref=<kol>&bps=<2..6>`): **`"0.02%"`–`"0.06%"`** (`2–6 bps`, `f: 20..60`). Hard protocol ceilings: `"0.1%"` (perps, `f <= 100`), `"1%"` (spot, `f <= 1000`).
4. **`builder` address**: MUST be **lowercase** `0x...` (`42` chars). Never sign with zero (`0x0000...`) or placeholder addresses (`0xdead...`, `0x1111...`, `0x1234...`).
5. **Main wallet only**: Agent/API wallets CANNOT execute `approveBuilderFee` (rejected by Hyperliquid L1).
6. **Outer POST body** to `POST https://api.hyperliquid.xyz/exchange`:
```json
{
  "action": {
    "type": "approveBuilderFee",
    "signatureChainId": "0xa4b1",
    "hyperliquidChain": "Mainnet",
    "maxFeeRate": "0.02%",
    "builder": "0x<lowercase>",
    "nonce": 1798035753000
  },
  "nonce": 1798035753000,
  "signature": { "r": "0x...", "s": "0x...", "v": 27 }
}
```
   - Outer `nonce` MUST match `action.nonce` (timestamp in ms). Omit or set `vaultAddress: null`, `expiresAfter: null`.

---

## 3. Order `builder` Object & L1 Action Signing (Msgpack + Phantom Agent)

Verified byte-for-byte against `hyperliquid-python-sdk` (`signing.py`, `exchange.py`) and `@nktkas/hyperliquid` (`_l1.ts`, `order.ts`, `updateLeverage.ts`).

### 3.1 Order `builder` Object
```json
"builder": { "b": "0x<40-char-lowercase-hex>", "f": 20 }
```
- `b`: builder address (**strictly lowercase**).
- `f`: **integer tenths of a basis point** (decibps):
  - `1` = `0.1 bps` = `0.001%`
  - `20` = `2.0 bps` = `0.02%` (AfterBell personal taker / crossing orders `Market`/`Ioc`/`Gtc` after `$5,000` cumulative volume)
  - `20..60` = `2.0–6.0 bps` = `0.02%–0.06%` (AfterBell KOL Signal Direct `?ref=<kol>&bps=<2..6>`, `f = bps * 10`, split `60% KOL / 40% AfterBell`)
  - `0` = **OMIT the `builder` key completely** (AfterBell `Alo` Post-Only maker orders forever, AND personal orders under `$5,000` cumulative volume; do NOT send `{"b": ..., "f": 0}` and do NOT attach `0x0000...` when `pending_activation`!).
  - Hard protocol max: `100` (`0.1%`) perps, `1000` (`1.0%`) spot.

### 3.2 CRITICAL: Exact Msgpack Key Ordering (INSERTION ORDER, NOT ALPHABETICAL!)
> **PROTOCOL GOTCHA**: Hyperliquid hashes raw MessagePack bytes serialized in Rust struct / Python dict **insertion order**. Alphabetical sorting **breaks every signature** with `User or API Wallet does not exist`!

1. **`order` action** (`type: "order"`):
   - Top-level keys in exact order: **`type` → `orders` → `grouping` → `builder`** *(omit `builder` if absent/0)*.
   - Each element of `orders[]`: **`a` → `b` → `p` → `s` → `r` → `t` → `c`** *(omit `c` if no `cloid`)*.
     - `a`: integer HIP-3 `assetId` (e.g. `110022` for `xyz:SKHX`)
     - `b`: boolean (`true` buy/long, `false` sell/short)
     - `p`: price decimal string (`float_to_wire`)
     - `s`: size decimal string (`float_to_wire`)
     - `r`: boolean `reduceOnly`
     - `t`: either `{"limit": {"tif": "Gtc" | "Ioc" | "Alo" | "FrontendMarket"}}` OR `{"trigger": {"isMarket": bool, "triggerPx": str, "tpsl": "tp" | "sl"}}` *(exact trigger key order: `isMarket` → `triggerPx` → `tpsl`!)*
     - `c` (optional): `cloid` 32-hex string (`0x` + 32 hex)
   - `grouping`: `"na"` | `"normalTpsl"` | `"positionTpsl"` | `{"p": int}`.
   - `builder` (optional): **`b` → `f`**.

2. **`updateLeverage` action** (`type: "updateLeverage"`):
   - Exact key order: **`type` → `asset` → `isCross` → `leverage`**.
     - `asset`: integer HIP-3 `assetId` (`110000 + index`)
     - `isCross`: boolean (`false` to lock Isolated!)
     - `leverage`: integer `>= 1` (and `<= maxLeverage`)

3. **JavaScript Msgpack Integer Gotcha**:
   - Values outside signed int32 (`< -0x80000000` or `>= 0x100000000`) MUST be encoded as `BigInt` / int64, never float64 (matching `@nktkas/hyperliquid/src/signing/_l1.ts`). Also strip `undefined` properties before encoding.

### 3.3 L1 `actionHash` & Phantom Agent EIP-712 Signing
```text
data = msgpack_encode(action)
     || uint64_be(nonce)
     || (vaultAddress == null ? 0x00 : 0x01 || bytes20(vaultAddress))
     || (expiresAfter == null ? empty : 0x00 || uint64_be(expiresAfter))

actionHash   = keccak256(data)                       // 32 bytes
phantomAgent = {
  source: isMainnet ? "a" : "b",                     // "a" = Mainnet, "b" = Testnet
  connectionId: "0x" + hex(actionHash)               // bytes32
}
```

EIP-712 payload signed by wallet (or approved agent wallet):
```json
{
  "domain": {
    "name": "Exchange",
    "version": "1",
    "chainId": 1337,
    "verifyingContract": "0x0000000000000000000000000000000000000000"
  },
  "types": {
    "EIP712Domain": [
      { "name": "name", "type": "string" },
      { "name": "version", "type": "string" },
      { "name": "chainId", "type": "uint256" },
      { "name": "verifyingContract", "type": "address" }
    ],
    "Agent": [
      { "name": "source", "type": "string" },
      { "name": "connectionId", "type": "bytes32" }
    ]
  },
  "primaryType": "Agent",
  "message": { "source": "a", "connectionId": "0x<64-hex>" }
}
```
Note: `chainId: 1337` is fixed for L1 Exchange actions regardless of the wallet's connected chain (note some wallets allow signing `chainId: 1337` only via `eth_signTypedData_v4` or require chain awareness; Hyperliquid L1 validators recover strictly against `chainId: 1337`).

---

## 4. Verification Endpoints: `referral`, `maxBuilderFee` & `builder_fills` CSV.lz4

### 4.1 `referral` Info Endpoint
`POST https://api.hyperliquid.xyz/info` `{"type":"referral","user":"0x..."}`

Verified live response schema (tested against HyperDash `0xe966a12bf7b93838096e4519a684519ab22df618` and Phantom `0xb84168cf3be63c6b8dad05ff5d755e97432ff80b`):
```json
{
  "referredBy": null | { "referrer": "0x...", "code": "CODE" },
  "cumVlm": "149421.83",
  "unclaimedRewards": "37086.56722191",
  "claimedRewards": "2779381.4868759499",
  "builderRewards": "2593215.2724528802",
  "referrerState": {
    "stage": "ready" | "needToTrade" | "needToCreateCode",
    "data": {
      "code": "HYPURRDASH",
      "nReferrals": 7860,
      "referralStates": [
        {
          "cumVlm": "792775582.96...",
          "cumRewardedFeesSinceReferred": "263843.08...",
          "cumFeesRewardedToReferrer": "26384.22...",
          "timeJoined": 1754834789326,
          "user": "0x...",
          "tokenToState": [[0, { "cumVlm": "...", "cumRewardedFeesSinceReferred": "...", "cumFeesRewardedToReferrer": "..." }]]
        }
      ]
    }
  },
  "rewardHistory": [],
  "tokenToState": []
}
```
All monetary values are decimal strings denominated in **USDC** (USD).

### 4.2 `maxBuilderFee` Info Endpoint
`POST https://api.hyperliquid.xyz/info` `{"type":"maxBuilderFee","user":"0x...","builder":"0x..."}`
- Returns a **bare JSON integer** in **tenths of a basis point** (`0` = not approved; `20` = `"0.02%"` = `2.0 bps`; `40` = `"0.04%"` = `4.0 bps`; `100` = `"0.1%"`).

### 4.3 `stats-data.hyperliquid.xyz` Daily `builder_fills` CSV.lz4
URL (always use HTTP **`GET`**):
```text
https://stats-data.hyperliquid.xyz/Mainnet/builder_fills/{builder_lower}/{YYYYMMDD}.csv.lz4
```
Verified live on `HyperDash` (`20261220.csv.lz4` = `517,303 B` compressed → `2,837,022 B` / `17,573` fills, incl. **`1,477` HIP-3 `xyz:*` fills**) and `Phantom` (`1,942,852 B`):
- **STRICT CASE SENSITIVITY**: Uppercase `0xE966...` returned **HTTP `403 AccessDenied`** XML; lowercase `0xe966...` returned **HTTP `200 OK`**.
- **Missing dates / zero fills**: returns HTTP **`403 AccessDenied`** XML (treat honestly as 0 published fills for that UTC date).
- **Compression**: Standard **LZ4 Frame format** (magic `04 22 4D 18`, header flags `0x64 0x70`). Note: macOS hosts without `lz4` CLI or Python `lz4` package can decode frames using pure-stdlib Python block decompression.
- **Exact 14 CSV columns** (verified verbatim from header line):
  ```text
  time,user,coin,side,px,sz,crossed,special_trade_type,tif,is_trigger,counterparty,closed_pnl,twap_id,builder_fee
  ```
- **CRITICAL GOTCHAS**:
  1. Fee column is **`builder_fee`** (snake_case, NOT `builderFee`).
  2. **`builder_fee` unit is USD/USDC directly** (e.g. live row: `xyz:INTC`, `px=58.399`, `sz=14.08`, notional `$822.2579`, `builder_fee=0.411128` → `0.411128 / 822.2579 × 1e4 = 5.0000 bps`).
  3. **NO `tid`, `oid`, or `hash` columns exist** in this CSV export (those exist only on `/info` `userFills`). Deduplicate/audit rows by `(time, user, coin, side, px, sz, counterparty, twap_id, builder_fee)` and exclude self-fills (`user == builder` or `counterparty == builder`).

---

## 5. 2026-12-23..2027-01-05 Exchange Holiday & Session Schedule (UTC & Local TZ)

Standard winter DST offsets active throughout this window: **ET = UTC−5**, **CT = UTC−6**, **GMT = UTC+0**, **CET = UTC+1**, **IST = UTC+5:30**, **HKT / CST(CN/TW) = UTC+8**, **JST / KST = UTC+9**.

> **Hyperliquid `dex=xyz` operates 24/7**, including weekends and holidays. Whenever the underlying reference exchange is closed, the oracle enters internal/bounded pricing (reduced external feed updates) until external markets reopen — creating **reopen gap & funding drift risk**.

### 5.1 Regular Weekday Sessions (When Open)
| Schedule Group | Exchange(s) | Local TZ | Regular Session (Local) | Regular Session (UTC) | `xyz` Active Count |
|---|---|---|---|---|---|
| `US_EQUITY` / `US_EQUITY_INDEX` | NYSE, NASDAQ, NYSE Arca, Cboe BZX | `America/New_York` (EST) | 09:30–16:00 *(ext 04:00–20:00)* | 14:30–21:00 UTC *(ext 09:00–01:00)* | `106` |
| `CME_EQUITY` | CME Globex Equity (`SP500`) | `America/Chicago` (CST) | Sun 17:00 – Fri 16:00 *(brk 16:00–17:00)* | Sun 23:00 – Fri 22:00 UTC *(brk 22:00–23:00)* | `1` |
| `CME_ENERGY` / `CME_METALS` / `CME_FX` | NYMEX, COMEX, CME FX, ICE Brent | `America/Chicago` (CST) | Sun 17:00 – Fri 16:00 *(brk 16:00–17:00)* | Sun 23:00 – Fri 22:00 UTC *(brk 22:00–23:00)* | `12` (`4`/`5`/`3`) |
| `LSE` | London Stock Exchange *(ref)* | `Europe/London` (GMT) | 08:00–16:30 | 08:00–16:30 UTC | `0` *(EU exposure ETFs/FX)* |
| `EURONEXT` | Euronext Paris/AMS/BRU/LIS *(ref)* | `Europe/Paris` (CET) | 09:00–17:30 | 08:00–16:30 UTC | `0` *(`ASML` quotes on Nasdaq)* |
| `HKEX` | Hong Kong Exchange (`MINIMAX`, `ZHIPU`, `SHEIN`, `TENCENT`) | `Asia/Hong_Kong` (HKT) | 09:30–12:00, 13:00–16:00 | 01:30–04:00, 05:00–08:00 UTC | `4` |
| `KRX` | Korea Exchange (`SKHX`, `SMSN`, `HYUNDAI`, `KR200`) | `Asia/Seoul` (KST) | 09:00–15:30 | 00:00–06:30 UTC | `4` |
| `TSE` | Tokyo Stock Exchange (`JP225`, `SOFTBANK`, `KIOXIA`, `IBIDEN`, `ADVANTEST`) | `Asia/Tokyo` (JST) | 09:00–11:30, 12:30–15:30 *(Nov 2024 close)* | 00:00–02:30, 03:30–06:30 UTC | `5` |
| `TWSE` | Taiwan Stock Exchange *(ref for `TSM`/`UMC` ADRs)* | `Asia/Taipei` (CST) | 09:00–13:30 | 01:00–05:30 UTC | `0` *(ADRs on NYSE)* |
| `SSE_SZSE` | Shanghai / STAR Market (`GIGADEV`, `CXMT`, `UNITREE`, `CAMBRICON`, `AMEC`) | `Asia/Shanghai` (CST) | 09:30–11:30, 13:00–15:00 | 01:30–03:30, 05:00–07:00 UTC | `5` |
| `NSE` | National Stock Exchange of India (`NIFTY`, `RELIANCE`, `JIO`) | `Asia/Kolkata` (IST) | 09:15–15:30 | 03:45–10:00 UTC | `3` |

### 5.2 Key Holiday Dates: `2026-12-23` through `2027-01-05`
| Exchange / Group | Wed 12-23 | **Thu 12-24 (Xmas Eve)** | **Fri 12-25 (Xmas Day)** | Sat–Sun 12-26..27 | Mon 12-28 | Tue–Wed 12-29..30 | **Thu 12-31 (NYE)** | **Fri 01-01 (New Year)** | Sat–Sun 01-02..03 | Mon–Tue 01-04..05 |
|---|---|---|---|---|---|---|---|---|---|---|
| **NYSE / NASDAQ** | Normal | **Early 13:00 ET (18:00 UTC)** *(late 17:00 ET / 22:00 UTC)* | **CLOSED** | Closed | Normal | Normal | Normal *(16:00 ET / 21:00 UTC)* | **CLOSED** | Closed | Normal |
| **CME Equity** | Normal | **Early 12:15 CT (18:15 UTC)** *(no eve)* | **CLOSED** | Closed *(Sun open **23:00 UTC**)* | Normal | Normal | Normal *(16:00 CT / 22:00 UTC)* | **CLOSED** | Closed *(Sun open **23:00 UTC**)* | Normal |
| **CME Energy / Metals / FX** | Normal | **Early 12:45 CT (18:45 UTC)** *(no eve)* | **CLOSED** | Closed *(Sun open **23:00 UTC**)* | Normal | Normal | Normal *(16:00 CT / 22:00 UTC)* | **CLOSED** | Closed *(Sun open **23:00 UTC**)* | Normal |
| **LSE** | Normal | **Early 12:30 GMT (12:30 UTC)** | **CLOSED** | Closed | **CLOSED** *(Boxing Day sub)* | Normal | **Early 12:30 GMT (12:30 UTC)** | **CLOSED** | Closed | Normal |
| **Euronext** | Normal | **Early 14:05 CET (13:05 UTC)** *(no TAH)* | **CLOSED** | Closed | Normal | Normal | **Early 14:05 CET (13:05 UTC)** *(no TAH)* | **CLOSED** | Closed | Normal |
| **HKEX** | Normal | **Half-day 12:00 HKT (04:00 UTC)** *(auction 12:10 / 04:10 UTC)* | **CLOSED** | Closed | Normal | Normal | **Half-day 12:00 HKT (04:00 UTC)** *(auction 12:10 / 04:10 UTC)* | **CLOSED** | Closed | Normal |
| **KRX** | Normal | Normal | **CLOSED** | Closed | Normal | Normal | **CLOSED** *(Year-end holiday)* | **CLOSED** | Closed | Normal |
| **TSE (JPX)** | Normal | Normal | **Normal** *(not a JP holiday)* | Closed | Normal | Normal | **CLOSED** | **CLOSED** | **CLOSED** *(Jan 2–3 JPX hol)* | Normal *(Jan 4)* |
| **TWSE** | Normal | Normal | **CLOSED** *(Constitution Day)* | Closed | Normal | Normal | Normal | **CLOSED** | Closed | Normal |
| **SSE / STAR** | Normal | Normal | **Normal** | Closed | Normal | Normal | Normal | **CLOSED** | Closed | Normal |
| **NSE (India)** | Normal | Normal | **CLOSED** | Closed | Normal | Normal | Normal | **Normal** *(not NSE holiday)* | Closed | Normal |

*Note on weekends*: **Christmas Day (`2026-12-25`)** combines with **Sat–Sun `12-26..27`**, creating a **~72–77h continuous internal/frozen oracle window** for US/KRX/HKEX/CME assets (`CME` reopens **Sun `2026-12-27 23:00 UTC`**; `NYSE/NASDAQ` resumes **Mon `2026-12-28 14:30 UTC`**, ext `09:00 UTC`; `KRX` resumes **Mon `2026-12-28 00:00 UTC`**). A second **~72h freeze** occurs **`2027-01-01..03`**.

*See [`xyz_ticker_map.json`](./xyz_ticker_map.json) for all 159 tickers mapped to `{region, exposureRegion, exchange, assetClass, hlCategory, scheduleGroup, underlyingRef, dualListingRef, fxConvertedOracle}` (19 delisted contracts retained with `isDelisted: true`).*

---

## 6. Builder Account Eligibility Prerequisites

1. **Minimum Perps Balance**: Builder address MUST hold **`>= 100 USDC`** in perpetuals account value (`clearinghouseState.marginSummary.accountValue >= 100`).
2. **Account Abstraction Mode**: Builder address MUST use **Standard (manual)** mode — `POST /info {"type":"userAbstraction","user":"0x..."}` returns either **`"default"`** or **`"disabled"`** (both denote Manual/Standard mode per official Hyperliquid docs; verified live on HyperDash → `"default"` and AfterBell's Builder `0x8c0734ece873c40c545bda3de6ca2f4eff5124fa` → `"disabled"`). Do NOT put the Builder fee-collecting address into `"unifiedAccount"` or `"portfolioMargin"` mode; **end users** trading via the frontend MAY use Unified / Portfolio Margin accounts seamlessly.
3. **User Active Builder Approval Limit**: max **10** active builder approvals per user wallet.
4. **Hard Fee Caps**: `0.1%` (`10.0 bps`, `f <= 100`) perps; `1.0%` (`100.0 bps`, `f <= 1000`) spot.
5. **Active vs `pending_activation` Gate**: Until a real, funded (`>= 100 USDC` Perps value), Manual/Standard-mode (`"default"` or `"disabled"`) Builder `0x...` address is configured in Worker env `BUILDER_ADDRESS`, `/api/audit` MUST report `builderStatus: "pending_activation"` and the UI MUST disable live `ApproveBuilderFee` / builder-tagged orders (preview `0 bps`, zero placeholder addresses).
   - **AfterBell Live Mainnet Builder** (verified `2026-12-23T17:26Z`): `0x8c0734ece873c40c545bda3de6ca2f4eff5124fa` — `accountValue = 105.28 USDC` (`withdrawable = 105.28`, `0` open positions), `userAbstraction = "disabled"` (Manual/Standard mode), baseline `builderRewards = "0.0"`.

---

## 7. Compliance Geo-Fence Policy (HTTP 451)

Enforced at the **very top** of Cloudflare Worker `fetch()` before EVERY route (including `/`, `/api/*`, `/verify_afterbell.py`):

- **Trusted source ONLY**: `request.cf?.country` and `request.cf?.regionCode` (fallback `request.cf?.region`).
- **Strictly IGNORE** all spoofable headers/params: `CF-IPCountry`, `X-Country`, `X-Forwarded-For`, `X-Real-IP`, `True-Client-IP`, `?country=`, cookies.
- **Blocked Response**: HTTP **`451 Unavailable For Legal Reasons`**, `X-AfterBell-Geo-Status: BLOCKED-451`, `X-AfterBell-Geo-Reason: <CODE_ONLY>`, `Cache-Control: no-store`.
- **Allowed 200 Responses**: **`Cache-Control: private, max-age=...`** (NEVER `public` on geo-fenced responses, preventing shared proxies from serving APAC/EU 200s to blocked regions).

| Jurisdiction | ISO Code(s) | Status | Legal / Regulatory Note |
|---|---|---|---|
| United States | `US` (all states/territories) | **BLOCKED (451)** | `US_RESTRICTED` — retail perpetual derivatives restriction |
| Canada — Ontario | `CA` + `regionCode: "ON"` | **BLOCKED (451)** | `CA_ON_RESTRICTED` — OSC restriction *(other provinces e.g. `BC`, `QC` allowed)* |
| Cuba | `CU` | **BLOCKED (451)** | OFAC comprehensive embargo (CACR) |
| Iran | `IR` | **BLOCKED (451)** | OFAC comprehensive embargo (ITSR) |
| North Korea (DPRK) | `KP` | **BLOCKED (451)** | OFAC comprehensive embargo (NKSR) |
| Syria | `SY` | **BLOCKED (451)** | Retained conservatively *(note: US EO 14312 effective 2025-07-01 revoked the comprehensive Syria embargo in favor of targeted PAARSS; block remains active until legal review)* |
| Russia | `RU` | **BLOCKED (451)** | Retained conservatively (extensive OFAC sectoral/targeted sanctions, EO 14024) |
| Belarus | `BY` | **BLOCKED (451)** | Retained conservatively (extensive OFAC targeted sanctions) |
| Ukraine — Occupied Regions | `UA` + `43` (Crimea), `40` (Sevastopol), `14` (Donetsk), `09` (Luhansk) *(normalize `UA-43` → `43`)* | **BLOCKED (451)** | OFAC regional embargo *(non-occupied `UA` e.g. Kyiv allowed; optional strict mode may also block `23` Zaporizhzhia / `65` Kherson)* |

---

## 8. v3 TradingView Webhook Engine, `ApproveAgent` & Risk Guards

### 8.1 `ApproveAgent` EIP-712 Spec & `extraAgents` Verification
Verified against `hyperliquid-python-sdk` (`signing.py`) and official Hyperliquid docs (user-signed action; **cannot withdraw or transfer funds**):

- **Domain**: `{ name: "HyperliquidSignTransaction", version: "1", chainId: parseInt(signatureChainId, 16), verifyingContract: "0x0000000000000000000000000000000000000000" }` (use connected wallet's active chain hex for `signatureChainId`).
- **`primaryType`**: `"HyperliquidTransaction:ApproveAgent"`
- **Exact field order**:
  1. `{ name: "hyperliquidChain", type: "string" }` (`"Mainnet"` | `"Testnet"`)
  2. `{ name: "agentAddress", type: "address" }` (strictly lowercase `0x...`)
  3. `{ name: "agentName", type: "string" }` (format: `"afterbell valid_until <unix_ms>"`, max **180 days**; up to 3 named agents per main account)
  4. `{ name: "nonce", type: "uint64" }` (matches outer POST `nonce`)
- **Cryptographic Main-Wallet Key Rejection (`extraAgents`)**:
  - Whenever a user registers an Agent Private Key for webhook execution, query `POST /info {"type":"extraAgents","user": mainWallet}`.
  - Returns `[{"name": "...", "address": "0x...", "validUntil": <ms>}, ...]`.
  - **MANDATORY**: reject unless **`derivedAddress !== mainWallet.toLowerCase()`** AND `derivedAddress` appears in `extraAgents` with `validUntil > Date.now()`.
- **Storage Security**:
  - Encrypt Agent Private Key in D1 using **`AES-256-GCM`** with Worker secret **`AGENT_KEY_ENC_MASTER`** (32-byte random base64; NEVER print/log/commit) and a fresh random **12-byte IV** per webhook.
  - Store webhook bearer token **only as SHA-256 `token_hash`** (NEVER plaintext token in D1).

### 8.2 TradingView Official Webhook Transport & Geo-Fence Split
- **Official TradingView IPv4 Source Allowlist** (AWS `us-west-2`):
  `52.89.214.238`, `34.212.75.30`, `54.218.53.128`, `52.32.178.7`
- **Hard Transport Rules**: IPv4 only, ports **80** / **443** only, **`3 seconds` hard timeout** (return HTTP response `<3s`). Paid TV plan + 2FA required.
- **Geo-Fence Split**:
  - All user-facing & management routes (`/`, `/api/geo`, `/api/markets*`, `/api/webhooks`, `/api/webhooks/revoke`, `/api/webhooks/test`, `/api/audit`, `/api/kol/*`, `/verify_afterbell.py`) remain **100% HTTP 451** for `US`, `CA-ON`, and OFAC jurisdictions.
  - Server-to-server **`POST /api/webhook/:token`** skips geo-blocking (because TradingView fires from US AWS `us-west-2`), authenticates strictly via SHA-256 `token_hash` (**HTTP `404`** on unknown/revoked), and enforces the official 4-IP allowlist when `strict_tv_ips = 1`.

### 8.3 Alert JSON Payload Schema & 5 Mandatory Risk Guards
Expected webhook JSON body (sent by **each user's own** TradingView Alert — zero 1-to-N server fan-out):
```json
{
  "coin": "xyz:NVDA",
  "side": "buy",
  "sizeUsd": 250,
  "orderType": "Alo",
  "reduceOnly": false,
  "price": 134.5,
  "slippageBps": 50
}
```
Mandatory pre-trade guard rejection codes (evaluated identically in `/api/webhooks/test` dry-run and live `/api/webhook/:token`):
1. `BLOCKED_ORACLE_FREEZE` — target `scheduleGroup` is in holiday/weekend internal-pricing freeze (unless `reduceOnly: true` allowed by user setting).
2. `BLOCKED_REDUCE_ONLY` — webhook configured reduce-only, non-reduce-only order rejected.
3. `BLOCKED_CAP` — order notional exceeds `max_notional_usd`.
4. `BLOCKED_WHITELIST` — `coin` not present in webhook's configured whitelist.
5. `BLOCKED_RATE` — webhook exceeded `max_orders_per_hour`.

### 8.4 TradingView Community Scripts House Rules
For all public PineScript **`// @version=6`** open-source scripts (`tradingview-hyperliquid-webhook/pinescript/*.pine`):
- **NO** promotional URLs, referral links, Discord/Telegram invites, or bot/SaaS solicitation inside PineScript code, comments, or published descriptions.
- Keep scripts 100% pure educational open-source logic emitting generic JSON `alert()` payloads.

### 8.5 v3 7-Day Hard Stop-Loss (Decision Gate)
- **Deadline**: **`2026-12-30T18:30:00Z`**
- **Pass Criteria**: **`>= 10` external wallets** with on-chain `maxBuilderFee > 0` (`ApproveBuilderFee`) **AND** **`> $100` net collected builder fees** (verified independently via `verify_afterbell.py` + `builder_fills` CSV).
- **Domain Rule**: Stay on `$0` `https://afterbell.fastmesh.dev` until `> $0` net collected builder fees.
