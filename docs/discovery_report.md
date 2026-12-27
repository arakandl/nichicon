# ESS-T3 Read-Only ECHONET Lite Discovery Report

- **Timestamp**: `2026-12-27T09:05:34+09:00`
- **Target**: `<ESS_IP>:3610`
- **Local Interface IP**: `<LOCAL_IP>`
- **Passive Listen Duration**: `10.0 s`
- **Vendor EPC Probing (`0xF0`–`0xFF`)**: `True`

## 1. Passive Multicast Listen Summary

Captured **3** packet(s) from source IP(s): `<AC_HOST_1>`, `<AC_HOST_2>`, `<AC_HOST_3>`

| Time | Src IP | SEOJ | DEOJ | ESV | Properties |
| --- | --- | --- | --- | --- | --- |
| `2026-12-27T09:05:35.505+09:00` | `<AC_HOST_1>` | `0EF001` | `0EF001` | `INF` (`0x73`) | `0xD5=01013001` |
| `2026-12-27T09:05:35.752+09:00` | `<AC_HOST_2>` | `0EF001` | `0EF001` | `INF` (`0x73`) | `0xD5=01013001` |
| `2026-12-27T09:05:36.848+09:00` | `<AC_HOST_3>` | `0EF001` | `0EF001` | `INF` (`0x73`) | `0xD5=01013001` |

## 2. Node Profile (`0EF001`) Summary

| EPC | Name | Raw Hex | Decoded |
| --- | --- | --- | --- |
| `0x80` | Operation status | `30` | ON |
| `0x82` | Standard version | `010D0100` | Release 0x01 (raw 010D0100) |
| `0x83` | Identification number | `<REDACTED>` | `<REDACTED>` |
| `0x8A` | Manufacturer code | `00006C` | Unknown (0x00006C) (0x00006C) |
| `0xD3` | Number of self-node instances | `000004` | 4 |
| `0xD4` | Number of self-node classes | `0005` | 0x0005 |
| `0xD6` | Self-node instance list S | `04027D01027901027E0102A501` | 0x027D01 (Storage Battery), 0x027901 (Residential Solar PV), 0x027E01 (EV Charger/Discharger (V2H)), 0x02A501 (Multi-input PCS) |
| `0xD7` | Self-node class list S | `04027D0279027E02A5` | 0x027D (Storage Battery), 0x0279 (Residential Solar PV), 0x027E (EV Charger/Discharger (V2H)), 0x02A5 (Multi-input PCS) |
| `0x9D` | Status change announcement property map | `0280D5` | 0x80, 0xD5 |
| `0x9E` | Set property map | `01BF` | 0xBF |
| `0x9F` | Get property map | `0D808283888A9D9E9FBFD3D4D6D7` | 0x80, 0x82, 0x83, 0x88, 0x8A, 0x9D, 0x9E, 0x9F, 0xBF, 0xD3, 0xD4, 0xD6, 0xD7 |

## 3. Discovered Device Objects

- **`0x027D01`** — Storage Battery (Get: 51, Set: 13, Inf: 10, Unlisted vendor found: 0)
- **`0x027901`** — Residential Solar PV (Get: 37, Set: 8, Inf: 6, Unlisted vendor found: 0)
- **`0x027E01`** — EV Charger/Discharger (V2H) (Get: 54, Set: 15, Inf: 5, Unlisted vendor found: 0)
- **`0x02A501`** — Multi-input PCS (Get: 23, Set: 4, Inf: 3, Unlisted vendor found: 0)

### Object `0x027D01` — Storage Battery

- **Get map (`0x9F`)**: `0x80`, `0x81`, `0x82`, `0x83`, `0x86`, `0x88`, `0x89`, `0x8A`, `0x8C`, `0x8D`, `0x93`, `0x97`, `0x98`, `0x9D`, `0x9E`, `0x9F`, `0xA0`, `0xA1`, `0xA2`, `0xA3`, `0xA4`, `0xA5`, `0xA8`, `0xA9`, `0xAA`, `0xAB`, `0xC8`, `0xC9`, `0xCF`, `0xD0`, `0xD1`, `0xD2`, `0xD3`, `0xD6`, `0xD8`, `0xDA`, `0xDB`, `0xDC`, `0xDD`, `0xE2`, `0xE4`, `0xE5`, `0xE6`, `0xE7`, `0xE8`, `0xEB`, `0xEC`, `0xF0`, `0xF2`, `0xF4`, `0xF5`
- **Set map (`0x9E`)**: `0x81`, `0x93`, `0x97`, `0x98`, `0xAA`, `0xAB`, `0xDA`, `0xE7`, `0xE8`, `0xEB`, `0xEC`, `0xF2`, `0xF4`
- **Inf map (`0x9D`)**: `0x80`, `0x81`, `0x88`, `0xAA`, `0xAB`, `0xCF`, `0xDA`, `0xF0`, `0xF2`, `0xF4`

| EPC | Flags (G/S/I) | Name | Raw Hex | Decoded |
| --- | --- | --- | --- | --- |
| `0x80` | `G-I` | Operation status | `30` | ON |
| `0x81` | `GSI` | Installation location | `60` | 0x60 |
| `0x82` | `G--` | Standard version | `00004B00` | Release K (raw 00004B00) |
| `0x83` | `G--` | Identification number | `<REDACTED>` | `<REDACTED>` |
| `0x86` | `G--` | Manufacturer's fault code | `0500006C4245303030` | 0x0500006C4245303030 |
| `0x88` | `G-I` | Fault status | `42` | No fault |
| `0x89` | `G--` | Fault description | `0000` | 0x0000 |
| `0x8A` | `G--` | Manufacturer code | `00006C` | Unknown (0x00006C) (0x00006C) |
| `0x8C` | `G--` | Product code | `4553532D5433583156202020` | ESS-T3X1V |
| `0x8D` | `G--` | Production number | `<REDACTED>` | `<REDACTED>` |
| `0x93` | `GS-` | Remote control setting | `41` | 0x41 |
| `0x97` | `GS-` | Current time setting | `0905` | 0x0905 |
| `0x98` | `GS-` | Current date setting | `07EA0C1B` | 0x07EA0C1B |
| `0x9D` | `G--` | Status change announcement property map | `0A808188AAABCFDAF0F2F4` | 0x80, 0x81, 0x88, 0xAA, 0xAB, 0xCF, 0xDA, 0xF0, 0xF2, 0xF4 |
| `0x9E` | `G--` | Set property map | `0D81939798AAABDAE7E8EBECF2F4` | 0x81, 0x93, 0x97, 0x98, 0xAA, 0xAB, 0xDA, 0xE7, 0xE8, 0xEB, 0xEC, 0xF2, 0xF4 |
| `0x9F` | `G--` | Get property map | `33A525E527C4C461427715256461230212` | 0x80, 0x81, 0x82, 0x83, 0x86, 0x88, 0x89, 0x8A, 0x8C, 0x8D, 0x93, 0x97, 0x98, 0x9D, 0x9E, 0x9F, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0xA8, 0xA9, 0xAA, 0xAB, 0xC8, 0xC9, 0xCF, 0xD0, 0xD1, 0xD2, 0xD3, 0xD6, 0xD8, 0xDA, 0xDB, 0xDC, 0xDD, 0xE2, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xEB, 0xEC, 0xF0, 0xF2, 0xF4, 0xF5 |
| `0xA0` | `G--` | AC effective capacity (charging) | `00003235` | 0x00003235 |
| `0xA1` | `G--` | AC effective capacity (discharging) | `00002D50` | 0x00002D50 |
| `0xA2` | `G--` | AC chargeable capacity | `0000282A` | 0x0000282A |
| `0xA3` | `G--` | AC dischargeable capacity | `00002440` | 0x00002440 |
| `0xA4` | `G--` | AC chargeable electric energy | `0000282A` | 0x0000282A |
| `0xA5` | `G--` | AC dischargeable electric energy | `00000000` | 0x00000000 |
| `0xA8` | `G--` | AC measured cumulative charging electric energy | `00B83288` | 0x00B83288 |
| `0xA9` | `G--` | AC measured cumulative discharging electric energy | `009FEC4B` | 0x009FEC4B |
| `0xAA` | `GSI` | AC charge amount setting value | `00000000` | 0x00000000 |
| `0xAB` | `GSI` | AC discharge amount setting value | `00000000` | 0x00000000 |
| `0xC8` | `G--` | Minimum/maximum charging electric power | `0000000000000FA0` | 0x0000000000000FA0 |
| `0xC9` | `G--` | Minimum/maximum discharging electric power | `0000000000000FA0` | 0x0000000000000FA0 |
| `0xCF` | `G-I` | Working operation status | `44` | Standby |
| `0xD0` | `G--` | Rated electric energy | `00003A34` | 14900 Wh |
| `0xD1` | `G--` | Rated capacity | `02DA` | 0x02DA |
| `0xD2` | `G--` | Rated voltage | `00CB` | 203 V |
| `0xD3` | `G--` | Measured instantaneous charging/discharging electric power | `00000000` | 0 W |
| `0xD6` | `G--` | Measured cumulative discharging electric energy | `00A85942` | 11032898 Wh |
| `0xD8` | `G--` | Measured cumulative charging electric energy | `00AF756F` | 11498863 Wh |
| `0xDA` | `GSI` | Operation mode setting | `46` | Automatic |
| `0xDB` | `G--` | System interconnection status | `02` | System interconnected (reverse power flow not acceptable) |
| `0xDC` | `G--` | Minimum/maximum charging power (independent) | `0000000000000FA0` | 0x0000000000000FA0 |
| `0xDD` | `G--` | Minimum/maximum discharging power (independent) | `0000000000001388` | 0x0000000000001388 |
| `0xE2` | `G--` | Remaining stored electricity 1 (Wh) | `00000898` | 2200 Wh |
| `0xE4` | `G--` | Remaining stored electricity 3 (SOC %) | `14` | 20 % |
| `0xE5` | `G--` | Battery health state (SOH %) | `59` | 89 % |
| `0xE6` | `G--` | Battery type | `04` | Lithium-ion |
| `0xE7` | `GS-` | Charging amount setting 1 | `00003A34` | 0x00003A34 |
| `0xE8` | `GS-` | Discharging amount setting 1 | `00003A34` | 0x00003A34 |
| `0xEB` | `GS-` | Charging electric power setting | `00000FA0` | 0x00000FA0 |
| `0xEC` | `GS-` | Discharging electric power setting | `00000FA0` | 0x00000FA0 |
| `0xF0` | `G-I` | Vendor: Operation mode (Nichicon hint: 1=sell, 2=green, 3=charge) | `02` | Green / Self-consumption (グリーンモード) |
| `0xF2` | `GSI` | Vendor-specific 0xF2 | `14` | 0x14 |
| `0xF4` | `GSI` | Vendor-specific 0xF4 | `000202010100053B06000032020109053B06000100` | 0x000202010100053B06000032020109053B06000100 |
| `0xF5` | `G--` | Vendor-specific 0xF5 | `FFFFFC77000012FC000005B77FFFFFFF` | 0xFFFFFC77000012FC000005B77FFFFFFF |

### Object `0x027901` — Residential Solar PV

- **Get map (`0x9F`)**: `0x80`, `0x81`, `0x82`, `0x83`, `0x86`, `0x88`, `0x89`, `0x8A`, `0x8C`, `0x8D`, `0x93`, `0x97`, `0x98`, `0x9D`, `0x9E`, `0x9F`, `0xA0`, `0xA2`, `0xB0`, `0xB1`, `0xB2`, `0xB3`, `0xB4`, `0xC0`, `0xC1`, `0xC2`, `0xC3`, `0xD0`, `0xD1`, `0xE0`, `0xE1`, `0xE3`, `0xE5`, `0xE8`, `0xF0`, `0xF1`, `0xF5`
- **Set map (`0x9E`)**: `0x81`, `0x93`, `0x97`, `0x98`, `0xA0`, `0xC1`, `0xE5`, `0xF1`
- **Inf map (`0x9D`)**: `0x80`, `0x81`, `0x88`, `0xB1`, `0xF0`, `0xF1`

| EPC | Flags (G/S/I) | Name | Raw Hex | Decoded |
| --- | --- | --- | --- | --- |
| `0x80` | `G-I` | Operation status | `30` | ON |
| `0x81` | `GSI` | Installation location | `60` | 0x60 |
| `0x82` | `G--` | Standard version | `00004B00` | Release K (raw 00004B00) |
| `0x83` | `G--` | Identification number | `<REDACTED>` | `<REDACTED>` |
| `0x86` | `G--` | Manufacturer's fault code | `0500006C4245303030` | 0x0500006C4245303030 |
| `0x88` | `G-I` | Fault status | `42` | No fault |
| `0x89` | `G--` | Fault description | `0000` | 0x0000 |
| `0x8A` | `G--` | Manufacturer code | `00006C` | Unknown (0x00006C) (0x00006C) |
| `0x8C` | `G--` | Product code | `4553532D5433583156202020` | ESS-T3X1V |
| `0x8D` | `G--` | Production number | `<REDACTED>` | `<REDACTED>` |
| `0x93` | `GS-` | Remote control setting | `41` | 0x41 |
| `0x97` | `GS-` | Current time setting | `0905` | 0x0905 |
| `0x98` | `GS-` | Current date setting | `07EA0C1B` | 0x07EA0C1B |
| `0x9D` | `G--` | Status change announcement property map | `06808188B1F0F1` | 0x80, 0x81, 0x88, 0xB1, 0xF0, 0xF1 |
| `0x9E` | `G--` | Set property map | `0881939798A0C1E5F1` | 0x81, 0x93, 0x97, 0x98, 0xA0, 0xC1, 0xE5, 0xF1 |
| `0x9F` | `G--` | Get property map | `25FDF91D5B08C001024301010001030202` | 0x80, 0x81, 0x82, 0x83, 0x86, 0x88, 0x89, 0x8A, 0x8C, 0x8D, 0x93, 0x97, 0x98, 0x9D, 0x9E, 0x9F, 0xA0, 0xA2, 0xB0, 0xB1, 0xB2, 0xB3, 0xB4, 0xC0, 0xC1, 0xC2, 0xC3, 0xD0, 0xD1, 0xE0, 0xE1, 0xE3, 0xE5, 0xE8, 0xF0, 0xF1, 0xF5 |
| `0xA0` | `GS-` | Output power control setting 1 | `64` | 0x64 |
| `0xA2` | `G--` | Purchase/sale contract type | `41` | 0x41 |
| `0xB0` | `G--` | Output power restraint status | `FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF` | 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF |
| `0xB1` | `G-I` | Output power restraint control setting | `FFFFFFFFFFFFFF` | 0xFFFFFFFFFFFFFF |
| `0xB2` | `G--` | Output power restraint status (extended) | `41` | 0x41 |
| `0xB3` | `G--` | EPC 0xB3 | `012C` | 0x012C |
| `0xB4` | `G--` | Upper limit clipped generation power | `170C` | 0x170C |
| `0xC0` | `G--` | Operation power factor setting value | `5F` | 0x5F |
| `0xC1` | `GS-` | FIT contract type | `41` | 0x41 |
| `0xC2` | `G--` | Self-consumption type | `41` | 0x41 |
| `0xC3` | `G--` | EPC 0xC3 | `170C` | 0x170C |
| `0xD0` | `G--` | System interconnection status | `00` | System interconnected (reverse power flow acceptable) |
| `0xD1` | `G--` | Output power restraint status (legacy) | `44` | 0x44 |
| `0xE0` | `G--` | Measured instantaneous amount of electricity generated | `09C4` | 2500 W |
| `0xE1` | `G--` | Measured cumulative amount of electricity generated | `01F127FB` | 32581627 Wh |
| `0xE3` | `G--` | Measured cumulative amount of electricity sold | `008368DE` | 8612062 Wh |
| `0xE5` | `GS-` | Power generation output limit setting 1 | `64` | 0x64 |
| `0xE8` | `G--` | Rated power generation output (grid-interconnected) | `170C` | 5900 W |
| `0xF0` | `G-I` | Vendor-specific 0xF0 | `0000FFFF` | 0x0000FFFF |
| `0xF1` | `GSI` | Vendor-specific 0xF1 | `05FFFFFF` | 0x05FFFFFF |
| `0xF5` | `G--` | Vendor-specific 0xF5 | `FFFFFC5A0000131A000005B27FFFFFFF` | 0xFFFFFC5A0000131A000005B27FFFFFFF |

### Object `0x027E01` — EV Charger/Discharger (V2H)

- **Get map (`0x9F`)**: `0x80`, `0x81`, `0x82`, `0x83`, `0x86`, `0x88`, `0x89`, `0x8A`, `0x8C`, `0x8D`, `0x93`, `0x97`, `0x98`, `0x9D`, `0x9E`, `0x9F`, `0xC0`, `0xC1`, `0xC2`, `0xC3`, `0xC4`, `0xC5`, `0xC6`, `0xC7`, `0xC8`, `0xC9`, `0xCA`, `0xCB`, `0xCC`, `0xCE`, `0xCF`, `0xD0`, `0xD1`, `0xD2`, `0xD3`, `0xD4`, `0xD5`, `0xD6`, `0xD8`, `0xDA`, `0xDB`, `0xE2`, `0xE3`, `0xE4`, `0xE6`, `0xE7`, `0xE9`, `0xEA`, `0xEB`, `0xEC`, `0xED`, `0xEE`, `0xEF`, `0xF5`
- **Set map (`0x9E`)**: `0x81`, `0x93`, `0x97`, `0x98`, `0xCD`, `0xD7`, `0xD9`, `0xDA`, `0xE7`, `0xE9`, `0xEA`, `0xEB`, `0xEC`, `0xED`, `0xEE`
- **Inf map (`0x9D`)**: `0x80`, `0x81`, `0x88`, `0xC7`, `0xDA`

| EPC | Flags (G/S/I) | Name | Raw Hex | Decoded |
| --- | --- | --- | --- | --- |
| `0x80` | `G-I` | Operation status | `30` | ON |
| `0x81` | `GSI` | Installation location | `68` | 0x68 |
| `0x82` | `G--` | Standard version | `00004B00` | Release K (raw 00004B00) |
| `0x83` | `G--` | Identification number | `<REDACTED>` | `<REDACTED>` |
| `0x86` | `G--` | Manufacturer's fault code | `0500006C4245303030` | 0x0500006C4245303030 |
| `0x88` | `G-I` | Fault status | `42` | No fault |
| `0x89` | `G--` | Fault description | `0000` | 0x0000 |
| `0x8A` | `G--` | Manufacturer code | `00006C` | Unknown (0x00006C) (0x00006C) |
| `0x8C` | `G--` | Product code | `45532D543356312020202020` | ES-T3V1 |
| `0x8D` | `G--` | Production number | `<REDACTED>` | `<REDACTED>` |
| `0x93` | `GS-` | Remote control setting | `41` | 0x41 |
| `0x97` | `GS-` | Current time setting | `0905` | 0x0905 |
| `0x98` | `GS-` | Current date setting | `07EA0C1B` | 0x07EA0C1B |
| `0x9D` | `G--` | Status change announcement property map | `05808188C7DA` | 0x80, 0x81, 0x88, 0xC7, 0xDA |
| `0x9E` | `G--` | Set property map | `0F81939798CDD7D9DAE7E9EAEBECEDEE` | 0x81, 0x93, 0x97, 0x98, 0xCD, 0xD7, 0xD9, 0xDA, 0xE7, 0xE9, 0xEA, 0xEB, 0xEC, 0xED, 0xEE |
| `0x9F` | `G--` | Get property map | `363131717370B071523351717051435252` | 0x80, 0x81, 0x82, 0x83, 0x86, 0x88, 0x89, 0x8A, 0x8C, 0x8D, 0x93, 0x97, 0x98, 0x9D, 0x9E, 0x9F, 0xC0, 0xC1, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCE, 0xCF, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD8, 0xDA, 0xDB, 0xE2, 0xE3, 0xE4, 0xE6, 0xE7, 0xE9, 0xEA, 0xEB, 0xEC, 0xED, 0xEE, 0xEF, 0xF5 |
| `0xC0` | `G--` | Dischargeable capacity of vehicle mounted battery | `0059FFA6` | 5898150 Wh |
| `0xC1` | `G--` | Dischargeable remaining capacity of vehicle mounted battery 1 | `0000` | 0x0000 |
| `0xC2` | `G--` | Dischargeable remaining capacity of vehicle mounted battery 2 | `0000C51C` | 0x0000C51C |
| `0xC3` | `G--` | Dischargeable remaining capacity of vehicle mounted battery 3 | `0000` | 0x0000 |
| `0xC4` | `G--` | Vehicle mounted battery remaining capacity 1 | `3A` | 0x3A |
| `0xC5` | `G--` | Maximum chargeable capacity | `0000170C` | 5900 Wh |
| `0xC6` | `G--` | Maximum dischargeable capacity | `0000170C` | 5900 Wh |
| `0xC7` | `G-I` | Vehicle connection and chargeable/dischargeable status | `43` | Connected (chargeable & dischargeable) |
| `0xC8` | `G--` | Minimum/maximum charging electric power | `00000000000026AC` | 0x00000000000026AC |
| `0xC9` | `G--` | Minimum/maximum discharging electric power | `000000000000170C` | 0x000000000000170C |
| `0xCA` | `G--` | Minimum/maximum charging current | `0000012C` | 0x0000012C |
| `0xCB` | `G--` | Minimum/maximum discharging current | `0000012C` | 0x0000012C |
| `0xCC` | `G--` | Charger/discharger type | `22` | 0x22 |
| `0xCE` | `G--` | Vehicle mounted battery remaining capacity (SOC %) | `0063FF9C` | 0x0063FF9C |
| `0xCF` | `G--` | Working operation status | `00006CC0` | 0x00006CC0 |
| `0xD0` | `G--` | Used capacity of vehicle mounted battery 1 | `0063FF9C` | 6553500 Wh |
| `0xD1` | `G--` | Used capacity of vehicle mounted battery 2 | `0000` | 0x0000 |
| `0xD2` | `G--` | Rated voltage (independent) | `00CA` | 202 V |
| `0xD3` | `G--` | Measured instantaneous charging/discharging electric power | `00000000` | 0 W |
| `0xD4` | `G--` | Measured instantaneous charging/discharging current | `0000` | 0 A |
| `0xD5` | `G--` | Measured instantaneous charging/discharging voltage | `00CE` | 206 V |
| `0xD6` | `G--` | Measured cumulative discharging electric energy | `007E83DE` | 8291294 Wh |
| `0xD8` | `G--` | Measured cumulative charging electric energy | `01866194` | 25584020 Wh |
| `0xDA` | `GSI` | Operation mode setting | `40` | Other |
| `0xDB` | `G--` | System interconnection status | `02` | System interconnected (reverse power flow not acceptable) |
| `0xE2` | `G--` | Remaining stored electricity 1 (Wh) | `0000E718` | 59160 Wh |
| `0xE3` | `G--` | Remaining stored electricity 2 | `0000` | 0x0000 |
| `0xE4` | `G--` | Remaining stored electricity 3 (SOC %) | `44` | 68 % |
| `0xE6` | `G--` | Vehicle ID | `00` | 0x00 |
| `0xE7` | `GS-` | Charging amount setting 2 | `00000000` | 0x00000000 |
| `0xE9` | `GS-` | Discharging amount setting 2 | `0000` | 0x0000 |
| `0xEA` | `GS-` | Charge/discharge amount setting | `00000000` | 0x00000000 |
| `0xEB` | `GS-` | Charging electric power setting | `0000170C` | 0x0000170C |
| `0xEC` | `GS-` | Discharging electric power setting | `0000170C` | 0x0000170C |
| `0xED` | `GS-` | Charging current setting | `FFFD` | 0xFFFD |
| `0xEE` | `GS-` | Discharging current setting | `FFFD` | 0xFFFD |
| `0xEF` | `G--` | Rated voltage | `00CA` | 202 V |
| `0xF5` | `G--` | Vendor-specific 0xF5 | `FFFFFC1900001356000005B17FFFFFFF` | 0xFFFFFC1900001356000005B17FFFFFFF |

### Object `0x02A501` — Multi-input PCS

- **Get map (`0x9F`)**: `0x80`, `0x81`, `0x82`, `0x83`, `0x86`, `0x88`, `0x89`, `0x8A`, `0x8C`, `0x8D`, `0x93`, `0x97`, `0x98`, `0x9D`, `0x9E`, `0x9F`, `0xD0`, `0xE0`, `0xE3`, `0xE7`, `0xE8`, `0xF5`, `0xF6`
- **Set map (`0x9E`)**: `0x81`, `0x93`, `0x97`, `0x98`
- **Inf map (`0x9D`)**: `0x80`, `0x81`, `0x88`

| EPC | Flags (G/S/I) | Name | Raw Hex | Decoded |
| --- | --- | --- | --- | --- |
| `0x80` | `G-I` | Operation status | `30` | ON |
| `0x81` | `GSI` | Installation location | `60` | 0x60 |
| `0x82` | `G--` | Standard version | `00004B00` | Release K (raw 00004B00) |
| `0x83` | `G--` | Identification number | `<REDACTED>` | `<REDACTED>` |
| `0x86` | `G--` | Manufacturer's fault code | `0500006C4245303030` | 0x0500006C4245303030 |
| `0x88` | `G-I` | Fault status | `42` | No fault |
| `0x89` | `G--` | Fault description | `0000` | 0x0000 |
| `0x8A` | `G--` | Manufacturer code | `00006C` | Unknown (0x00006C) (0x00006C) |
| `0x8C` | `G--` | Product code | `4553532D5433583156202020` | ESS-T3X1V |
| `0x8D` | `G--` | Production number | `<REDACTED>` | `<REDACTED>` |
| `0x93` | `GS-` | Remote control setting | `41` | 0x41 |
| `0x97` | `GS-` | Current time setting | `0905` | 0x0905 |
| `0x98` | `GS-` | Current date setting | `07EA0C1B` | 0x07EA0C1B |
| `0x9D` | `G--` | Status change announcement property map | `03808188` | 0x80, 0x81, 0x88 |
| `0x9E` | `G--` | Set property map | `0481939798` | 0x81, 0x93, 0x97, 0x98 |
| `0x9F` | `G--` | Get property map | `1761010143008081424301010001030202` | 0x80, 0x81, 0x82, 0x83, 0x86, 0x88, 0x89, 0x8A, 0x8C, 0x8D, 0x93, 0x97, 0x98, 0x9D, 0x9E, 0x9F, 0xD0, 0xE0, 0xE3, 0xE7, 0xE8, 0xF5, 0xF6 |
| `0xD0` | `G--` | System interconnection status | `00` | System interconnected (reverse power flow acceptable) |
| `0xE0` | `G--` | Measured instantaneous power of PCS | `011CCB38` | 18664248 W |
| `0xE3` | `G--` | EPC 0xE3 | `01C799AD` | 0x01C799AD |
| `0xE7` | `G--` | Rated output power | `FFFFF639` | 4294964793 W |
| `0xE8` | `G--` | Connected sub-system list / rated output | `03027901027D01027E01` | 0x03027901027D01027E01 |
| `0xF5` | `G--` | Vendor-specific 0xF5 | `FFFFFC2200001356000005B27FFFFFFF` | 0xFFFFFC2200001356000005B27FFFFFFF |
| `0xF6` | `G--` | Vendor-specific 0xF6 | `029E3B4A008368DEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF` | 0x029E3B4A008368DEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF |

## 4. Highlights: Set-able EPCs (`0x9E`) & Vendor EPCs (`0xF0`–`0xFF`)

### Set-able EPCs

- **`0x027D01` (Storage Battery)**: `0x81` (Installation location: 0x60), `0x93` (Remote control setting: 0x41), `0x97` (Current time setting: 0x0905), `0x98` (Current date setting: 0x07EA0C1B), `0xAA` (AC charge amount setting value: 0x00000000), `0xAB` (AC discharge amount setting value: 0x00000000), `0xDA` (Operation mode setting: Automatic), `0xE7` (Charging amount setting 1: 0x00003A34), `0xE8` (Discharging amount setting 1: 0x00003A34), `0xEB` (Charging electric power setting: 0x00000FA0), `0xEC` (Discharging electric power setting: 0x00000FA0), `0xF2` (Vendor-specific 0xF2: 0x14), `0xF4` (Vendor-specific 0xF4: 0x000202010100053B06000032020109053B06000100)
- **`0x027901` (Residential Solar PV)**: `0x81` (Installation location: 0x60), `0x93` (Remote control setting: 0x41), `0x97` (Current time setting: 0x0905), `0x98` (Current date setting: 0x07EA0C1B), `0xA0` (Output power control setting 1: 0x64), `0xC1` (FIT contract type: 0x41), `0xE5` (Power generation output limit setting 1: 0x64), `0xF1` (Vendor-specific 0xF1: 0x05FFFFFF)
- **`0x027E01` (EV Charger/Discharger (V2H))**: `0x81` (Installation location: 0x68), `0x93` (Remote control setting: 0x41), `0x97` (Current time setting: 0x0905), `0x98` (Current date setting: 0x07EA0C1B), `0xCD` (unknown: (not readable)), `0xD7` (unknown: (not readable)), `0xD9` (unknown: (not readable)), `0xDA` (Operation mode setting: Other), `0xE7` (Charging amount setting 2: 0x00000000), `0xE9` (Discharging amount setting 2: 0x0000), `0xEA` (Charge/discharge amount setting: 0x00000000), `0xEB` (Charging electric power setting: 0x0000170C), `0xEC` (Discharging electric power setting: 0x0000170C), `0xED` (Charging current setting: 0xFFFD), `0xEE` (Discharging current setting: 0xFFFD)
- **`0x02A501` (Multi-input PCS)**: `0x81` (Installation location: 0x60), `0x93` (Remote control setting: 0x41), `0x97` (Current time setting: 0x0905), `0x98` (Current date setting: 0x07EA0C1B)

### Vendor EPCs (`0xF0`–`0xFF`)

- **`0x027D01` `0xF0`** (in 0x9F): `02` — Green / Self-consumption (グリーンモード)
- **`0x027D01` `0xF2`** (in 0x9F, Set-able): `14` — 0x14
- **`0x027D01` `0xF4`** (in 0x9F, Set-able): `000202010100053B06000032020109053B06000100` — 0x000202010100053B06000032020109053B06000100
- **`0x027D01` `0xF5`** (in 0x9F): `FFFFFC77000012FC000005B77FFFFFFF` — 0xFFFFFC77000012FC000005B77FFFFFFF
- **`0x027901` `0xF0`** (in 0x9F): `0000FFFF` — 0x0000FFFF
- **`0x027901` `0xF1`** (in 0x9F, Set-able): `05FFFFFF` — 0x05FFFFFF
- **`0x027901` `0xF5`** (in 0x9F): `FFFFFC5A0000131A000005B27FFFFFFF` — 0xFFFFFC5A0000131A000005B27FFFFFFF
- **`0x027E01` `0xF5`** (in 0x9F): `FFFFFC1900001356000005B17FFFFFFF` — 0xFFFFFC1900001356000005B17FFFFFFF
- **`0x02A501` `0xF5`** (in 0x9F): `FFFFFC2200001356000005B27FFFFFFF` — 0xFFFFFC2200001356000005B27FFFFFFF
- **`0x02A501` `0xF6`** (in 0x9F): `029E3B4A008368DEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF` — 0x029E3B4A008368DEFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF
