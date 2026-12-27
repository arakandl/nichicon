# Panasonic HEMS Controller & ECHONET Lite Traffic Notes

Observations related to the existing Panasonic HEMS controller and other ECHONET Lite devices/traffic on the home IoT VLAN (`<VLAN_SUBNET>`).

## 2026-12-27 09:05:34+09:00 — Milestone 0 Passive Listen (10 s) & Discovery
- **Panasonic HEMS controller (`0x05FF01`)**: No packets from a HEMS controller were observed during the 10-second passive multicast window or during the ~15-second read-only query period. (Longer passive capture can be run later if needed to map Panasonic HEMS polling/control traffic.)
- **Other ECHONET Lite devices observed on `<VLAN_SUBNET>` (multicast `224.0.23.0:3610`)**:
  - `<AC_HOST_1>` (src port `61262`): `0EF001 -> 0EF001` `INF` (`0x73`) `0xD5=01013001` (1 instance of class `0x0130` Home Air Conditioner)
  - `<AC_HOST_2>` (src port `57613`): `0EF001 -> 0EF001` `INF` (`0x73`) `0xD5=01013001` (1 instance of class `0x0130` Home Air Conditioner)
  - `<AC_HOST_3>` (src port `52277`): `0EF001 -> 0EF001` `INF` (`0x73`) `0xD5=01013001` (1 instance of class `0x0130` Home Air Conditioner)
- **ESS-T3 network behavior note**:
  - Replies to unicast `Get` requests sent to `<ESS_IP>:3610` come back from an **ephemeral source port** (e.g., `53792`) to local port `3610` (RTT ~1.2 ms).
  - Required adding `ufw allow in on <VLAN_IF> from <VLAN_SUBNET> to any port 3610 proto udp comment 'ECHONET Lite on VLAN'` so conntrack/ufw does not drop responses or multicast `INF`.
  - Reported manufacturer code (`0x8A`): `0x00006C` (Nichicon Corporation).
  - Reported product codes (`0x8C`): `ESS-T3X1V` (`027D01`, `027901`, `02A501`) and `ES-T3V1` (`027E01`).
