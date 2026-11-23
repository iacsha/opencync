# Changelog

## 0.7.0 (2026-11-23)

First OpenCync release: pycync 0.6.1 plus the fixes that were open as pull requests against pycync. The package and import name are now `opencync`.

### Fixed
- Bluetooth-only mesh devices behind a Wi-Fi hub are built, start online, and are skipped when probing (pycync #23, @iacsha).
- Every entry in a multi-device SYNC packet is parsed, not only the first (pycync #24, @iacsha).
- Commands are no longer held until the first Wi-Fi probe answers arrive (pycync #26, @iacsha).
- Device status pages ignore payloads too short to be a page, and skip unknown mesh IDs instead of dropping the whole page (pycync #27, @iacsha; the same fix was proposed in pycync #20 by @ufforte-debug).
- A device missing from a status reply is no longer marked offline. Status replies are capped at 15 devices, so larger homes saw devices flap unavailable every poll (pycync #28, @iacsha; pycync #21 by @mbd3v addressed the same problem; issue pycync #29).
- Commands are sent through every connected Wi-Fi hub instead of one (pycync #30, @iacsha).
- Authentication errors tell apart a wrong password, a wrong two-factor code and an unknown account (pycync #19, @driftfox).
- Rooms and groups report the capabilities their members share, so room and group commands no longer raise UnsupportedCapabilityError, and power commands can address room and group IDs above 255 (pycync #33, @TVDirector).

### Added
- Per-device state from PIPE_SYNC device status packets is applied (pycync #25, @iacsha).
