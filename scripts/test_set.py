#!/usr/bin/env python3
"""Safe, logged ECHONET Lite SetC/SetI verification CLI for ESS-T3."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Any

from nichicon_app.config import load_dotenv
from nichicon_el import EchonetClient, decode_epc, esv_name, format_eoj, parse_eoj


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def _parse_epc(tok: str) -> int:
    return int(tok.strip().removeprefix("0x").removeprefix("0X"), 16)


def _read_epcs(
    client: EchonetClient,
    target_ip: str,
    eoj: tuple[int, int, int],
    epcs: list[int],
) -> dict[str, dict[str, str] | None]:
    cls = (eoj[0], eoj[1])
    out: dict[str, dict[str, str] | None] = {}
    for epc in epcs:
        key = f"0x{epc:02X}"
        edt = client.get_property(target_ip, eoj, epc)
        if edt is None:
            out[key] = None
        else:
            out[key] = decode_epc(cls, epc, edt)
    return out


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Safe ECHONET Lite SetC/SetI test tool with before/after readback and logging"
    )
    parser.add_argument("--eoj", required=True, help="Target EOJ (e.g. 027D01)")
    parser.add_argument("--epc", required=True, help="Target EPC hex (e.g. F2 or 0xF2)")
    parser.add_argument("--hex", required=True, help="EDT payload hex bytes (e.g. 1E)")
    parser.add_argument("--seti", action="store_true", help="Use SetI (0x60) instead of SetC (0x61)")
    parser.add_argument(
        "--read-after",
        default="",
        help="Comma-separated hex EPCs to read before & after write (default: target EPC)",
    )
    parser.add_argument("--no-read-before", action="store_true", help="Skip pre-write Get")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds to wait before post-write read")
    parser.add_argument("--target", default=os.environ.get("NICHICON_TARGET_IP", ""), help="Target IP (env: NICHICON_TARGET_IP)")
    parser.add_argument("--local-ip", default=os.environ.get("NICHICON_LOCAL_IP", "0.0.0.0"), help="Local interface IP (env: NICHICON_LOCAL_IP)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be sent without writing")
    parser.add_argument("--log", default="data/set_test_log.jsonl")
    args = parser.parse_args()
    if not args.target:
        parser.error("--target or NICHICON_TARGET_IP in .env is required")

    eoj = parse_eoj(args.eoj)
    epc = _parse_epc(args.epc)
    edt = bytes.fromhex(args.hex.strip().replace(" ", "").removeprefix("0x").removeprefix("0X"))
    if args.read_after.strip():
        watch_epcs = [_parse_epc(t) for t in args.read_after.split(",") if t.strip()]
    else:
        watch_epcs = [epc]

    mode = "SetI" if args.seti else "SetC"
    eoj_str = format_eoj(eoj)
    val_info = decode_epc((eoj[0], eoj[1]), epc, edt)

    print(f"Target: {args.target}:3610  EOJ={eoj_str}  EPC=0x{epc:02X} ({val_info['name']})")
    print(f"Command: {mode}  EDT={edt.hex().upper()} ({val_info['decoded']})")

    record: dict[str, Any] = {
        "timestamp": _now_iso(),
        "target_ip": args.target,
        "eoj": eoj_str,
        "epc": f"0x{epc:02X}",
        "mode": mode,
        "edt_hex": edt.hex().upper(),
        "edt_decoded": val_info["decoded"],
        "dry_run": args.dry_run,
        "before": {},
        "ok": None,
        "response_esv": None,
        "response_esv_name": None,
        "after": {},
    }

    with EchonetClient(local_ip=args.local_ip, timeout=2.0, min_interval=0.05) as client:
        if not args.no_read_before and watch_epcs:
            before = _read_epcs(client, args.target, eoj, watch_epcs)
            record["before"] = before
            print("Before:")
            for k, v in before.items():
                print(f"  {k}: {v['raw_hex']} ({v['decoded']})" if v else f"  {k}: None")

        if args.dry_run:
            print("Dry run — no packet sent.")
            return 0

        ok, resp_esv = client.set_property(
            args.target,
            eoj,
            epc,
            edt,
            response_required=not args.seti,
        )
        record["ok"] = ok
        record["response_esv"] = f"0x{resp_esv:02X}" if resp_esv is not None else None
        record["response_esv_name"] = esv_name(resp_esv) if resp_esv is not None else "no_response"
        print(f"Response: ok={ok}, esv={record['response_esv_name']} ({record['response_esv']})")

        if args.delay > 0:
            time.sleep(args.delay)

        if watch_epcs:
            after = _read_epcs(client, args.target, eoj, watch_epcs)
            record["after"] = after
            print("After:")
            for k, v in after.items():
                print(f"  {k}: {v['raw_hex']} ({v['decoded']})" if v else f"  {k}: None")

            if not args.no_read_before:
                print("Diff:")
                changed = False
                for k in [f"0x{e:02X}" for e in watch_epcs]:
                    b_hex = before[k]["raw_hex"] if before.get(k) else None
                    a_hex = after[k]["raw_hex"] if after.get(k) else None
                    if b_hex != a_hex:
                        changed = True
                        b_dec = before[k]["decoded"] if before.get(k) else "None"
                        a_dec = after[k]["decoded"] if after.get(k) else "None"
                        print(f"  {k}: {b_hex} ({b_dec}) -> {a_hex} ({a_dec})")
                if not changed:
                    print("  (no change)")

    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Logged to {log_path}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
