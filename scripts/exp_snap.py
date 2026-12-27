#!/usr/bin/env python3
"""Strictly read-only ECHONET Lite snapshot & diff helper for interactive experiments."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import struct
import sys
from typing import Any

from nichicon_app.config import load_dotenv
from nichicon_el import EchonetClient, decode_epc, parse_eoj

NOISY_EPCS: set[int] = {
    0x97, 0x98,
    0xA8, 0xA9,
    0xD3, 0xD4, 0xD5, 0xD6, 0xD8,
    0xE0, 0xE1, 0xE2, 0xE3, 0xE4,
    0xF5, 0xF6,
}

NOISY_EOJ_EPCS: set[tuple[str, int]] = {
    ("02A501", 0xE7),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _hex_to_bytes(raw_hex: str) -> bytes:
    return bytes.fromhex(raw_hex) if raw_hex else b""


def _print_summary(snap: dict[str, Any]) -> None:
    objs = snap["objects"]
    pv = objs.get("027901", {})
    bat = objs.get("027D01", {})
    ev = objs.get("027E01", {})
    pcs = objs.get("02A501", {})

    def _u16(d: dict[str, str], k: str) -> str:
        b = _hex_to_bytes(d.get(k, ""))
        return f"{struct.unpack('!H', b)[0]}" if len(b) == 2 else (d.get(k) or "N/A")

    def _i32(d: dict[str, str], k: str) -> str:
        b = _hex_to_bytes(d.get(k, ""))
        return f"{struct.unpack('!i', b)[0]}" if len(b) == 4 else (d.get(k) or "N/A")

    def _u32(d: dict[str, str], k: str) -> str:
        b = _hex_to_bytes(d.get(k, ""))
        return f"{struct.unpack('!I', b)[0]}" if len(b) == 4 else (d.get(k) or "N/A")

    def _u8(d: dict[str, str], k: str) -> str:
        b = _hex_to_bytes(d.get(k, ""))
        return f"{b[0]}" if len(b) == 1 else (d.get(k) or "N/A")

    def _f5(d: dict[str, str]) -> str:
        b = _hex_to_bytes(d.get("0xF5", ""))
        if len(b) == 16:
            vals = struct.unpack("!4i", b)
            return ", ".join(str(v) for v in vals)
        return d.get("0xF5") or "N/A"

    print("=== Live Telemetry Summary ===")
    print(f"Timestamp: {snap['timestamp']}")
    print(f"PV (027901):    0xE0={_u16(pv, '0xE0')} W")
    print(
        f"Battery (027D01): SOC 0xE4={_u8(bat, '0xE4')}%, "
        f"Power 0xD3={_i32(bat, '0xD3')} W, "
        f"Status 0xCF=0x{bat.get('0xCF', '??')}, "
        f"Mode 0xDA=0x{bat.get('0xDA', '??')}, "
        f"0xF0=0x{bat.get('0xF0', '??')}, "
        f"0xF2=0x{bat.get('0xF2', '??')} ({_u8(bat, '0xF2')})"
    )
    print(f"  0xF4={bat.get('0xF4', 'N/A')}")
    print(
        f"V2H (027E01):   Conn 0xC7=0x{ev.get('0xC7', '??')}, "
        f"SOC 0xE4={_u8(ev, '0xE4')}%, "
        f"Rem 0xE2={_u32(ev, '0xE2')} Wh, "
        f"Power 0xD3={_i32(ev, '0xD3')} W, "
        f"Mode 0xDA=0x{ev.get('0xDA', '??')}"
    )
    print(f"PCS (02A501):   0xE7={_i32(pcs, '0xE7')} W")
    print(f"0xF5 (027D01):  [{_f5(bat)}]")


def _changed_byte_offsets(old_hex: str, new_hex: str) -> str:
    old_b = _hex_to_bytes(old_hex)
    new_b = _hex_to_bytes(new_hex)
    if len(old_b) != len(new_b):
        return f"len {len(old_b)} -> {len(new_b)}"
    diffs = [
        f"byte[{i}]: 0x{old_b[i]:02X} ({old_b[i]}) -> 0x{new_b[i]:02X} ({new_b[i]})"
        for i in range(len(old_b))
        if old_b[i] != new_b[i]
    ]
    return ", ".join(diffs)


def _print_diff(old_snap: dict[str, Any], new_snap: dict[str, Any]) -> None:
    setting_diffs: list[str] = []
    noisy_diffs: list[str] = []

    all_eojs = sorted(set(old_snap["objects"]) | set(new_snap["objects"]))
    for eoj_str in all_eojs:
        eoj = parse_eoj(eoj_str)
        cls = (eoj[0], eoj[1])
        old_obj = old_snap["objects"].get(eoj_str, {})
        new_obj = new_snap["objects"].get(eoj_str, {})
        all_epcs = sorted(set(old_obj) | set(new_obj), key=lambda k: int(k, 16))
        for epc_key in all_epcs:
            old_val = old_obj.get(epc_key)
            new_val = new_obj.get(epc_key)
            if old_val == new_val:
                continue
            epc = int(epc_key, 16)
            name = decode_epc(cls, epc, _hex_to_bytes(new_val or ""))["name"]
            byte_info = ""
            if old_val is not None and new_val is not None:
                byte_info = f" [{_changed_byte_offsets(old_val, new_val)}]"
            line = f"  {eoj_str} {epc_key} ({name}): {old_val} -> {new_val}{byte_info}"
            if epc in NOISY_EPCS or (eoj_str, epc) in NOISY_EOJ_EPCS:
                noisy_diffs.append(line)
            else:
                setting_diffs.append(line)

    print(f"\n=== Diff: {old_snap['name']} -> {new_snap['name']} ===")
    print(f"Setting / State Diffs ({len(setting_diffs)}):")
    if setting_diffs:
        for line in setting_diffs:
            print(line)
    else:
        print("  (none)")

    print(f"\nTelemetry / Noisy Diffs ({len(noisy_diffs)}):")
    for line in noisy_diffs:
        print(line)


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Read-only ECHONET Lite snapshot & diff tool for ESS-T3 experiments"
    )
    parser.add_argument("--name", required=True, help="Snapshot name (without .json)")
    parser.add_argument("--diff-from", default="", help="Path to previous snapshot JSON for diff")
    parser.add_argument("--target", default=os.environ.get("NICHICON_TARGET_IP", ""), help="Target IP address (env: NICHICON_TARGET_IP)")
    parser.add_argument("--local-ip", default=os.environ.get("NICHICON_LOCAL_IP", "0.0.0.0"), help="Local VLAN interface IP (env: NICHICON_LOCAL_IP)")
    parser.add_argument("--discovery-json", default="data/discovery_snapshot.json")
    parser.add_argument("--out-dir", default="data/experiments")
    args = parser.parse_args()
    if not args.target:
        parser.error("--target or NICHICON_TARGET_IP in .env is required")

    disc_path = Path(args.discovery_json)
    if not disc_path.exists():
        print(f"ERROR: Discovery JSON not found: {disc_path}", file=sys.stderr)
        return 1
    disc = json.loads(disc_path.read_text(encoding="utf-8"))

    plan: list[tuple[str, list[int]]] = []
    for obj in disc.get("objects", []):
        epcs = [int(k, 16) for k in obj.get("get_map", [])]
        plan.append((obj["eoj"], epcs))

    snap: dict[str, Any] = {
        "timestamp": _now_iso(),
        "name": args.name,
        "target_ip": args.target,
        "objects": {},
    }

    missing_count = 0
    with EchonetClient(local_ip=args.local_ip, timeout=1.5, min_interval=0.03) as client:
        for eoj_str, epcs in plan:
            eoj = parse_eoj(eoj_str)
            obj_vals: dict[str, str] = {}
            for epc in epcs:
                edt = client.get_property(args.target, eoj, epc)
                if edt is None:
                    missing_count += 1
                    continue
                obj_vals[f"0x{epc:02X}"] = edt.hex().upper()
            snap["objects"][eoj_str] = dict(sorted(obj_vals.items(), key=lambda kv: int(kv[0], 16)))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{args.name}.json"
    out_path.write_text(json.dumps(snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    _print_summary(snap)
    if missing_count:
        print(f"\n(Note: {missing_count} EPC(s) returned None/timeout.)")
    print(f"Saved snapshot: {out_path}")

    if args.diff_from:
        old_path = Path(args.diff_from)
        if not old_path.exists():
            print(f"ERROR: --diff-from file not found: {old_path}", file=sys.stderr)
            return 1
        old_snap = json.loads(old_path.read_text(encoding="utf-8"))
        _print_diff(old_snap, snap)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
