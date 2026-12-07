# Changelog

## 0.8.0 (unreleased)

### Added
- Wall switches and dimmers: the 25 `SWITCH` device types are now `CyncSwitch` objects instead of generic `CyncDevice`s. A switch has `is_on`, `turn_on()` and `turn_off()`, and on the dimming models (the `DIMMING` capability) `brightness` and `set_brightness()`. State is parsed from SYNC packets, status pages and PIPE_SYNC device status packets. `CyncSwitch` is exported from `opencync`, and `DeviceType.is_switch()` is new (pycync #32, @iacsha).
- Switch state packets are logged at debug level (`opencync` logger, "Raw switch status") with the device type, mesh ID and raw hex bytes, so the layout can be checked against real hardware.
- Not yet covered: motion, fan speed, wire-free and keypad models stay generic `CyncDevice`s. The bulb-style state layout (byte 1 on/off, byte 2 brightness) is confirmed for the type 48 four-wire dimmer from captures by @racketier (pycync #32); other switch types are assumed to match.

### Changed
- `CyncSwitch` is a subclass of `CyncDevice`, not of `CyncLight`, so code that checks `isinstance(device, CyncLight)` still sees only lights. Code that handled these devices as plain `CyncDevice` keeps working. No-neutral dimmers (type 55) and the other switch types still act as Wi-Fi hubs, as before.

## 0.7.2 (2026-12-07)

### Fixed
- The client now notices a dead or stale server connection and reconnects. Before, it only reconnected when the socket closed cleanly; a half-open connection, or one where the server stopped relaying hub status, left commands silently going nowhere until a restart. Two watchdogs run on the ping loop: no data at all for 70 s, or a device status query unanswered for 150 s, drops the connection so the normal reconnect runs. TCP keepalive and `TCP_USER_TIMEOUT` are set on the socket as a backstop.
- `shut_down()` no longer hangs when the connection is not logged in, and it cancels a pending reconnect so the client does not come back after shutdown.
- A crash inside the heartbeat task now drops the connection instead of silently disabling the watchdog.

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
