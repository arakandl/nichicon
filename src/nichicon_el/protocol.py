"""ECHONET Lite frame encoding, decoding, and standard payload helpers."""

from __future__ import annotations

from dataclasses import dataclass
import struct

EHD1 = 0x10
EHD2 = 0x81  # Format 1 (specified message format)
ECHONET_PORT = 3610
MULTICAST_ADDR = "224.0.23.0"

CONTROLLER_EOJ: tuple[int, int, int] = (0x05, 0xFF, 0x01)
NODE_PROFILE_EOJ: tuple[int, int, int] = (0x0E, 0xF0, 0x01)

# ESV codes
SETI = 0x60
SETC = 0x61
GET = 0x62
INF_REQ = 0x63
SETGET = 0x6E

SET_RES = 0x71
GET_RES = 0x72
INF = 0x73
INFC = 0x74
INFC_RES = 0x7A
SETGET_RES = 0x7E

SETI_SNA = 0x50
SETC_SNA = 0x51
GET_SNA = 0x52
INF_SNA = 0x53
SETGET_SNA = 0x5E

_ESV_NAMES: dict[int, str] = {
    SETI: "SetI",
    SETC: "SetC",
    GET: "Get",
    INF_REQ: "INF_REQ",
    SETGET: "SetGet",
    SET_RES: "Set_Res",
    GET_RES: "Get_Res",
    INF: "INF",
    INFC: "INFC",
    INFC_RES: "INFC_Res",
    SETGET_RES: "SetGet_Res",
    SETI_SNA: "SetI_SNA",
    SETC_SNA: "SetC_SNA",
    GET_SNA: "Get_SNA",
    INF_SNA: "INF_SNA",
    SETGET_SNA: "SetGet_SNA",
}

EOJ = tuple[int, int, int]


def esv_name(esv: int) -> str:
    """Return human-readable ESV name."""
    return _ESV_NAMES.get(esv, f"0x{esv:02X}")


def format_eoj(eoj: EOJ) -> str:
    """Format an EOJ tuple as 6-character uppercase hex (e.g. '027D01')."""
    return f"{eoj[0]:02X}{eoj[1]:02X}{eoj[2]:02X}"


def parse_eoj(text: str) -> EOJ:
    """Parse a 6-character hex string (with optional 0x prefix) into an EOJ tuple."""
    cleaned = text.strip().removeprefix("0x").removeprefix("0X")
    if len(cleaned) != 6:
        raise ValueError(f"Expected 6 hex digits for EOJ, got {text!r}")
    raw = bytes.fromhex(cleaned)
    return (raw[0], raw[1], raw[2])


@dataclass(frozen=True)
class Property:
    epc: int
    edt: bytes = b""

    @property
    def pdc(self) -> int:
        return len(self.edt)


@dataclass(frozen=True)
class Frame:
    tid: int
    seoj: EOJ
    deoj: EOJ
    esv: int
    properties: list[Property]


def encode_frame(frame: Frame) -> bytes:
    """Encode an ECHONET Lite Format 1 frame into UDP payload bytes."""
    if not (0 <= frame.tid <= 0xFFFF):
        raise ValueError(f"TID out of range: {frame.tid}")
    if len(frame.properties) > 255:
        raise ValueError(f"Too many properties: {len(frame.properties)}")

    out = bytearray()
    out.append(EHD1)
    out.append(EHD2)
    out.extend(struct.pack("!H", frame.tid))
    out.extend(frame.seoj)
    out.extend(frame.deoj)
    out.append(frame.esv)
    out.append(len(frame.properties))
    for prop in frame.properties:
        if not (0 <= prop.epc <= 0xFF):
            raise ValueError(f"EPC out of range: {prop.epc}")
        if len(prop.edt) > 0xFF:
            raise ValueError(f"EDT too long ({len(prop.edt)} bytes) for EPC 0x{prop.epc:02X}")
        out.append(prop.epc)
        out.append(len(prop.edt))
        out.extend(prop.edt)
    return bytes(out)


def decode_frame(data: bytes) -> Frame:
    """Decode an ECHONET Lite Format 1 frame from UDP payload bytes."""
    if len(data) < 12:
        raise ValueError(f"Frame too short ({len(data)} bytes; minimum 12)")
    if data[0] != EHD1 or data[1] != EHD2:
        raise ValueError(
            f"Unsupported ECHONET Lite header: EHD1=0x{data[0]:02X}, EHD2=0x{data[1]:02X}"
        )

    tid = struct.unpack("!H", data[2:4])[0]
    seoj: EOJ = (data[4], data[5], data[6])
    deoj: EOJ = (data[7], data[8], data[9])
    esv = data[10]
    opc = data[11]

    props: list[Property] = []
    offset = 12
    for idx in range(opc):
        if offset + 2 > len(data):
            raise ValueError(
                f"Truncated frame at property {idx}/{opc} (offset {offset}, len {len(data)})"
            )
        epc = data[offset]
        pdc = data[offset + 1]
        offset += 2
        if offset + pdc > len(data):
            raise ValueError(
                f"Truncated EDT for EPC 0x{epc:02X}: need {pdc} bytes, have {len(data) - offset}"
            )
        edt = data[offset : offset + pdc]
        offset += pdc
        props.append(Property(epc=epc, edt=edt))

    if offset != len(data):
        raise ValueError(f"Unexpected trailing bytes: {len(data) - offset}")

    return Frame(tid=tid, seoj=seoj, deoj=deoj, esv=esv, properties=props)


def parse_property_map(edt: bytes) -> list[int]:
    """Decode an ECHONET Lite property map (EPC 0x9D / 0x9E / 0x9F).

    - Format 1 (count < 16): edt[0] = count, edt[1:1+count] = raw EPC values.
    - Format 2 (count >= 16): edt[0] = count, edt[1:17] = 16-byte bitmap where
      byte index i (0..15) is the lower nibble and bit j (0..7) corresponds to
      upper nibble (0x8 + j), so EPC = ((0x8 + j) << 4) | i.
    """
    if not edt:
        return []
    count = edt[0]
    if count == 0:
        return []
    if count < 16:
        if len(edt) < 1 + count:
            raise ValueError(
                f"Property map format 1 too short: count={count}, len={len(edt)}"
            )
        return sorted(edt[1 : 1 + count])

    if len(edt) < 17:
        raise ValueError(f"Property map format 2 requires 17 bytes, got {len(edt)}")
    bitmap = edt[1:17]
    epcs: list[int] = []
    for i in range(16):
        byte = bitmap[i]
        for j in range(8):
            if (byte >> j) & 1:
                epcs.append(((0x8 + j) << 4) | i)
    return sorted(epcs)


def parse_instance_list(edt: bytes) -> list[EOJ]:
    """Decode Node Profile self-node instance list S (EPC 0xD6)."""
    if not edt:
        return []
    count = edt[0]
    expected_len = 1 + count * 3
    if len(edt) < expected_len:
        raise ValueError(
            f"Instance list too short: count={count}, expected >= {expected_len}, got {len(edt)}"
        )
    instances: list[EOJ] = []
    for idx in range(count):
        base = 1 + idx * 3
        instances.append((edt[base], edt[base + 1], edt[base + 2]))
    return instances
