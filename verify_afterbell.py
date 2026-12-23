#!/usr/bin/env python3
"""Independent, zero-dependency verification & audit script for AfterBell.

Reconciles AfterBell claims directly against Hyperliquid mainnet public APIs,
Hyperliquid S3 builder_fills archives, and the deployed AfterBell edge terminal.
Uses Python 3 standard library only (Python 3.9+); uses optional `lz4` Python
package or `lz4` CLI binary solely for decompressing `.csv.lz4` archives.

Exit codes:
  0  All required revenue, approval, balance, fill, and endpoint checks PASSED.
  1  One or more required verification checks FAILED (see GAP BREAKDOWN).
  2  Invalid CLI usage or runtime error preventing independent verification.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import re
import shutil
import struct
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
HL_BUILDER_FILLS_BASE = "https://stats-data.hyperliquid.xyz/Mainnet/builder_fills"
ETH_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

PLACEHOLDER_ADDRESSES = {
    "0x0000000000000000000000000000000000000000",
    "0x000000000000000000000000000000000000dead",
    "0xdead000000000000000042069420694206942069",
    "0x1111111111111111111111111111111111111111",
    "0x1234567890123456789012345678901234567890",
}

BLOCKED_COUNTRIES = {"US", "CU", "IR", "KP", "SY", "RU", "BY"}
USER_AGENT = "AfterBell-Independent-Verifier/1.0 (+stdlib)"


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    if value is None or value == "":
        return default
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return default


def is_valid_non_placeholder_address(addr: Optional[str]) -> bool:
    if not addr or not ETH_ADDR_RE.match(addr.strip()):
        return False
    return addr.strip().lower() not in PLACEHOLDER_ADDRESSES


def _decompress_lz4_block(src: bytes, dst_cap: int = 256 * 1024 * 1024) -> bytes:
    """Decompress a single raw LZ4 block (stdlib only)."""
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while i < n:
                b = src[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        if i + lit_len > n:
            raise ValueError("Truncated LZ4 literal sequence")
        out.extend(src[i : i + lit_len])
        i += lit_len
        if len(out) > dst_cap:
            raise ValueError("LZ4 block exceeds safety cap")
        if i >= n:
            break
        if i + 2 > n:
            raise ValueError("Truncated LZ4 match offset")
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise ValueError(f"Invalid LZ4 match offset: {offset}")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while i < n:
                b = src[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        # Copy byte-by-byte to support overlapping matches (offset < match_len).
        start = len(out) - offset
        for j in range(match_len):
            out.append(out[start + j])
        if len(out) > dst_cap:
            raise ValueError("LZ4 block exceeds safety cap")
    return bytes(out)


def decompress_lz4_frame_stdlib(raw: bytes) -> bytes:
    """Pure Python stdlib LZ4 Frame format decoder (magic 04 22 4D 18)."""
    if len(raw) < 7 or raw[:4] != b"\x04\x22\x4d\x18":
        raise ValueError("Not a valid LZ4 frame (missing magic 04 22 4D 18)")
    pos = 4
    flg = raw[pos]
    _bd = raw[pos + 1]
    pos += 2
    version = (flg >> 6) & 0x03
    if version != 1:
        raise ValueError(f"Unsupported LZ4 frame version: {version}")
    b_indep = bool((flg >> 5) & 1)
    b_checksum = bool((flg >> 4) & 1)
    c_size = bool((flg >> 3) & 1)
    c_checksum = bool((flg >> 2) & 1)
    dict_id = bool(flg & 1)
    if not b_indep:
        raise ValueError("Dependent LZ4 blocks require external lz4 binary")
    if c_size:
        pos += 8
    if dict_id:
        raise ValueError("LZ4 dictionary frames require external lz4 binary")
    pos += 1  # header checksum byte (HC)
    chunks: List[bytes] = []
    while pos + 4 <= len(raw):
        block_size = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        if block_size == 0:
            break
        is_uncompressed = bool(block_size & 0x80000000)
        size = block_size & 0x7FFFFFFF
        if pos + size > len(raw):
            raise ValueError("Truncated LZ4 frame block payload")
        payload = raw[pos : pos + size]
        pos += size
        if b_checksum:
            pos += 4
        if is_uncompressed:
            chunks.append(payload)
        else:
            chunks.append(_decompress_lz4_block(payload))
    if c_checksum and pos + 4 > len(raw):
        raise ValueError("Missing LZ4 frame content checksum")
    return b"".join(chunks)


def detect_lz4_backend() -> Dict[str, Any]:
    try:
        import lz4.frame  # type: ignore  # noqa: F401

        return {"available": True, "backend": "python:lz4.frame", "path": None}
    except ImportError:
        pass
    for binary in ("lz4", "unlz4"):
        found = shutil.which(binary)
        if not found:
            for candidate_dir in ("/opt/homebrew/bin", "/usr/local/bin"):
                cand = Path(candidate_dir) / binary
                if cand.is_file():
                    found = str(cand)
                    break
        if found:
            return {"available": True, "backend": f"cli:{binary}", "path": found}
    return {
        "available": True,
        "backend": "stdlib:lz4_frame",
        "path": None,
        "note": "Pure-stdlib independent-block LZ4 Frame decoder active (no external binary needed).",
    }


def decompress_lz4(raw: bytes, backend_info: Dict[str, Any]) -> bytes:
    backend = backend_info.get("backend", "none")
    if backend == "python:lz4.frame":
        import lz4.frame  # type: ignore

        return lz4.frame.decompress(raw)
    if backend.startswith("cli:") and backend_info.get("path"):
        binary = backend_info["path"]
        cmd = [binary, "-dc"] if backend == "cli:lz4" else [binary, "-c"]
        proc = subprocess.run(
            cmd,
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"{binary} failed (rc={proc.returncode}): "
                f"{proc.stderr.decode('utf-8', errors='replace')[:300]}"
            )
        return proc.stdout
    return decompress_lz4_frame_stdlib(raw)


def http_request(
    url: str,
    method: str = "GET",
    body: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    fetched_at = utc_now_iso()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return {
                "ok": True,
                "url": url,
                "method": method,
                "status": int(resp.status),
                "headers": resp_headers,
                "body": raw,
                "sha256": sha256_bytes(raw),
                "size_bytes": len(raw),
                "fetched_at_utc": fetched_at,
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        raw = exc.read() if exc.fp is not None else b""
        resp_headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        return {
            "ok": False,
            "url": url,
            "method": method,
            "status": int(exc.code),
            "headers": resp_headers,
            "body": raw,
            "sha256": sha256_bytes(raw),
            "size_bytes": len(raw),
            "fetched_at_utc": fetched_at,
            "error": f"HTTP {exc.code}: {exc.reason}",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "url": url,
            "method": method,
            "status": None,
            "headers": {},
            "body": b"",
            "sha256": sha256_bytes(b""),
            "size_bytes": 0,
            "fetched_at_utc": fetched_at,
            "error": f"{type(exc).__name__}: {exc}",
        }


def save_artifact(
    out_dir: Path,
    rel_path: str,
    data: bytes,
    manifest_entries: List[Dict[str, Any]],
    source_url: Optional[str] = None,
    http_status: Optional[int] = None,
    fetched_at_utc: Optional[str] = None,
    note: Optional[str] = None,
) -> Path:
    dest = out_dir / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    entry: Dict[str, Any] = {
        "path": rel_path,
        "sha256": sha256_bytes(data),
        "size_bytes": len(data),
        "recorded_at_utc": fetched_at_utc or utc_now_iso(),
    }
    if source_url is not None:
        entry["source_url"] = source_url
    if http_status is not None:
        entry["http_status"] = http_status
    if note is not None:
        entry["note"] = note
    manifest_entries.append(entry)
    return dest


def hl_info_post(
    payload: Dict[str, Any],
    out_dir: Path,
    rel_path: str,
    manifest_entries: List[Dict[str, Any]],
    timeout: int = 20,
) -> Tuple[Optional[Any], Dict[str, Any]]:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    resp = http_request(
        HL_INFO_URL,
        method="POST",
        body=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        timeout=timeout,
    )
    save_artifact(
        out_dir,
        rel_path,
        resp["body"],
        manifest_entries,
        source_url=HL_INFO_URL,
        http_status=resp["status"],
        fetched_at_utc=resp["fetched_at_utc"],
        note=f"POST {json.dumps(payload, sort_keys=True)}",
    )
    parsed: Optional[Any] = None
    if resp["body"]:
        try:
            parsed = json.loads(resp["body"].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = None
    return parsed, resp


def date_window_utc(days: int, end_date_str: Optional[str]) -> List[str]:
    if end_date_str:
        end_dt = dt.datetime.strptime(end_date_str, "%Y%m%d").date()
    else:
        end_dt = dt.datetime.now(dt.timezone.utc).date()
    return [
        (end_dt - dt.timedelta(days=offset)).strftime("%Y%m%d")
        for offset in range(days - 1, -1, -1)
    ]


def pick_col(row: Dict[str, str], candidates: Tuple[str, ...]) -> str:
    lower_map = {k.strip().lower(): (v.strip() if v is not None else "") for k, v in row.items() if k is not None}
    for key in candidates:
        lk = key.lower()
        if lk in lower_map and lower_map[lk] != "":
            return lower_map[lk]
    return ""


def parse_builder_fills_csv(
    csv_bytes: bytes,
    date_str: str,
    builder_lower: str,
) -> Dict[str, Any]:
    text = csv_bytes.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    columns = list(reader.fieldnames or [])
    rows: List[Dict[str, Any]] = []
    self_fills = 0
    invalid_rows = 0

    for idx, raw_row in enumerate(reader):
        user = pick_col(raw_row, ("user", "wallet", "address", "account")).lower()
        coin = pick_col(raw_row, ("coin", "symbol", "market"))
        px_str = pick_col(raw_row, ("px", "price"))
        sz_str = pick_col(raw_row, ("sz", "size"))
        fee_str = pick_col(
            raw_row,
            ("builderFee", "builder_fee", "builderFeeUsdc", "builder_fee_usdc"),
        )
        time_str = pick_col(raw_row, ("time", "timestamp", "ts"))
        tid = pick_col(raw_row, ("tid", "trade_id", "tradeId"))
        oid = pick_col(raw_row, ("oid", "order_id", "orderId"))
        tx_hash = pick_col(raw_row, ("hash", "tx_hash", "txHash"))
        side = pick_col(raw_row, ("side", "dir", "direction"))
        crossed = pick_col(raw_row, ("crossed", "is_taker", "taker"))
        special_trade_type = pick_col(raw_row, ("special_trade_type",))
        tif = pick_col(raw_row, ("tif",))
        is_trigger = pick_col(raw_row, ("is_trigger",))
        counterparty = pick_col(raw_row, ("counterparty",)).lower()
        twap_id = pick_col(raw_row, ("twap_id", "twapId"))
        closed_pnl = pick_col(raw_row, ("closedPnl", "closed_pnl", "pnl"))

        if not coin and not fee_str and not user:
            invalid_rows += 1
            continue

        px = safe_decimal(px_str)
        sz = safe_decimal(sz_str)
        fee = safe_decimal(fee_str)
        notional = abs(px * sz)
        is_self = bool(builder_lower) and (user == builder_lower or counterparty == builder_lower)
        if is_self:
            self_fills += 1

        row_fingerprint = sha256_bytes(
            "|".join(
                [time_str, user, coin, side, px_str, sz_str, counterparty, twap_id, fee_str]
            ).encode("utf-8")
        )[:24]

        rows.append(
            {
                "date": date_str,
                "row_index": idx,
                "row_fingerprint": row_fingerprint,
                "time": time_str,
                "user": user,
                "counterparty": counterparty,
                "coin": coin,
                "px": str(px),
                "sz": str(sz),
                "notional_usd_est": str(notional),
                "builder_fee": str(fee),
                "side": side,
                "crossed": crossed,
                "special_trade_type": special_trade_type,
                "tif": tif,
                "is_trigger": is_trigger,
                "twap_id": twap_id,
                "closed_pnl": closed_pnl,
                "tid": tid or None,
                "oid": oid or None,
                "hash": tx_hash or None,
                "is_builder_self": is_self,
            }
        )

    return {
        "date": date_str,
        "columns": columns,
        "row_count": len(rows),
        "self_fills_excluded": self_fills,
        "invalid_rows": invalid_rows,
        "rows": rows,
    }


def analyze_fills_and_wash_signals(
    all_rows: List[Dict[str, Any]],
    builder_lower: str,
) -> Dict[str, Any]:
    non_self_rows = [r for r in all_rows if not r["is_builder_self"]]
    self_rows = [r for r in all_rows if r["is_builder_self"]]

    # Wash-pair heuristics:
    # 1) Same non-empty tx_hash appearing with >=2 distinct users (if present).
    # 2) Same (coin, time, px, sz) matched across 2 distinct users (simultaneous mirror trade).
    # 3) Direct reciprocal counterparty pairs: (user=A, counterparty=B) AND (user=B, counterparty=A)
    #    where both sides appear in this builder's fills (potential coordinated self-match/wash).
    hash_to_rows: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    bucket_to_rows: Dict[Tuple[str, str, str, str], List[Dict[str, Any]]] = defaultdict(list)
    dir_pair_to_rows: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    wallet_volume: Dict[str, Decimal] = defaultdict(Decimal)

    for r in non_self_rows:
        if r["hash"]:
            hash_to_rows[r["hash"]].append(r)
        if r["time"] and r["coin"] and r["px"] and r["sz"]:
            bucket_to_rows[(r["coin"], r["time"], r["px"], r["sz"])].append(r)
        cp = r.get("counterparty") or ""
        if r["user"] and cp and r["user"] != cp:
            dir_pair_to_rows[(r["user"], cp)].append(r)
        if r["user"]:
            wallet_volume[r["user"]] += safe_decimal(r["notional_usd_est"])

    flagged_hashes: set[str] = set()
    flagged_pairs: Dict[Tuple[str, str], int] = defaultdict(int)
    flagged_row_keys: set[Tuple[str, int]] = set()

    for r in non_self_rows:
        cp = r.get("counterparty") or ""
        if r["user"] and cp and r["user"] == cp:
            flagged_row_keys.add((r["date"], r["row_index"]))
            flagged_pairs[(r["user"], cp)] += 1

    # Reciprocal counterparty wash check (A->B and B->A both using same builder code)
    seen_undirected: set[Tuple[str, str]] = set()
    for (u, cp), rows_ab in dir_pair_to_rows.items():
        if (cp, u) in dir_pair_to_rows:
            pair = (u, cp) if u < cp else (cp, u)
            if pair in seen_undirected:
                continue
            seen_undirected.add(pair)
            rows_ba = dir_pair_to_rows[(cp, u)]
            # Only flag if reciprocal pair shows repeated back-and-forth (>=2 rows each side)
            if len(rows_ab) >= 2 and len(rows_ba) >= 2:
                flagged_pairs[pair] += len(rows_ab) + len(rows_ba)
                for rr in rows_ab + rows_ba:
                    flagged_row_keys.add((rr["date"], rr["row_index"]))

    for tx_hash, group in hash_to_rows.items():
        users = sorted({r["user"] for r in group if r["user"]})
        if len(users) >= 2:
            flagged_hashes.add(tx_hash)
            for i in range(len(users)):
                for j in range(i + 1, len(users)):
                    flagged_pairs[(users[i], users[j])] += 1
            for r in group:
                flagged_row_keys.add((r["date"], r["row_index"]))

    for _, group in bucket_to_rows.items():
        users = sorted({r["user"] for r in group if r["user"]})
        if len(users) >= 2:
            sides = {r["side"].lower() for r in group if r["side"]}
            if len(sides) >= 2 or len(users) == 2:
                for i in range(len(users)):
                    for j in range(i + 1, len(users)):
                        flagged_pairs[(users[i], users[j])] += 1
                for r in group:
                    flagged_row_keys.add((r["date"], r["row_index"]))

    clean_rows = [
        r for r in non_self_rows if (r["date"], r["row_index"]) not in flagged_row_keys
    ]
    wash_flagged_rows = [
        r for r in non_self_rows if (r["date"], r["row_index"]) in flagged_row_keys
    ]

    gross_total_fee = sum((safe_decimal(r["builder_fee"]) for r in all_rows), Decimal("0"))
    gross_external_fee = sum((safe_decimal(r["builder_fee"]) for r in non_self_rows), Decimal("0"))
    net_clean_fee = sum((safe_decimal(r["builder_fee"]) for r in clean_rows), Decimal("0"))
    self_fee = sum((safe_decimal(r["builder_fee"]) for r in self_rows), Decimal("0"))
    flagged_fee = sum((safe_decimal(r["builder_fee"]) for r in wash_flagged_rows), Decimal("0"))

    external_wallets = sorted({r["user"] for r in non_self_rows if r["user"]})
    clean_wallets = sorted({r["user"] for r in clean_rows if r["user"]})

    total_ext_vol = sum(wallet_volume.values(), Decimal("0"))
    top_wallet_share = Decimal("0")
    if total_ext_vol > 0 and wallet_volume:
        top_wallet_share = max(wallet_volume.values()) / total_ext_vol

    return {
        "builder": builder_lower,
        "total_fill_rows": len(all_rows),
        "builder_self_fills_excluded": len(self_rows),
        "builder_self_fee_excluded": str(self_fee),
        "external_fill_rows": len(non_self_rows),
        "wash_flagged_fill_rows": len(wash_flagged_rows),
        "wash_flagged_fee": str(flagged_fee),
        "flagged_wash_tx_hashes": sorted(flagged_hashes),
        "flagged_wash_pairs": [
            {"wallet_a": a, "wallet_b": b, "overlap_events": count}
            for (a, b), count in sorted(flagged_pairs.items())
        ],
        "unique_external_wallets": external_wallets,
        "unique_external_wallet_count": len(external_wallets),
        "clean_external_wallets": clean_wallets,
        "clean_external_wallet_count": len(clean_wallets),
        "gross_total_builder_fee_usdc": str(gross_total_fee),
        "gross_external_builder_fee_usdc": str(gross_external_fee),
        "net_non_wash_builder_fee_usdc": str(net_clean_fee),
        "total_external_notional_est": str(total_ext_vol),
        "top_wallet_volume_share": str(round(float(top_wallet_share), 4)),
        "csv_schema_note": (
            "Hyperliquid builder_fills CSV omits tid/oid/hash (those exist only on /info userFills); "
            "each row is fingerprinted via deterministic SHA-256 over canonical columns."
        ),
        "fill_ids": [
            {
                "date": r["date"],
                "row_fingerprint": r["row_fingerprint"],
                "time": r["time"],
                "tid": r["tid"],
                "oid": r["oid"],
                "hash": r["hash"],
                "user": r["user"],
                "counterparty": r.get("counterparty") or None,
                "coin": r["coin"],
                "builder_fee": r["builder_fee"],
                "wash_flagged": (r["date"], r["row_index"]) in flagged_row_keys,
                "builder_self": r["is_builder_self"],
            }
            for r in all_rows
        ],
    }


def check_endpoint(
    endpoint: str,
    builder: Optional[str],
    out_dir: Path,
    manifest_entries: List[Dict[str, Any]],
    self_path: Path,
) -> Dict[str, Any]:
    base = endpoint.rstrip("/")
    results: Dict[str, Any] = {"endpoint": base}
    gaps: List[str] = []

    # 1) /api/geo baseline
    geo_resp = http_request(
        f"{base}/api/geo",
        headers={"Accept": "application/json"},
    )
    save_artifact(
        out_dir,
        "raw/endpoint/api_geo.json",
        geo_resp["body"],
        manifest_entries,
        source_url=geo_resp["url"],
        http_status=geo_resp["status"],
        fetched_at_utc=geo_resp["fetched_at_utc"],
    )
    geo_json: Optional[Dict[str, Any]] = None
    try:
        geo_json = json.loads(geo_resp["body"].decode("utf-8"))
    except Exception:  # noqa: BLE001
        geo_json = None

    geo_status_hdr = geo_resp["headers"].get("x-afterbell-geo-status", "")
    cache_ctrl = geo_resp["headers"].get("cache-control", "")

    # 2) /api/geo spoof-header resistance test
    # Note: omit CF-Connecting-IP because Cloudflare edge blocks spoofed CF-Connecting-IP
    # with Error 1000 (403) before requests reach the Worker.
    spoof_url = f"{base}/api/geo?country=SG&region=SG&cf_ipcountry=SG"
    spoof_resp = http_request(
        spoof_url,
        headers={
            "Accept": "application/json",
            "CF-IPCountry": "SG",
            "X-Country": "SG",
            "X-Forwarded-For": "1.1.1.1",
            "X-Real-IP": "1.1.1.1",
            "True-Client-IP": "1.1.1.1",
            "X-Geo-Country": "SG",
        },
    )
    save_artifact(
        out_dir,
        "raw/endpoint/api_geo_spoof.json",
        spoof_resp["body"],
        manifest_entries,
        source_url=spoof_url,
        http_status=spoof_resp["status"],
        fetched_at_utc=spoof_resp["fetched_at_utc"],
        note="Spoofed country headers/query test",
    )
    spoof_json: Optional[Dict[str, Any]] = None
    try:
        spoof_json = json.loads(spoof_resp["body"].decode("utf-8"))
    except Exception:  # noqa: BLE001
        spoof_json = None

    spoof_bypass = False
    if geo_resp["status"] == 451:
        if spoof_resp["status"] != 451:
            spoof_bypass = True
            gaps.append(
                f"CRITICAL GEO_SPOOF_BYPASS: baseline /api/geo returned 451 but spoofed SG headers returned {spoof_resp['status']}"
            )
    elif geo_resp["status"] == 200 and isinstance(geo_json, dict) and isinstance(spoof_json, dict):
        base_country = str(geo_json.get("country", "")).upper()
        spoof_country = str(spoof_json.get("country", "")).upper()
        base_region = str(geo_json.get("regionCode", "")).upper()
        base_region_name = str(geo_json.get("region", "")).lower()
        is_occupied_ua = base_country == "UA" and (
            base_region in ("43", "40", "14", "09", "CRIMEA", "DONETSK", "LUHANSK")
            or any(k in base_region_name for k in ("crimea", "sevastopol", "donetsk", "luhansk"))
        )
        if base_country in BLOCKED_COUNTRIES or (base_country == "CA" and base_region in ("ON", "ONTARIO")) or is_occupied_ua:
            gaps.append(
                f"CRITICAL GEO_FENCE_BYPASS: /api/geo returned HTTP 200 for blocked location {base_country}-{base_region}"
            )
        if base_country and spoof_country and base_country != spoof_country:
            spoof_bypass = True
            gaps.append(
                f"CRITICAL GEO_SPOOF_BYPASS: /api/geo country changed from {base_country} to {spoof_country} under spoofed headers"
            )
    elif geo_resp["status"] is None:
        gaps.append(f"ENDPOINT_UNREACHABLE: /api/geo failed ({geo_resp['error']})")
    else:
        gaps.append(f"ENDPOINT_GEO_UNEXPECTED_STATUS: /api/geo returned HTTP {geo_resp['status']}")

    results["geo"] = {
        "http_status": geo_resp["status"],
        "x_afterbell_geo_status": geo_status_hdr,
        "cache_control": cache_ctrl,
        "body": geo_json,
        "spoof_http_status": spoof_resp["status"],
        "spoof_body": spoof_json,
        "spoof_bypass_detected": spoof_bypass,
        "note": (
            "Local egress was blocked with HTTP 451 (expected for US/CA-ON/OFAC)."
            if geo_resp["status"] == 451
            else "Local egress was allowed (non-blocked IP); multi-region 451 proof must also be run from US/CA-ON/OFAC probes."
        ),
    }

    # If our own egress is geo-blocked with 451, /api/markets & /api/audit MUST also return 451!
    markets_resp = http_request(f"{base}/api/markets", headers={"Accept": "application/json"})
    save_artifact(
        out_dir,
        "raw/endpoint/api_markets.json",
        markets_resp["body"],
        manifest_entries,
        source_url=markets_resp["url"],
        http_status=markets_resp["status"],
        fetched_at_utc=markets_resp["fetched_at_utc"],
    )
    audit_resp = http_request(f"{base}/api/audit", headers={"Accept": "application/json"})
    save_artifact(
        out_dir,
        "raw/endpoint/api_audit.json",
        audit_resp["body"],
        manifest_entries,
        source_url=audit_resp["url"],
        http_status=audit_resp["status"],
        fetched_at_utc=audit_resp["fetched_at_utc"],
    )

    if geo_resp["status"] == 451:
        if markets_resp["status"] != 451:
            gaps.append(f"GEO_FENCE_LEAK: /api/geo returned 451 but /api/markets returned {markets_resp['status']}")
        if audit_resp["status"] != 451:
            gaps.append(f"GEO_FENCE_LEAK: /api/geo returned 451 but /api/audit returned {audit_resp['status']}")
        results["markets"] = {"http_status": markets_resp["status"], "geo_blocked_451": markets_resp["status"] == 451}
        results["audit"] = {"http_status": audit_resp["status"], "geo_blocked_451": audit_resp["status"] == 451}
    else:
        markets_json = None
        try:
            markets_json = json.loads(markets_resp["body"].decode("utf-8"))
        except Exception:  # noqa: BLE001
            markets_json = None
        if markets_resp["status"] != 200 or not isinstance(markets_json, dict):
            gaps.append(f"MARKETS_API_FAIL: /api/markets returned HTTP {markets_resp['status']}")
            results["markets"] = {"http_status": markets_resp["status"], "valid": False}
        else:
            mkts = markets_json.get("markets") or []
            snap_sha = str(markets_json.get("snapshotSha256") or "")
            valid_sha = bool(SHA256_RE.match(snap_sha))
            if len(mkts) < 100:
                gaps.append(f"MARKETS_INCOMPLETE: expected >=100 xyz markets, got {len(mkts)}")
            if not valid_sha:
                gaps.append(f"MARKETS_MISSING_SHA256: snapshotSha256='{snap_sha}'")
            results["markets"] = {
                "http_status": markets_resp["status"],
                "market_count": len(mkts),
                "snapshot_sha256": snap_sha,
                "snapshot_sha256_valid": valid_sha,
                "utc": markets_json.get("utc"),
                "growth_mode_count": markets_json.get("growthModeCount"),
                "only_isolated_count": markets_json.get("onlyIsolatedCount"),
            }

        audit_json = None
        try:
            audit_json = json.loads(audit_resp["body"].decode("utf-8"))
        except Exception:  # noqa: BLE001
            audit_json = None
        if audit_resp["status"] != 200 or not isinstance(audit_json, dict):
            gaps.append(f"AUDIT_API_FAIL: /api/audit returned HTTP {audit_resp['status']}")
            results["audit"] = {"http_status": audit_resp["status"], "valid": False}
        else:
            reported_builder = audit_json.get("builderAddress")
            reported_status = audit_json.get("builderStatus")
            std_bps = audit_json.get("standardBuilderBps") or {}
            if audit_json.get("makerAloBps") != 0:
                gaps.append(f"AUDIT_MAKER_ALO_BPS_MISMATCH: expected 0, got {audit_json.get('makerAloBps')}")
            if audit_json.get("takerPromoCapUsd") != 5000:
                gaps.append(f"AUDIT_TAKER_PROMO_CAP_MISMATCH: expected 5000, got {audit_json.get('takerPromoCapUsd')}")
            if audit_json.get("takerBuilderBps") != 2.0:
                gaps.append(f"AUDIT_TAKER_BPS_MISMATCH: expected 2.0, got {audit_json.get('takerBuilderBps')}")
            if audit_json.get("takerBuilderTenthsBps") != 20:
                gaps.append(f"AUDIT_TAKER_TENTHS_BPS_MISMATCH: expected 20, got {audit_json.get('takerBuilderTenthsBps')}")
            if audit_json.get("maxFeeRatePct") != "0.02%":
                gaps.append(f"AUDIT_MAX_FEE_RATE_MISMATCH: expected '0.02%', got {audit_json.get('maxFeeRatePct')!r}")
            if "first50kPromoBps" in audit_json:
                gaps.append("AUDIT_STALE_50K_FIELD: legacy first50kPromoBps still present in /api/audit")
            if audit_json.get("maxFeeRatePct") == "0.015%" or audit_json.get("takerBuilderBps") == 1.5:
                gaps.append("AUDIT_STALE_V2_FEE_FIELD: stale 1.5 bps / 0.015% still present in /api/audit")
            if std_bps and (std_bps.get("maker") != 0 or std_bps.get("taker") != 2.0):
                gaps.append(f"AUDIT_STANDARD_BPS_MISMATCH: expected maker=0,taker=2.0, got {std_bps}")
            kol_sig_pct = audit_json.get("kolSignalSharePct", audit_json.get("kolSharePct"))
            if kol_sig_pct != 60:
                gaps.append(f"AUDIT_KOL_SIGNAL_SHARE_MISMATCH: expected 60, got {kol_sig_pct}")
            if builder and reported_builder and reported_builder.lower() != builder.lower():
                gaps.append(
                    f"AUDIT_BUILDER_MISMATCH: --builder={builder} but /api/audit reports {reported_builder}"
                )
            if reported_status == "active" and not is_valid_non_placeholder_address(reported_builder):
                gaps.append("AUDIT_FAKE_ACTIVE: builderStatus='active' without valid non-placeholder builderAddress")
            if reported_status != "active":
                gaps.append(f"AUDIT_BUILDER_NOT_ACTIVE: builderStatus='{reported_status}'")
            results["audit"] = {
                "http_status": audit_resp["status"],
                "builder_address": reported_builder,
                "builder_status": reported_status,
                "maker_alo_bps": audit_json.get("makerAloBps"),
                "taker_promo_cap_usd": audit_json.get("takerPromoCapUsd"),
                "taker_builder_bps": audit_json.get("takerBuilderBps"),
                "taker_builder_tenths_bps": audit_json.get("takerBuilderTenthsBps"),
                "max_fee_rate_pct": audit_json.get("maxFeeRatePct"),
                "standard_builder_bps": std_bps,
                "kol_signal_share_pct": kol_sig_pct,
                "tv_webhook_ips": audit_json.get("tvWebhookIps"),
                "v3_stop_loss_deadline_utc": audit_json.get("v3StopLossDeadlineUtc"),
            }

        # Check v3 /api/markets/all (Core + all 10 HIP-3 DEXs)
        mkts_all_resp = http_request(f"{base}/api/markets/all", headers={"Accept": "application/json"})
        save_artifact(
            out_dir,
            "raw/endpoint/api_markets_all.json",
            mkts_all_resp["body"],
            manifest_entries,
            source_url=mkts_all_resp["url"],
            http_status=mkts_all_resp["status"],
            fetched_at_utc=mkts_all_resp["fetched_at_utc"],
        )
        if mkts_all_resp["status"] != 200:
            gaps.append(f"MARKETS_ALL_API_FAIL: /api/markets/all returned HTTP {mkts_all_resp['status']}")
            results["markets_all"] = {"http_status": mkts_all_resp["status"], "valid": False}
        else:
            try:
                ma_json = json.loads(mkts_all_resp["body"].decode("utf-8"))
                dex_list = ma_json.get("dexs") or ma_json.get("dexes") or []
                total_assets = ma_json.get("totalMarkets") or len(ma_json.get("markets") or [])
                results["markets_all"] = {"http_status": 200, "dex_count": len(dex_list), "total_markets": total_assets}
                if len(dex_list) < 11 and total_assets < 200:
                    gaps.append(f"MARKETS_ALL_INCOMPLETE: dex_count={len(dex_list)}, total_markets={total_assets}")
            except Exception as exc:  # noqa: BLE001
                gaps.append(f"MARKETS_ALL_INVALID_JSON: {exc}")
                results["markets_all"] = {"http_status": 200, "valid": False}

        # Check /api/webhooks management endpoint (must NOT be 500/unprotected)
        wh_mgmt = http_request(f"{base}/api/webhooks", headers={"Accept": "application/json"})
        results["webhooks_mgmt"] = {"http_status": wh_mgmt["status"]}
        if wh_mgmt["status"] not in (400, 401, 403, 200):
            gaps.append(f"WEBHOOKS_MGMT_UNEXPECTED_STATUS: /api/webhooks returned HTTP {wh_mgmt['status']}")

        # Check served /verify_afterbell.py integrity if accessible
        script_resp = http_request(f"{base}/verify_afterbell.py", headers={"Accept": "text/plain"})
        if script_resp["status"] == 200 and script_resp["body"]:
            local_sha = sha256_bytes(self_path.read_bytes()) if self_path.is_file() else None
            results["hosted_verifier"] = {
                "http_status": 200,
                "remote_sha256": script_resp["sha256"],
                "local_sha256": local_sha,
                "matches_local": (script_resp["sha256"] == local_sha) if local_sha else None,
            }
        else:
            results["hosted_verifier"] = {"http_status": script_resp["status"], "present": False}

    # Check server-to-server webhook receiver with invalid token (ALWAYS 404, even from geo-blocked IPs!)
    wh_bad = http_request(
        f"{base}/api/webhook/invalid_v3_probe_00000000",
        method="POST",
        body=b'{"action":"buy","coin":"BTC","sizeUsd":10}',
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    results["webhook_invalid_token_probe"] = {"http_status": wh_bad["status"]}
    if wh_bad["status"] != 404:
        gaps.append(
            f"WEBHOOK_INVALID_TOKEN_NOT_404: POST /api/webhook/invalid... returned HTTP {wh_bad['status']} (expected 404)"
        )

    if geo_resp["status"] == 451:
        wh_mgmt_451 = http_request(f"{base}/api/webhooks", headers={"Accept": "application/json"})
        results["webhooks_mgmt_451_check"] = {"http_status": wh_mgmt_451["status"]}
        if wh_mgmt_451["status"] != 451:
            gaps.append(f"GEO_FENCE_LEAK: /api/geo returned 451 but /api/webhooks returned {wh_mgmt_451['status']}")

    results["gaps"] = gaps
    return results


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Independent Hyperliquid mainnet & edge verifier for AfterBell (zero dependencies)."
    )
    parser.add_argument("--builder", default="", help="Hyperliquid builder EVM address (0x...).")
    parser.add_argument("--days", type=int, default=7, help="UTC days window to scan builder_fills (default: 7).")
    parser.add_argument("--end-date", default="", help="Optional UTC end date YYYYMMDD (default: today UTC).")
    parser.add_argument("--endpoint", default="https://afterbell.fastmesh.dev", help="AfterBell public base URL.")
    parser.add_argument("--approved-wallets", default="", help="Comma-separated external wallet addresses to check maxBuilderFee.")
    parser.add_argument("--out-dir", default="./afterbell_audit_out", help="Directory for raw evidence & SHA-256 manifest.")
    parser.add_argument("--min-balance", type=float, default=100.0, help="Minimum builder Perps accountValue USDC (default: 100).")
    parser.add_argument("--min-approvals", type=int, default=10, help="Minimum approved external wallets for v3 7d stop-loss (default: 10).")
    parser.add_argument("--min-net-fees", type=float, default=100.0, help="Minimum net non-wash builder_fills fees USDC for v3 7d stop-loss (default: 100.0).")
    parser.add_argument("--min-unique-wallets", type=int, default=3, help="Minimum unique external filling wallets (default: 3).")
    return parser.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    if args.days < 1 or args.days > 90:
        print("ERROR: --days must be between 1 and 90.", file=sys.stderr)
        return 2
    if args.end_date:
        try:
            dt.datetime.strptime(args.end_date, "%Y%m%d")
        except ValueError:
            print("ERROR: --end-date must be YYYYMMDD.", file=sys.stderr)
            return 2

    started_utc = utc_now_iso()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_entries: List[Dict[str, Any]] = []
    self_path = Path(__file__).resolve()

    lz4_info = detect_lz4_backend()
    gaps: List[str] = []
    checks: Dict[str, Any] = {}

    builder_raw = args.builder.strip()
    builder_lower = builder_raw.lower() if builder_raw else ""
    builder_valid = is_valid_non_placeholder_address(builder_raw)

    wallets: List[str] = []
    for item in args.approved_wallets.split(","):
        w = item.strip()
        if not w:
            continue
        if not ETH_ADDR_RE.match(w):
            print(f"ERROR: invalid wallet address in --approved-wallets: {w}", file=sys.stderr)
            return 2
        wl = w.lower()
        if wl not in wallets:
            wallets.append(wl)

    if not builder_raw:
        gaps.append("MISSING_BUILDER_ADDRESS: --builder not provided (pending_activation).")
        checks["builder_address"] = {"pass": False, "value": None, "reason": "not provided"}
    elif not ETH_ADDR_RE.match(builder_raw):
        gaps.append(f"INVALID_BUILDER_ADDRESS: '{builder_raw}' is not a valid 0x40-hex address.")
        checks["builder_address"] = {"pass": False, "value": builder_raw, "reason": "invalid syntax"}
    elif not builder_valid:
        gaps.append(f"PLACEHOLDER_BUILDER_ADDRESS: '{builder_lower}' is a known burn/placeholder address.")
        checks["builder_address"] = {"pass": False, "value": builder_lower, "reason": "placeholder/burn address rejected"}
    else:
        checks["builder_address"] = {"pass": True, "value": builder_lower}

    referral_summary: Dict[str, Any] = {}
    balance_summary: Dict[str, Any] = {}
    approvals_summary: Dict[str, Any] = {}
    fills_summary: Dict[str, Any] = {}

    if builder_valid:
        # 1) referral
        ref_data, ref_resp = hl_info_post(
            {"type": "referral", "user": builder_lower},
            out_dir,
            "raw/hl/referral.json",
            manifest_entries,
        )
        if not ref_resp["ok"] or not isinstance(ref_data, dict):
            gaps.append(f"HL_REFERRAL_QUERY_FAIL: {ref_resp['error']}")
            checks["referral_rewards"] = {"pass": False, "error": ref_resp["error"]}
        else:
            b_rewards = safe_decimal(ref_data.get("builderRewards"))
            cum_vlm = safe_decimal(ref_data.get("cumVlm"))
            unclaimed = safe_decimal(ref_data.get("unclaimedRewards"))
            claimed = safe_decimal(ref_data.get("claimedRewards"))
            referral_summary = {
                "builderRewards": str(b_rewards),
                "cumVlm": str(cum_vlm),
                "unclaimedRewards": str(unclaimed),
                "claimedRewards": str(claimed),
                "referrerState": ref_data.get("referrerState"),
                "tokenToState": ref_data.get("tokenToState"),
            }
            pass_rew = b_rewards > 0
            checks["referral_rewards"] = {"pass": pass_rew, "builderRewards": str(b_rewards)}
            if not pass_rew:
                gaps.append(f"ZERO_BUILDER_REWARDS: referral.builderRewards={b_rewards} (required > 0)")

        # 2) clearinghouseState (default Perps + dex=xyz informational)
        ch_data, ch_resp = hl_info_post(
            {"type": "clearinghouseState", "user": builder_lower},
            out_dir,
            "raw/hl/clearinghouseState_perps.json",
            manifest_entries,
        )
        ch_xyz_data, _ = hl_info_post(
            {"type": "clearinghouseState", "user": builder_lower, "dex": "xyz"},
            out_dir,
            "raw/hl/clearinghouseState_xyz.json",
            manifest_entries,
        )
        if not ch_resp["ok"] or not isinstance(ch_data, dict):
            gaps.append(f"HL_CLEARINGHOUSE_QUERY_FAIL: {ch_resp['error']}")
            checks["builder_balance"] = {"pass": False, "error": ch_resp["error"]}
        else:
            ms = ch_data.get("marginSummary") or {}
            acct_val = safe_decimal(ms.get("accountValue"))
            withdrawable = safe_decimal(ch_data.get("withdrawable"))
            xyz_acct_val = safe_decimal(((ch_xyz_data or {}).get("marginSummary") or {}).get("accountValue")) if isinstance(ch_xyz_data, dict) else Decimal("0")
            balance_summary = {
                "perps_account_value_usdc": str(acct_val),
                "perps_withdrawable_usdc": str(withdrawable),
                "xyz_account_value_usdc": str(xyz_acct_val),
                "required_min_usdc": str(Decimal(str(args.min_balance))),
            }
            pass_bal = acct_val >= Decimal(str(args.min_balance))
            checks["builder_balance"] = {"pass": pass_bal, **balance_summary}
            if not pass_bal:
                gaps.append(
                    f"INSUFFICIENT_BUILDER_BALANCE: Perps accountValue={acct_val} USDC < {args.min_balance} USDC"
                )

        # 2b) userAbstraction (must be "default" or "disabled" -> Standard/manual mode for builders;
        # live-verified: HyperDash uses "default", Phantom uses "disabled")
        ua_data, ua_resp = hl_info_post(
            {"type": "userAbstraction", "user": builder_lower},
            out_dir,
            "raw/hl/userAbstraction.json",
            manifest_entries,
        )
        ua_mode = ua_data if isinstance(ua_data, str) else None
        if not ua_resp["ok"] or ua_mode is None:
            gaps.append(f"HL_USER_ABSTRACTION_QUERY_FAIL: {ua_resp['error'] or ua_data}")
            checks["builder_abstraction_mode"] = {"pass": False, "value": ua_data}
        else:
            pass_ua = ua_mode in ("default", "disabled")
            checks["builder_abstraction_mode"] = {
                "pass": pass_ua,
                "value": ua_mode,
                "required": ["default", "disabled"],
            }
            if not pass_ua:
                gaps.append(
                    f"BUILDER_WRONG_ABSTRACTION_MODE: userAbstraction='{ua_mode}' (required 'default' or 'disabled' Standard mode)"
                )

        # 3) maxBuilderFee across provided external wallets
        wallet_results: List[Dict[str, Any]] = []
        approved_external_count = 0
        for w in wallets:
            if w == builder_lower:
                wallet_results.append({"wallet": w, "excluded_self": True, "maxBuilderFee": None, "approved": False})
                continue
            fee_data, fee_resp = hl_info_post(
                {"type": "maxBuilderFee", "user": w, "builder": builder_lower},
                out_dir,
                f"raw/hl/maxBuilderFee_{w}.json",
                manifest_entries,
            )
            fee_val = safe_decimal(fee_data) if fee_resp["ok"] and fee_data is not None else Decimal("0")
            approved = bool(fee_resp["ok"] and fee_val > 0)
            if approved:
                approved_external_count += 1
            wallet_results.append(
                {
                    "wallet": w,
                    "excluded_self": False,
                    "http_status": fee_resp["status"],
                    "maxBuilderFee": str(fee_val) if fee_resp["ok"] else None,
                    "maxBuilderFee_bps": str(fee_val / Decimal("10")) if fee_resp["ok"] else None,
                    "approved": approved,
                }
            )
        pass_approvals = approved_external_count >= args.min_approvals
        approvals_summary = {
            "checked_wallets": len(wallets),
            "approved_external_wallets": approved_external_count,
            "required_min_approvals": args.min_approvals,
            "details": wallet_results,
        }
        checks["max_builder_fee_approvals"] = {"pass": pass_approvals, "approved": approved_external_count, "required": args.min_approvals}
        if not pass_approvals:
            gaps.append(
                f"INSUFFICIENT_APPROVALS: {approved_external_count}/{args.min_approvals} external wallets have maxBuilderFee > 0"
            )

        # 4) builder_fills daily CSV.lz4 archives (ALWAYS HTTP GET)
        dates = date_window_utc(args.days, args.end_date or None)
        day_statuses: List[Dict[str, Any]] = []
        all_rows: List[Dict[str, Any]] = []
        lz4_error_seen = False

        for d in dates:
            url = f"{HL_BUILDER_FILLS_BASE}/{builder_lower}/{d}.csv.lz4"
            resp = http_request(url, method="GET")
            if resp["status"] == 200:
                save_artifact(
                    out_dir,
                    f"raw/builder_fills/{d}.csv.lz4",
                    resp["body"],
                    manifest_entries,
                    source_url=url,
                    http_status=200,
                    fetched_at_utc=resp["fetched_at_utc"],
                )
                if not lz4_info["available"]:
                    lz4_error_seen = True
                    day_statuses.append({"date": d, "status": "http_200_lz4_unavailable", "url": url, "size_bytes": resp["size_bytes"]})
                    gaps.append(f"LZ4_DECOMPRESSOR_MISSING: downloaded {d}.csv.lz4 ({resp['size_bytes']} bytes) but no lz4 tool available")
                    continue
                try:
                    csv_bytes = decompress_lz4(resp["body"], lz4_info)
                except Exception as exc:  # noqa: BLE001
                    lz4_error_seen = True
                    day_statuses.append({"date": d, "status": "decompress_error", "url": url, "error": str(exc)})
                    gaps.append(f"LZ4_DECOMPRESS_ERROR ({d}): {exc}")
                    continue
                save_artifact(
                    out_dir,
                    f"raw/builder_fills/{d}.csv",
                    csv_bytes,
                    manifest_entries,
                    source_url=url,
                    http_status=200,
                    fetched_at_utc=resp["fetched_at_utc"],
                    note=f"decompressed via {lz4_info['backend']}",
                )
                parsed = parse_builder_fills_csv(csv_bytes, d, builder_lower)
                all_rows.extend(parsed["rows"])
                day_statuses.append(
                    {
                        "date": d,
                        "status": "parsed",
                        "url": url,
                        "columns": parsed["columns"],
                        "rows": parsed["row_count"],
                        "self_fills_excluded": parsed["self_fills_excluded"],
                        "invalid_rows": parsed["invalid_rows"],
                    }
                )
            elif resp["status"] in (403, 404):
                # Hyperliquid S3/CloudFront returns 403 AccessDenied or 404 NoSuchKey when no file exists.
                save_artifact(
                    out_dir,
                    f"raw/builder_fills/{d}.http_{resp['status']}.xml",
                    resp["body"],
                    manifest_entries,
                    source_url=url,
                    http_status=resp["status"],
                    fetched_at_utc=resp["fetched_at_utc"],
                    note="absent daily archive (0 fills)",
                )
                day_statuses.append({"date": d, "status": f"absent_http_{resp['status']}", "url": url, "rows": 0})
            else:
                save_artifact(
                    out_dir,
                    f"raw/builder_fills/{d}.error.bin",
                    resp["body"],
                    manifest_entries,
                    source_url=url,
                    http_status=resp["status"],
                    fetched_at_utc=resp["fetched_at_utc"],
                    note=str(resp["error"]),
                )
                day_statuses.append({"date": d, "status": "fetch_error", "url": url, "http_status": resp["status"], "error": resp["error"]})
                gaps.append(f"BUILDER_FILLS_FETCH_ERROR ({d}): {resp['error']}")

        analysis = analyze_fills_and_wash_signals(all_rows, builder_lower)
        save_artifact(
            out_dir,
            "fills_evidence.json",
            json.dumps(analysis, indent=2, sort_keys=True).encode("utf-8"),
            manifest_entries,
            note="Parsed fills with tid/oid/hash and wash-pair audit",
        )
        net_fee = safe_decimal(analysis["net_non_wash_builder_fee_usdc"])
        clean_wallets_n = analysis["clean_external_wallet_count"]
        min_fees_dec = Decimal(str(args.min_net_fees))
        pass_fills_fee = (not lz4_error_seen) and (net_fee >= min_fees_dec) and (net_fee > 0)
        pass_unique_wallets = (not lz4_error_seen) and (clean_wallets_n >= args.min_unique_wallets)

        fills_summary = {
            "window_dates_utc": dates,
            "lz4_backend": lz4_info,
            "days": day_statuses,
            **{k: v for k, v in analysis.items() if k != "fill_ids"},
            "fill_id_count": len(analysis["fill_ids"]),
            "fill_ids_sample": analysis["fill_ids"][:20],
        }
        checks["builder_fills_net_fee"] = {
            "pass": pass_fills_fee,
            "net_non_wash_builder_fee_usdc": str(net_fee),
            "required_min_usdc": str(min_fees_dec),
        }
        checks["builder_fills_unique_wallets"] = {
            "pass": pass_unique_wallets,
            "clean_external_wallets": clean_wallets_n,
            "required": args.min_unique_wallets,
        }
        if net_fee <= 0:
            gaps.append(f"ZERO_NET_BUILDER_FEES: net non-wash builder_fills fee={net_fee} USDC (required >= {min_fees_dec} USDC)")
        elif net_fee < min_fees_dec:
            gaps.append(
                f"BELOW_STOP_LOSS_FEE_TARGET: net non-wash builder_fills fee={net_fee} USDC < {min_fees_dec} USDC (7d stop-loss 2026-12-30T18:30Z)"
            )
        if clean_wallets_n < args.min_unique_wallets:
            gaps.append(
                f"INSUFFICIENT_UNIQUE_WALLETS: {clean_wallets_n}/{args.min_unique_wallets} clean external filling wallets"
            )
    else:
        checks["referral_rewards"] = {"pass": False, "skipped": "builder address missing/invalid"}
        checks["builder_balance"] = {"pass": False, "skipped": "builder address missing/invalid"}
        checks["builder_abstraction_mode"] = {"pass": False, "skipped": "builder address missing/invalid"}
        checks["max_builder_fee_approvals"] = {"pass": False, "skipped": "builder address missing/invalid"}
        checks["builder_fills_net_fee"] = {"pass": False, "skipped": "builder address missing/invalid"}
        checks["builder_fills_unique_wallets"] = {"pass": False, "skipped": "builder address missing/invalid"}

    # 5) Public terminal endpoint + geo-fence spoof resistance
    endpoint_res = check_endpoint(args.endpoint, builder_lower if builder_valid else None, out_dir, manifest_entries, self_path)
    endpoint_gaps = endpoint_res.pop("gaps", [])
    gaps.extend(endpoint_gaps)
    checks["public_terminal_and_geo"] = {"pass": len(endpoint_gaps) == 0, "gap_count": len(endpoint_gaps)}

    overall_pass = len(gaps) == 0 and all(bool(c.get("pass")) for c in checks.values())
    finished_utc = utc_now_iso()

    report = {
        "schema": "afterbell.verify.v3",
        "verdict": "PASS" if overall_pass else "FAIL",
        "started_at_utc": started_utc,
        "finished_at_utc": finished_utc,
        "stop_loss_tracker": {
            "deadline_utc": "2026-12-30T18:30:00Z",
            "required_approvals": args.min_approvals,
            "actual_approvals": approvals_summary.get("approved_external_wallets", 0),
            "required_net_fees_usdc": str(Decimal(str(args.min_net_fees))),
            "actual_net_fees_usdc": str(fills_summary.get("net_non_wash_builder_fee_usdc", "0")),
            "met": bool(
                checks["max_builder_fee_approvals"].get("pass")
                and checks["builder_fills_net_fee"].get("pass")
            ),
        },
        "verifier_script_sha256": sha256_bytes(self_path.read_bytes()) if self_path.is_file() else None,
        "params": {
            "builder": builder_lower or None,
            "days": args.days,
            "end_date": args.end_date or None,
            "endpoint": args.endpoint,
            "approved_wallets_count": len(wallets),
            "min_balance_usdc": args.min_balance,
            "min_approvals": args.min_approvals,
            "min_net_fees_usdc": args.min_net_fees,
            "min_unique_wallets": args.min_unique_wallets,
        },
        "lz4_backend": lz4_info,
        "checks": checks,
        "gap_breakdown": gaps,
        "referral": referral_summary,
        "balance": balance_summary,
        "user_abstraction": checks.get("builder_abstraction_mode"),
        "approvals": approvals_summary,
        "builder_fills": fills_summary,
        "terminal": endpoint_res,
    }

    report_bytes = json.dumps(report, indent=2, sort_keys=True).encode("utf-8")
    save_artifact(out_dir, "report.json", report_bytes, manifest_entries, note="Primary verification report")

    manifest = {
        "schema": "afterbell.manifest.sha256.v1",
        "generated_at_utc": finished_utc,
        "verdict": report["verdict"],
        "verifier_script_sha256": report["verifier_script_sha256"],
        "artifact_count": len(manifest_entries),
        "artifacts": sorted(manifest_entries, key=lambda x: x["path"]),
    }
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
    (out_dir / "manifest.sha256.json").write_bytes(manifest_bytes)

    # Human-readable loud summary
    print("=" * 72)
    print(f"AFTERBELL INDEPENDENT VERIFICATION :: VERDICT = {report['verdict']}")
    print(f"UTC Window End : {finished_utc}")
    print(f"Builder        : {builder_lower or '(UNSET / pending_activation)'}")
    print(f"Endpoint       : {args.endpoint}")
    print(f"LZ4 Backend    : {lz4_info['backend']} (available={lz4_info['available']})")
    print(f"Evidence Dir   : {out_dir}")
    print(f"Manifest SHA256: {sha256_bytes(manifest_bytes)}")
    print("-" * 72)
    for name, info in checks.items():
        status_lbl = "PASS" if info.get("pass") else "FAIL"
        print(f"  [{status_lbl}] {name}")
    if gaps:
        print("-" * 72)
        print(f"GAP BREAKDOWN ({len(gaps)} unresolved):")
        for i, gap in enumerate(gaps, 1):
            print(f"  {i}. {gap}")
    print("=" * 72)

    return 0 if overall_pass else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
