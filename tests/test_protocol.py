"""Unit tests for ECHONET Lite frame codec, property maps, and decoders."""

import struct
import unittest

from nichicon_el import (
    CONTROLLER_EOJ,
    GET,
    SETC,
    SETC_SNA,
    SET_RES,
    Frame,
    Property,
    decode_epc,
    decode_frame,
    encode_frame,
    parse_instance_list,
    parse_property_map,
)


class TestProtocol(unittest.TestCase):
    def test_encode_decode_round_trip_single(self):
        frame = Frame(
            tid=0x1234,
            seoj=CONTROLLER_EOJ,
            deoj=(0x02, 0x7D, 0x01),
            esv=GET,
            properties=[Property(epc=0xE4, edt=b"")],
        )
        raw = encode_frame(frame)
        self.assertEqual(decode_frame(raw), frame)

    def test_encode_decode_round_trip_multi(self):
        frame = Frame(
            tid=0xABCD,
            seoj=(0x02, 0x7D, 0x01),
            deoj=CONTROLLER_EOJ,
            esv=0x72,
            properties=[
                Property(epc=0x80, edt=b"\x30"),
                Property(epc=0xD3, edt=struct.pack("!i", -1250)),
                Property(epc=0xE4, edt=b"\x52"),
            ],
        )
        raw = encode_frame(frame)
        self.assertEqual(decode_frame(raw), frame)

    def test_property_map_format_1(self):
        # 5 EPCs listed directly
        edt = bytes([5, 0x9F, 0x80, 0xE4, 0x82, 0x88])
        self.assertEqual(
            parse_property_map(edt),
            [0x80, 0x82, 0x88, 0x9F, 0xE4],
        )

    def test_property_map_format_2_bitmap(self):
        # Verify critical bit order:
        # 0x80 -> byte 0, bit 0
        # 0x9F -> byte 15, bit 1
        # 0xF0 -> byte 0, bit 7
        # 0xF8 -> byte 8, bit 7
        bitmap = bytearray(16)
        bitmap[0] |= (1 << 0) | (1 << 7)   # 0x80, 0xF0
        bitmap[15] |= (1 << 1)              # 0x9F
        bitmap[8] |= (1 << 7)               # 0xF8
        # Add 12 more EPCs? Format 2 is selected whenever count >= 16.
        edt = bytes([16]) + bytes(bitmap)
        parsed = parse_property_map(edt)
        self.assertEqual(parsed, [0x80, 0x9F, 0xF0, 0xF8])

    def test_parse_instance_list(self):
        edt = bytes([
            4,
            0x02, 0x79, 0x01,
            0x02, 0x7D, 0x01,
            0x02, 0x7E, 0x01,
            0x02, 0xA5, 0x01,
        ])
        self.assertEqual(
            parse_instance_list(edt),
            [
                (0x02, 0x79, 0x01),
                (0x02, 0x7D, 0x01),
                (0x02, 0x7E, 0x01),
                (0x02, 0xA5, 0x01),
            ],
        )

    def test_decode_epc_battery(self):
        d3 = decode_epc((0x02, 0x7D), 0xD3, struct.pack("!i", -1500))
        self.assertEqual(d3["decoded"], "-1500 W")

        e4 = decode_epc((0x02, 0x7D), 0xE4, bytes([75]))
        self.assertEqual(e4["decoded"], "75 %")

        f8 = decode_epc((0x02, 0x7D), 0xF8, bytes.fromhex("02041e051e0600040f"))
        self.assertIn("グリーンモード", f8["decoded"])
        self.assertIn("04:30-05:30", f8["decoded"])
        self.assertIn("06:00-04:15", f8["decoded"])

        # Unexpected length falls back cleanly without raising
        bad = decode_epc((0x02, 0x7D), 0xD3, b"\x01\x02")
        self.assertEqual(bad["raw_hex"], "0102")
        self.assertEqual(bad["decoded"], "0x0102")

    def test_decode_verified_ess_t3x1v_vendor_epcs(self):
        # 027D01:0xF2 battery discharge lower limit %
        f2 = decode_epc((0x02, 0x7D), 0xF2, b"\x1E")
        self.assertEqual(f2["decoded"], "30 %")

        # 027D01:0xF4 21-byte active mode + 2 schedules
        f4_raw = bytes.fromhex("00010201010A053B06000032020109053B06000100")
        f4 = decode_epc((0x02, 0x7D), 0xF4, f4_raw)
        self.assertIn("active=Sell priority", f4["decoded"])
        self.assertIn("01:10-05:59", f4["decoded"])
        self.assertIn("01:09-05:59", f4["decoded"])

        # 0xF5 16-byte power balance [grid, load, ext_pv, 0x7FFFFFFF]
        f5_raw = struct.pack("!4i", -5344, 4380, 1805, 0x7FFFFFFF)
        f5 = decode_epc((0x02, 0x7D), 0xF5, f5_raw)
        self.assertIn("buy 5344 W", f5["decoded"])
        self.assertIn("load=4380 W", f5["decoded"])
        self.assertIn("ext_pv=1805 W", f5["decoded"])

        # 02A501:0xE7 signed PCS net AC power (negative = export/output)
        pcs_e7 = decode_epc((0x02, 0xA5), 0xE7, struct.pack("!i", -2797))
        self.assertEqual(pcs_e7["decoded"], "-2797 W")

    def test_encode_decode_set_frames(self):
        for esv, edt in ((SETC, b"\x1E"), (SET_RES, b""), (SETC_SNA, b"\x1E")):
            seoj = CONTROLLER_EOJ if esv == SETC else (0x02, 0x7D, 0x01)
            deoj = (0x02, 0x7D, 0x01) if esv == SETC else CONTROLLER_EOJ
            frame = Frame(
                tid=0x0042,
                seoj=seoj,
                deoj=deoj,
                esv=esv,
                properties=[Property(epc=0xF2, edt=edt)],
            )
            self.assertEqual(decode_frame(encode_frame(frame)), frame)


if __name__ == "__main__":
    unittest.main()
