#!/usr/bin/env python3
"""Live read-only ECHONET Lite EPC diff watcher for physical controller tests."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

from nichicon_app.config import load_dotenv
from nichicon_el import (
    NODE_PROFILE_EOJ,
    EchonetClient,
    decode_epc,
    format_eoj,
    parse_eoj,
    parse_instance_list,
    parse_property_map,
)


def _now_ts() -> tuple[str, str]:
    now = datetime.now(timezone.utc).astimezone()
    return now.strftime("%H:%M:%S"), now.isoformat(timespec="milliseconds")


def _load_default_eojs(snapshot_path: Path) -> list[tuple[int, int, int]]:
    if not snapshot_path.exists():
        return []
    data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    return [parse_eoj(obj["eoj"]) for obj in data.get("objects", [])]


def _load_epc_targets(
    client: EchonetClient,
    target_ip: str,
    eoj: tuple[int, int, int],
    probe_vendor: bool,
    ignore_epcs: set[int],
) -> list[int]:
    get_raw = client.get_property(target_ip, eoj, 0x9F)
    epcs = set(parse_property_map(get_raw)) if get_raw else set()
    if probe_vendor:
        epcs.update(range(0xF0, 0x100))
    return sorted(e for e in epcs if e not in ignore_epcs and e not in (0x9D, 0x9E, 0x9F))


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Read-only live EPC diff watcher for interactive ESS-T3 testing"
    )
    parser.add_argument("--target", default=os.environ.get("NICHICON_TARGET_IP", ""), help="Target IP address (env: NICHICON_TARGET_IP)")
    parser.add_argument("--local-ip", default=os.environ.get("NICHICON_LOCAL_IP", "0.0.0.0"), help="Local VLAN interface IP (env: NICHICON_LOCAL_IP)")
    parser.add_argument(
        "--eoj",
        default="",
        help="Comma-separated EOJs to watch (e.g. 027D01,027E01); defaults to discovery snapshot or live 0xD6",
    )
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between poll cycles")
    parser.add_argument(
        "--ignore-epc",
        default="",
        help="Comma-separated hex EPCs to ignore (e.g. D3,D6,D8,E0,E1)",
    )
    parser.add_argument(
        "--probe-vendor",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Also poll 0xF0..0xFF even if unlisted in 0x9F",
    )
    parser.add_argument("--snapshot", default="data/discovery_snapshot.json")
    parser.add_argument("--log", default="data/watch_log.jsonl")
    args = parser.parse_args()
    if not args.target:
        parser.error("--target or NICHICON_TARGET_IP in .env is required")

    ignore_epcs: set[int] = set()
    if args.ignore_epc.strip():
        for part in args.ignore_epc.split(","):
            tok = part.strip().removeprefix("0x").removeprefix("0X")
            if tok:
                ignore_epcs.add(int(tok, 16))

    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    with EchonetClient(local_ip=args.local_ip, timeout=1.5) as client:
        if args.eoj.strip():
            eojs = [parse_eoj(tok) for tok in args.eoj.split(",") if tok.strip()]
        else:
            eojs = _load_default_eojs(Path(args.snapshot))
            if not eojs:
                d6_raw = client.get_property(args.target, NODE_PROFILE_EOJ, 0xD6)
                if not d6_raw:
                    print("ERROR: Could not load EOJs from snapshot or live 0xD6.", file=sys.stderr)
                    return 1
                eojs = parse_instance_list(d6_raw)

        poll_plan: dict[tuple[int, int, int], list[int]] = {}
        for eoj in eojs:
            epcs = _load_epc_targets(client, args.target, eoj, args.probe_vendor, ignore_epcs)
            poll_plan[eoj] = epcs
            print(f"Watching {format_eoj(eoj)}: {len(epcs)} EPC(s)")

        # Establish baseline (for vendor EPCs unlisted in 0x9F, drop ones that return None on baseline)
        baseline: dict[tuple[tuple[int, int, int], int], bytes] = {}
        pruned_plan: dict[tuple[int, int, int], list[int]] = {}
        for eoj, epcs in poll_plan.items():
            active_epcs: list[int] = []
            for epc in epcs:
                edt = client.get_property(args.target, eoj, epc, retries=1)
                if edt is not None:
                    baseline[(eoj, epc)] = edt
                    active_epcs.append(epc)
            pruned_plan[eoj] = active_epcs
            print(f"Baseline ready for {format_eoj(eoj)}: {len(active_epcs)} readable EPC(s)")

        print("Polling started (read-only). Press Ctrl+C to stop.")
        try:
            with log_path.open("a", encoding="utf-8") as log_file:
                while True:
                    cycle_start = time.monotonic()
                    for eoj, epcs in pruned_plan.items():
                        cls = (eoj[0], eoj[1])
                        eoj_str = format_eoj(eoj)
                        for epc in epcs:
                            edt = client.get_property(args.target, eoj, epc, retries=1)
                            if edt is None:
                                continue
                            prev = baseline.get((eoj, epc))
                            if prev is not None and edt != prev:
                                hms, iso = _now_ts()
                                decoded = decode_epc(cls, epc, edt)
                                old_decoded = decode_epc(cls, epc, prev)
                                line = (
                                    f"[{hms}] {eoj_str} 0x{epc:02X} ({decoded['name']}): "
                                    f"{prev.hex().upper()} -> {edt.hex().upper()} "
                                    f"({old_decoded['decoded']} -> {decoded['decoded']})"
                                )
                                print(line, flush=True)
                                log_file.write(
                                    json.dumps(
                                        {
                                            "timestamp": iso,
                                            "eoj": eoj_str,
                                            "epc": f"0x{epc:02X}",
                                            "name": decoded["name"],
                                            "old_hex": prev.hex().upper(),
                                            "new_hex": edt.hex().upper(),
                                            "old_decoded": old_decoded["decoded"],
                                            "new_decoded": decoded["decoded"],
                                        },
                                        ensure_ascii=False,
                                    )
                                    + "\n"
                                )
                                log_file.flush()
                                baseline[(eoj, epc)] = edt

                    elapsed = time.monotonic() - cycle_start
                    if elapsed < args.interval:
                        time.sleep(args.interval - elapsed)
        except KeyboardInterrupt:
            print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
