#!/usr/bin/env python3
"""Strictly read-only ECHONET Lite discovery & property dumper for ESS-T3."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any

from nichicon_app.config import load_dotenv
from nichicon_el import (
    NODE_PROFILE_EOJ,
    EchonetClient,
    class_name,
    decode_epc,
    format_eoj,
    parse_instance_list,
    parse_property_map,
)

NODE_PROFILE_EPCS = [
    0x80, 0x82, 0x83, 0x8A,
    0xD3, 0xD4, 0xD5, 0xD6, 0xD7,
    0x9D, 0x9E, 0x9F,
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _dump_object(
    client: EchonetClient,
    target_ip: str,
    eoj: tuple[int, int, int],
    probe_vendor: bool,
) -> dict[str, Any]:
    cls = (eoj[0], eoj[1])
    eoj_str = format_eoj(eoj)
    print(f"Querying {eoj_str} ({class_name(cls)})...")

    inf_raw = client.get_property(target_ip, eoj, 0x9D)
    set_raw = client.get_property(target_ip, eoj, 0x9E)
    get_raw = client.get_property(target_ip, eoj, 0x9F)

    inf_map = parse_property_map(inf_raw) if inf_raw else []
    set_map = parse_property_map(set_raw) if set_raw else []
    get_map = parse_property_map(get_raw) if get_raw else []

    inf_set = set(inf_map)
    set_set = set(set_map)
    get_set = set(get_map)

    properties: dict[str, dict[str, Any]] = {}

    for epc in get_map:
        edt = client.get_property(target_ip, eoj, epc)
        if edt is None:
            properties[f"0x{epc:02X}"] = {
                "epc": f"0x{epc:02X}",
                "in_get_map": True,
                "in_set_map": epc in set_set,
                "in_inf_map": epc in inf_set,
                "status": "no_response_or_empty",
                "name": decode_epc(cls, epc, b"")["name"],
                "raw_hex": "",
                "decoded": "(Get_SNA / timeout / empty)",
            }
            continue
        info = decode_epc(cls, epc, edt)
        properties[f"0x{epc:02X}"] = {
            "epc": f"0x{epc:02X}",
            "in_get_map": True,
            "in_set_map": epc in set_set,
            "in_inf_map": epc in inf_set,
            "status": "ok",
            "name": info["name"],
            "raw_hex": info["raw_hex"],
            "decoded": info["decoded"],
        }

    vendor_probed_found: list[str] = []
    if probe_vendor:
        for epc in range(0xF0, 0x100):
            if epc in get_set:
                continue
            edt = client.get_property(target_ip, eoj, epc, retries=1)
            if edt is not None:
                info = decode_epc(cls, epc, edt)
                key = f"0x{epc:02X}"
                vendor_probed_found.append(key)
                properties[key] = {
                    "epc": key,
                    "in_get_map": False,
                    "in_set_map": epc in set_set,
                    "in_inf_map": epc in inf_set,
                    "status": "ok_unlisted",
                    "name": info["name"],
                    "raw_hex": info["raw_hex"],
                    "decoded": info["decoded"],
                }

    return {
        "eoj": eoj_str,
        "class_code": f"0x{cls[0]:02X}{cls[1]:02X}",
        "class_name": class_name(cls),
        "instance": eoj[2],
        "get_map": [f"0x{e:02X}" for e in get_map],
        "set_map": [f"0x{e:02X}" for e in set_map],
        "inf_map": [f"0x{e:02X}" for e in inf_map],
        "vendor_probed_found": vendor_probed_found,
        "properties": dict(sorted(properties.items(), key=lambda kv: int(kv[0], 16))),
    }


def _render_markdown(snapshot: dict[str, Any]) -> str:
    lines: list[str] = [
        "# ESS-T3 Read-Only ECHONET Lite Discovery Report",
        "",
        f"- **Timestamp**: `{snapshot['timestamp']}`",
        f"- **Target**: `{snapshot['target_ip']}:3610`",
        f"- **Local Interface IP**: `{snapshot['local_ip']}`",
        f"- **Passive Listen Duration**: `{snapshot['listen_sec']} s`",
        f"- **Vendor EPC Probing (`0xF0`–`0xFF`)**: `{snapshot['probe_vendor']}`",
        "",
        "## 1. Passive Multicast Listen Summary",
        "",
    ]

    passive = snapshot["passive_packets"]
    if not passive:
        lines.append(
            f"No ECHONET Lite multicast/broadcast packets observed during the {snapshot['listen_sec']} s passive window."
        )
    else:
        src_ips = sorted({p["src_ip"] for p in passive})
        lines.append(
            f"Captured **{len(passive)}** packet(s) from source IP(s): "
            + ", ".join(f"`{ip}`" for ip in src_ips)
        )
        lines.append("")
        lines.append("| Time | Src IP | SEOJ | DEOJ | ESV | Properties |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for pkt in passive[:100]:
            props_str = ", ".join(f"{p['epc']}={p['edt']}" for p in pkt["properties"])
            lines.append(
                f"| `{pkt['timestamp']}` | `{pkt['src_ip']}` | `{pkt['seoj']}` | "
                f"`{pkt['deoj']}` | `{pkt['esv_name']}` (`{pkt['esv']}`) | `{props_str}` |"
            )

    extra_traffic = snapshot.get("background_traffic_during_query", [])
    if extra_traffic:
        other_ips = sorted({p["src_ip"] for p in extra_traffic})
        lines.extend([
            "",
            f"Additionally observed **{len(extra_traffic)}** unrelated packet(s) during active read-only polling from: "
            + ", ".join(f"`{ip}`" for ip in other_ips),
        ])

    lines.extend(["", "## 2. Node Profile (`0EF001`) Summary", ""])
    lines.append("| EPC | Name | Raw Hex | Decoded |")
    lines.append("| --- | --- | --- | --- |")
    for epc_key, info in snapshot["node_profile"].items():
        lines.append(
            f"| `{epc_key}` | {info['name']} | `{info['raw_hex']}` | {info['decoded']} |"
        )

    lines.extend(["", "## 3. Discovered Device Objects", ""])
    if not snapshot["objects"]:
        lines.append("No device objects discovered.")
    else:
        for obj in snapshot["objects"]:
            lines.append(f"- **`0x{obj['eoj']}`** — {obj['class_name']} "
                         f"(Get: {len(obj['get_map'])}, Set: {len(obj['set_map'])}, Inf: {len(obj['inf_map'])}, "
                         f"Unlisted vendor found: {len(obj['vendor_probed_found'])})")

    for obj in snapshot["objects"]:
        lines.extend([
            "",
            f"### Object `0x{obj['eoj']}` — {obj['class_name']}",
            "",
            f"- **Get map (`0x9F`)**: {', '.join(f'`{e}`' for e in obj['get_map']) or '(empty)'}",
            f"- **Set map (`0x9E`)**: {', '.join(f'`{e}`' for e in obj['set_map']) or '(empty)'}",
            f"- **Inf map (`0x9D`)**: {', '.join(f'`{e}`' for e in obj['inf_map']) or '(empty)'}",
            "",
            "| EPC | Flags (G/S/I) | Name | Raw Hex | Decoded |",
            "| --- | --- | --- | --- | --- |",
        ])
        for epc_key, info in obj["properties"].items():
            flags = "".join([
                "G" if info["in_get_map"] else ("g*" if info["status"] == "ok_unlisted" else "-"),
                "S" if info["in_set_map"] else "-",
                "I" if info["in_inf_map"] else "-",
            ])
            raw_cell = f"`{info['raw_hex']}`" if info["raw_hex"] else ""
            decoded_cell = info["decoded"].replace("|", "\\|")
            lines.append(
                f"| `{epc_key}` | `{flags}` | {info['name']} | {raw_cell} | {decoded_cell} |"
            )

    lines.extend([
        "",
        "## 4. Highlights: Set-able EPCs (`0x9E`) & Vendor EPCs (`0xF0`–`0xFF`)",
        "",
        "### Set-able EPCs",
        "",
    ])
    any_set = False
    for obj in snapshot["objects"]:
        if obj["set_map"]:
            any_set = True
            items = []
            for epc_key in obj["set_map"]:
                p = obj["properties"].get(epc_key)
                name = p["name"] if p else "unknown"
                val = p["decoded"] if p else "(not readable)"
                items.append(f"`{epc_key}` ({name}: {val})")
            lines.append(f"- **`0x{obj['eoj']}` ({obj['class_name']})**: " + ", ".join(items))
    if not any_set:
        lines.append("- None reported.")

    lines.extend(["", "### Vendor EPCs (`0xF0`–`0xFF`)", ""])
    any_vendor = False
    for obj in snapshot["objects"]:
        vendor_props = [
            p for k, p in obj["properties"].items()
            if int(k, 16) >= 0xF0
        ]
        if vendor_props:
            any_vendor = True
            for p in vendor_props:
                listed = "in 0x9F" if p["in_get_map"] else "UNLISTED (probed)"
                set_flag = ", Set-able" if p["in_set_map"] else ""
                lines.append(
                    f"- **`0x{obj['eoj']}` `{p['epc']}`** ({listed}{set_flag}): "
                    f"`{p['raw_hex']}` — {p['decoded']}"
                )
    if not any_vendor:
        lines.append("- None responded.")

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Read-only ECHONET Lite discovery for ESS-T3")
    parser.add_argument("--target", default=os.environ.get("NICHICON_TARGET_IP", ""), help="Target IP address (env: NICHICON_TARGET_IP)")
    parser.add_argument("--local-ip", default=os.environ.get("NICHICON_LOCAL_IP", "0.0.0.0"), help="Local VLAN interface IP (env: NICHICON_LOCAL_IP)")
    parser.add_argument("--listen", type=float, default=10.0, help="Passive multicast listen seconds")
    parser.add_argument(
        "--probe-vendor",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Also issue read-only Get for 0xF0..0xFF even if unlisted in 0x9F",
    )
    parser.add_argument("--out-json", default="data/discovery_snapshot.json")
    parser.add_argument("--out-md", default="docs/discovery_report.md")
    args = parser.parse_args()
    if not args.target:
        parser.error("--target or NICHICON_TARGET_IP in .env is required")

    snapshot: dict[str, Any] = {
        "timestamp": _now_iso(),
        "target_ip": args.target,
        "local_ip": args.local_ip,
        "listen_sec": args.listen,
        "probe_vendor": args.probe_vendor,
        "passive_packets": [],
        "background_traffic_during_query": [],
        "node_profile": {},
        "objects": [],
    }

    with EchonetClient(local_ip=args.local_ip) as client:
        if args.listen > 0:
            print(f"Passive multicast listen on {args.local_ip} (224.0.23.0:3610) for {args.listen:.1f}s...")
            passive = client.passive_listen(args.listen)
            snapshot["passive_packets"] = passive
            print(f"Captured {len(passive)} passive ECHONET Lite packet(s).")
            passive_count = len(client.observed_traffic)
        else:
            passive_count = 0

        print(f"Querying Node Profile 0EF001 on {args.target}:3610 (read-only Get)...")
        d6_raw: bytes | None = None
        for epc in NODE_PROFILE_EPCS:
            edt = client.get_property(args.target, NODE_PROFILE_EOJ, epc)
            if edt is None:
                continue
            if epc == 0xD6:
                d6_raw = edt
            info = decode_epc((0x0E, 0xF0), epc, edt)
            snapshot["node_profile"][f"0x{epc:02X}"] = {
                "epc": f"0x{epc:02X}",
                "name": info["name"],
                "raw_hex": info["raw_hex"],
                "decoded": info["decoded"],
            }

        if not d6_raw:
            print("ERROR: Did not receive instance list (0xD6) from 0EF001.", file=sys.stderr)
            snapshot["background_traffic_during_query"] = client.observed_traffic[passive_count:]
            out_json = Path(args.out_json)
            out_json.parent.mkdir(parents=True, exist_ok=True)
            out_json.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            return 1

        eojs = parse_instance_list(d6_raw)
        print(f"Discovered {len(eojs)} EOJ(s): {', '.join(format_eoj(e) for e in eojs)}")

        for eoj in eojs:
            obj = _dump_object(client, args.target, eoj, probe_vendor=args.probe_vendor)
            snapshot["objects"].append(obj)

        snapshot["background_traffic_during_query"] = client.observed_traffic[passive_count:]

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    out_md = Path(args.out_md)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(_render_markdown(snapshot), encoding="utf-8")

    print(f"Saved JSON snapshot to {out_json}")
    print(f"Saved Markdown report to {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
