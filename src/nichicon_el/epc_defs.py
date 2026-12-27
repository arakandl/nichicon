"""ECHONET Lite class, manufacturer, and EPC definitions & safe decoders."""

from __future__ import annotations

import struct
from typing import Callable

from .protocol import format_eoj, parse_instance_list, parse_property_map

CLASS_NAMES: dict[tuple[int, int], str] = {
    (0x0E, 0xF0): "Node Profile",
    (0x02, 0x79): "Residential Solar PV",
    (0x02, 0x7D): "Storage Battery",
    (0x02, 0x7E): "EV Charger/Discharger (V2H)",
    (0x02, 0x87): "Distribution Board Metering",
    (0x02, 0x88): "Low-Voltage Smart Meter",
    (0x02, 0xA5): "Multi-input PCS",
    (0x05, 0xFF): "Controller",
}

MANUFACTURER_CODES: dict[int, str] = {
    0x00000B: "Panasonic",
    0x00006C: "Nichicon Corporation",
}

# Common super-class EPC names (0x80 - 0x9F)
SUPER_CLASS_NAMES: dict[int, str] = {
    0x80: "Operation status",
    0x81: "Installation location",
    0x82: "Standard version",
    0x83: "Identification number",
    0x84: "Measured instantaneous power consumption",
    0x85: "Measured cumulative power consumption",
    0x86: "Manufacturer's fault code",
    0x87: "Current limit setting",
    0x88: "Fault status",
    0x89: "Fault description",
    0x8A: "Manufacturer code",
    0x8B: "Business facility code",
    0x8C: "Product code",
    0x8D: "Production number",
    0x8E: "Production date",
    0x8F: "Power-saving operation setting",
    0x93: "Remote control setting",
    0x97: "Current time setting",
    0x98: "Current date setting",
    0x99: "Power limit setting",
    0x9A: "Cumulative operating time",
    0x9D: "Status change announcement property map",
    0x9E: "Set property map",
    0x9F: "Get property map",
}

CLASS_EPC_NAMES: dict[tuple[int, int], dict[int, str]] = {
    (0x0E, 0xF0): {
        0xBF: "Unique identifier data",
        0xD3: "Number of self-node instances",
        0xD4: "Number of self-node classes",
        0xD5: "Instance list notification",
        0xD6: "Self-node instance list S",
        0xD7: "Self-node class list S",
    },
    (0x02, 0x79): {
        0xA0: "Output power control setting 1",
        0xA1: "Output power control setting 2",
        0xA2: "Purchase/sale contract type",
        0xB0: "Output power restraint status",
        0xB1: "Output power restraint control setting",
        0xB2: "Output power restraint status (extended)",
        0xB4: "Upper limit clipped generation power",
        0xC0: "Operation power factor setting value",
        0xC1: "FIT contract type",
        0xC2: "Self-consumption type",
        0xD0: "System interconnection status",
        0xD1: "Output power restraint status (legacy)",
        0xE0: "Measured instantaneous amount of electricity generated",
        0xE1: "Measured cumulative amount of electricity generated",
        0xE2: "Resetting cumulative amount of electricity generated",
        0xE3: "Measured cumulative amount of electricity sold",
        0xE4: "Resetting cumulative amount of electricity sold",
        0xE5: "Power generation output limit setting 1",
        0xE6: "Power generation output limit setting 2",
        0xE7: "Limit setting for amount of electricity sold",
        0xE8: "Rated power generation output (grid-interconnected)",
        0xE9: "Rated power generation output (independent)",
    },
    (0x02, 0x7D): {
        0xA0: "AC effective capacity (charging)",
        0xA1: "AC effective capacity (discharging)",
        0xA2: "AC chargeable capacity",
        0xA3: "AC dischargeable capacity",
        0xA4: "AC chargeable electric energy",
        0xA5: "AC dischargeable electric energy",
        0xA6: "AC charge upper limit setting",
        0xA7: "AC discharge lower limit setting",
        0xA8: "AC measured cumulative charging electric energy",
        0xA9: "AC measured cumulative discharging electric energy",
        0xAA: "AC charge amount setting value",
        0xAB: "AC discharge amount setting value",
        0xC1: "Charging method",
        0xC2: "Discharging method",
        0xC7: "AC rated electric energy",
        0xC8: "Minimum/maximum charging electric power",
        0xC9: "Minimum/maximum discharging electric power",
        0xCA: "Minimum/maximum charging current",
        0xCB: "Minimum/maximum discharging current",
        0xCC: "Re-interconnection permission setting",
        0xCD: "Operation permission setting",
        0xCE: "Independent operation permission setting",
        0xCF: "Working operation status",
        0xD0: "Rated electric energy",
        0xD1: "Rated capacity",
        0xD2: "Rated voltage",
        0xD3: "Measured instantaneous charging/discharging electric power",
        0xD4: "Measured instantaneous charging/discharging current",
        0xD5: "Measured instantaneous charging/discharging voltage",
        0xD6: "Measured cumulative discharging electric energy",
        0xD7: "Resetting cumulative discharging electric energy",
        0xD8: "Measured cumulative charging electric energy",
        0xD9: "Resetting cumulative charging electric energy",
        0xDA: "Operation mode setting",
        0xDB: "System interconnection status",
        0xDC: "Minimum/maximum charging power (independent)",
        0xDD: "Minimum/maximum discharging power (independent)",
        0xDE: "Minimum/maximum charging current (independent)",
        0xDF: "Minimum/maximum discharging current (independent)",
        0xE0: "Charging/discharging amount setting 1",
        0xE1: "Charging/discharging amount setting 2",
        0xE2: "Remaining stored electricity 1 (Wh)",
        0xE3: "Remaining stored electricity 2 (0.1Ah)",
        0xE4: "Remaining stored electricity 3 (SOC %)",
        0xE5: "Battery health state (SOH %)",
        0xE6: "Battery type",
        0xE7: "Charging amount setting 1",
        0xE8: "Discharging amount setting 1",
        0xE9: "Charging amount setting 2",
        0xEA: "Discharging amount setting 2",
        0xEB: "Charging electric power setting",
        0xEC: "Discharging electric power setting",
        0xED: "Charging current setting",
        0xEE: "Discharging current setting",
        0xEF: "Rated voltage (independent)",
        0xF0: "Vendor: Operation mode (1=sell, 2=green, 3=charge, 4=discharge, 5=standby, 7=EV)",
        0xF2: "Vendor: Battery discharge lower limit (%)",
        0xF4: "Vendor: Active mode & charge/discharge schedules (21B)",
        0xF5: "Vendor: Power balance [grid, load, ext_pv, N/A] (W)",
        0xF8: "Vendor: Mode & charge/discharge schedule (ESS-T3FS 9B)",
    },
    (0x02, 0x7E): {
        0xC0: "Dischargeable capacity of vehicle mounted battery",
        0xC1: "Dischargeable remaining capacity of vehicle mounted battery 1",
        0xC2: "Dischargeable remaining capacity of vehicle mounted battery 2",
        0xC3: "Dischargeable remaining capacity of vehicle mounted battery 3",
        0xC4: "Vehicle mounted battery remaining capacity 1",
        0xC5: "Maximum chargeable capacity",
        0xC6: "Maximum dischargeable capacity",
        0xC7: "Vehicle connection and chargeable/dischargeable status",
        0xC8: "Minimum/maximum charging electric power",
        0xC9: "Minimum/maximum discharging electric power",
        0xCA: "Minimum/maximum charging current",
        0xCB: "Minimum/maximum discharging current",
        0xCC: "Charger/discharger type",
        0xCD: "Vehicle connection confirmation",
        0xCE: "Vehicle mounted battery remaining capacity (SOC %)",
        0xCF: "Working operation status",
        0xD0: "Used capacity of vehicle mounted battery 1",
        0xD1: "Used capacity of vehicle mounted battery 2",
        0xD2: "Rated voltage (independent)",
        0xD3: "Measured instantaneous charging/discharging electric power",
        0xD4: "Measured instantaneous charging/discharging current",
        0xD5: "Measured instantaneous charging/discharging voltage",
        0xD6: "Measured cumulative discharging electric energy",
        0xD7: "Resetting cumulative discharging electric energy",
        0xD8: "Measured cumulative charging electric energy",
        0xD9: "Resetting cumulative charging electric energy",
        0xDA: "Operation mode setting",
        0xDB: "System interconnection status",
        0xE2: "Remaining stored electricity 1 (Wh)",
        0xE3: "Remaining stored electricity 2",
        0xE4: "Remaining stored electricity 3 (SOC %)",
        0xE5: "Charging amount setting 1",
        0xE6: "Vehicle ID",
        0xE7: "Charging amount setting 2",
        0xE8: "Discharging amount setting 1",
        0xE9: "Discharging amount setting 2",
        0xEA: "Charge/discharge amount setting",
        0xEB: "Charging electric power setting",
        0xEC: "Discharging electric power setting",
        0xED: "Charging current setting",
        0xEE: "Discharging current setting",
        0xEF: "Rated voltage",
    },
    (0x02, 0xA5): {
        0xC0: "Input power source type",
        0xD0: "System interconnection status",
        0xE0: "Measured cumulative PCS input/import energy (Wh)",
        0xE3: "Measured cumulative PCS output/export energy (Wh)",
        0xE7: "Measured instantaneous PCS net AC power (W, neg=output)",
        0xE8: "Connected sub-system list",
        0xF5: "Vendor: Power balance [grid, load, ext_pv, N/A] (W)",
        0xF6: "Vendor: Cumulative energies incl. sold energy (Wh)",
    },
}

_BATTERY_MODES: dict[int, str] = {
    0x41: "Rapid charge",
    0x42: "Charge",
    0x43: "Discharge",
    0x44: "Standby",
    0x45: "Test",
    0x46: "Automatic",
    0x47: "Restart",
    0x48: "Capacity recalculation",
    0x49: "Idle",
    0x40: "Other",
}

_INTERCONNECTION_STATES: dict[int, str] = {
    0x00: "System interconnected (reverse power flow acceptable)",
    0x01: "Independent",
    0x02: "System interconnected (reverse power flow not acceptable)",
}

_EV_CONN_STATUS: dict[int, str] = {
    0x30: "Not connected",
    0x40: "Connected (neither chargeable nor dischargeable)",
    0x41: "Connected (chargeable)",
    0x42: "Connected (dischargeable)",
    0x43: "Connected (chargeable & dischargeable)",
}

_NICHICON_VENDOR_MODES: dict[int, str] = {
    0x01: "Sell priority (売電モード)",
    0x02: "Green / Self-consumption (グリーンモード)",
    0x03: "Battery charge (蓄電池充電)",
    0x04: "Battery discharge (強制放電)",
    0x05: "Standby (待機)",
    0x07: "EV mode / Vehicle charge / Ext charge (EV系)",
}

_BATTERY_TYPES: dict[int, str] = {
    0x00: "Unknown",
    0x01: "Lead-acid",
    0x02: "Ni-MH",
    0x03: "Ni-Cd",
    0x04: "Lithium-ion",
    0x05: "Zinc-air",
    0x06: "Sodium-sulfur",
}


def class_name(class_code: tuple[int, int]) -> str:
    return CLASS_NAMES.get(class_code, f"Class 0x{class_code[0]:02X}{class_code[1]:02X}")


def manufacturer_name(code: int) -> str:
    return MANUFACTURER_CODES.get(code, f"Unknown (0x{code:06X})")


def epc_name(class_code: tuple[int, int], epc: int) -> str:
    if epc in SUPER_CLASS_NAMES:
        return SUPER_CLASS_NAMES[epc]
    class_map = CLASS_EPC_NAMES.get(class_code, {})
    if epc in class_map:
        return class_map[epc]
    if 0xF0 <= epc <= 0xFF:
        return f"Vendor-specific 0x{epc:02X}"
    return f"EPC 0x{epc:02X}"


def _decode_ascii(edt: bytes) -> str | None:
    stripped = edt.rstrip(b"\x00 ")
    if not stripped:
        return None
    if all(0x20 <= b <= 0x7E for b in stripped):
        return stripped.decode("ascii")
    return None


def _u8(edt: bytes, fmt: str = "{}") -> str | None:
    return fmt.format(edt[0]) if len(edt) == 1 else None


def _u16(edt: bytes, fmt: str = "{}") -> str | None:
    return fmt.format(struct.unpack("!H", edt)[0]) if len(edt) == 2 else None


def _i16(edt: bytes, scale: float = 1.0, unit: str = "") -> str | None:
    if len(edt) != 2:
        return None
    val = struct.unpack("!h", edt)[0] * scale
    return f"{val:g}{unit}"


def _u32(edt: bytes, unit: str = "") -> str | None:
    if len(edt) != 4:
        return None
    return f"{struct.unpack('!I', edt)[0]}{unit}"


def _i32(edt: bytes, unit: str = "") -> str | None:
    if len(edt) != 4:
        return None
    return f"{struct.unpack('!i', edt)[0]}{unit}"


def _decode_nichicon_f4(edt: bytes) -> str | None:
    if len(edt) != 21 or edt[0] != 0x00 or edt[2] != 0x02:
        return None
    active_mode = edt[1]
    active_label = _NICHICON_VENDOR_MODES.get(active_mode, f"mode={active_mode}")
    parts: list[str] = [f"active={active_label}"]
    for offset in (3, 12):
        chunk = edt[offset : offset + 9]
        sched = _decode_nichicon_f8(chunk)
        if sched is None:
            return None
        parts.append(f"[{sched}]")
    return ", ".join(parts)


def _decode_nichicon_f5(edt: bytes) -> str | None:
    if len(edt) != 16:
        return None
    grid_w, load_w, ext_pv_w, fourth = struct.unpack("!4i", edt)
    grid_label = f"sell {grid_w} W" if grid_w >= 0 else f"buy {-grid_w} W"
    parts = [f"grid={grid_w} W ({grid_label})", f"load={load_w} W", f"ext_pv={ext_pv_w} W"]
    if fourth != 0x7FFFFFFF:
        parts.append(f"slot4={fourth}")
    return ", ".join(parts)


def _decode_nichicon_f6(edt: bytes) -> str | None:
    if len(edt) < 8:
        return None
    val0, sold_wh = struct.unpack("!II", edt[0:8])
    return f"val0={val0}, sold={sold_wh} Wh"


def _decode_nichicon_f8(edt: bytes) -> str | None:
    if len(edt) != 9:
        return None
    mode = edt[0]
    ch_sh, ch_sm, ch_eh, ch_em, di_sh, di_sm, di_eh, di_em = edt[1:9]
    if not all(h <= 23 for h in (ch_sh, ch_eh, di_sh, di_eh)):
        return None
    if not all(m <= 59 for m in (ch_sm, ch_em, di_sm, di_em)):
        return None
    mode_label = _NICHICON_VENDOR_MODES.get(mode, f"mode={mode}")
    return (
        f"{mode_label}, charge {ch_sh:02d}:{ch_sm:02d}-{ch_eh:02d}:{ch_em:02d}, "
        f"discharge {di_sh:02d}:{di_sm:02d}-{di_eh:02d}:{di_em:02d}"
    )


def _decode_super(epc: int, edt: bytes) -> str | None:
    if epc == 0x80 and len(edt) == 1:
        return {0x30: "ON", 0x31: "OFF"}.get(edt[0], f"0x{edt[0]:02X}")
    if epc == 0x82 and len(edt) == 4:
        rel = chr(edt[2]) if 0x20 <= edt[2] <= 0x7E else f"0x{edt[2]:02X}"
        return f"Release {rel} (raw {edt.hex().upper()})"
    if epc == 0x88 and len(edt) == 1:
        return {0x41: "Fault occurred", 0x42: "No fault"}.get(edt[0], f"0x{edt[0]:02X}")
    if epc == 0x8A and len(edt) == 3:
        code = int.from_bytes(edt, "big")
        return f"{manufacturer_name(code)} (0x{code:06X})"
    if epc in (0x8C, 0x8D):
        return _decode_ascii(edt)
    if epc == 0x8E and len(edt) == 4:
        year = struct.unpack("!H", edt[0:2])[0]
        return f"{year:04d}-{edt[2]:02d}-{edt[3]:02d}"
    if epc in (0x9D, 0x9E, 0x9F):
        try:
            epcs = parse_property_map(edt)
        except ValueError:
            return None
        return ", ".join(f"0x{e:02X}" for e in epcs) if epcs else "(empty)"
    return None


def _decode_node_profile(epc: int, edt: bytes) -> str | None:
    if epc in (0xD3, 0xD4):
        if len(edt) == 3:
            return str(int.from_bytes(edt, "big"))
        if len(edt) == 1:
            return str(edt[0])
    if epc in (0xD5, 0xD6):
        try:
            eojs = parse_instance_list(edt)
        except ValueError:
            return None
        return ", ".join(f"0x{format_eoj(e)} ({class_name(e[:2])})" for e in eojs)
    if epc == 0xD7 and edt:
        count = edt[0]
        if len(edt) >= 1 + count * 2:
            classes = [(edt[1 + i * 2], edt[2 + i * 2]) for i in range(count)]
            return ", ".join(f"0x{c[0]:02X}{c[1]:02X} ({class_name(c)})" for c in classes)
    return None


def _decode_solar(epc: int, edt: bytes) -> str | None:
    if epc == 0xD0 and len(edt) == 1:
        return _INTERCONNECTION_STATES.get(edt[0], f"0x{edt[0]:02X}")
    if epc == 0xE0:
        return _u16(edt, "{} W")
    if epc in (0xE1, 0xE3):
        return _u32(edt, " Wh")
    if epc in (0xE8, 0xE9):
        return _u16(edt, "{} W")
    if epc == 0xF5:
        return _decode_nichicon_f5(edt)
    return None


def _decode_battery(epc: int, edt: bytes) -> str | None:
    if epc in (0xCF, 0xDA) and len(edt) == 1:
        return _BATTERY_MODES.get(edt[0], f"0x{edt[0]:02X}")
    if epc == 0xDB and len(edt) == 1:
        return _INTERCONNECTION_STATES.get(edt[0], f"0x{edt[0]:02X}")
    if epc in (0xD0, 0xD6, 0xD8, 0xE2):
        return _u32(edt, " Wh")
    if epc == 0xD1:
        return _u32(edt, " Ah")
    if epc in (0xD2, 0xD5, 0xEF):
        return _u16(edt, "{} V")
    if epc == 0xD3:
        return _i32(edt, " W")
    if epc == 0xD4:
        return _i16(edt, scale=0.1, unit=" A")
    if epc == 0xE3 and len(edt) == 2:
        return f"{struct.unpack('!H', edt)[0] * 0.1:.1f} Ah"
    if epc in (0xE4, 0xE5):
        return _u8(edt, "{} %")
    if epc == 0xE6 and len(edt) == 1:
        return _BATTERY_TYPES.get(edt[0], f"0x{edt[0]:02X}")
    if epc == 0xF0 and len(edt) == 1:
        return _NICHICON_VENDOR_MODES.get(edt[0], f"Vendor mode {edt[0]} (0x{edt[0]:02X})")
    if epc == 0xF2:
        return _u8(edt, "{} %")
    if epc == 0xF4:
        return _decode_nichicon_f4(edt)
    if epc == 0xF5:
        return _decode_nichicon_f5(edt)
    if epc == 0xF8:
        return _decode_nichicon_f8(edt)
    return None


def _decode_ev(epc: int, edt: bytes) -> str | None:
    if epc == 0xC7 and len(edt) == 1:
        return _EV_CONN_STATUS.get(edt[0], f"0x{edt[0]:02X}")
    if epc in (0xCF, 0xDA) and len(edt) == 1:
        return _BATTERY_MODES.get(edt[0], f"0x{edt[0]:02X}")
    if epc == 0xDB and len(edt) == 1:
        return _INTERCONNECTION_STATES.get(edt[0], f"0x{edt[0]:02X}")
    if epc in (0xC0, 0xC1, 0xC5, 0xC6, 0xD0, 0xD6, 0xD8, 0xE2):
        return _u32(edt, " Wh")
    if epc in (0xD2, 0xD5, 0xEF):
        return _u16(edt, "{} V")
    if epc == 0xD3:
        return _i32(edt, " W")
    if epc == 0xD4:
        return _i16(edt, scale=0.1, unit=" A")
    if epc in (0xC2, 0xC3, 0xCE, 0xE4):
        return _u8(edt, "{} %")
    if epc == 0xF0 and len(edt) == 1:
        return _NICHICON_VENDOR_MODES.get(edt[0], f"Vendor mode {edt[0]} (0x{edt[0]:02X})")
    if epc == 0xF5:
        return _decode_nichicon_f5(edt)
    if epc == 0xF8:
        return _decode_nichicon_f8(edt)
    return None


def _decode_multi_pcs(epc: int, edt: bytes) -> str | None:
    if epc == 0xD0 and len(edt) == 1:
        return _INTERCONNECTION_STATES.get(edt[0], f"0x{edt[0]:02X}")
    if epc in (0xE0, 0xE3):
        return _u32(edt, " Wh")
    if epc == 0xE7:
        return _i32(edt, " W")
    if epc == 0xE8:
        try:
            eojs = parse_instance_list(edt)
        except ValueError:
            return None
        return ", ".join(f"0x{format_eoj(e)} ({class_name(e[:2])})" for e in eojs)
    if epc == 0xF5:
        return _decode_nichicon_f5(edt)
    if epc == 0xF6:
        return _decode_nichicon_f6(edt)
    if epc == 0xF0 and len(edt) == 1:
        return _NICHICON_VENDOR_MODES.get(edt[0], f"Vendor mode {edt[0]} (0x{edt[0]:02X})")
    if epc == 0xF8:
        return _decode_nichicon_f8(edt)
    return None


_CLASS_DECODERS: dict[tuple[int, int], Callable[[int, bytes], str | None]] = {
    (0x0E, 0xF0): _decode_node_profile,
    (0x02, 0x79): _decode_solar,
    (0x02, 0x7D): _decode_battery,
    (0x02, 0x7E): _decode_ev,
    (0x02, 0xA5): _decode_multi_pcs,
}


def decode_epc(class_code: tuple[int, int], epc: int, edt: bytes) -> dict[str, str]:
    """Safely decode an EPC payload, always preserving raw hex."""
    raw_hex = edt.hex().upper()
    name = epc_name(class_code, epc)
    decoded: str | None = None

    if 0x80 <= epc <= 0x9F:
        decoded = _decode_super(epc, edt)
    if decoded is None:
        decoder = _CLASS_DECODERS.get(class_code)
        if decoder is not None:
            try:
                decoded = decoder(epc, edt)
            except (struct.error, ValueError):
                decoded = None
    if decoded is None:
        ascii_hint = _decode_ascii(edt)
        if ascii_hint is not None and len(edt) >= 3:
            decoded = f"raw (ascii: {ascii_hint!r})"
        else:
            decoded = f"0x{raw_hex}" if raw_hex else "(empty)"

    return {"name": name, "raw_hex": raw_hex, "decoded": decoded}
