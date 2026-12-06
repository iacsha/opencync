"""Wall switches and dimmers (device type SWITCH).

No capture from a real switch exists yet. The packet tests below feed the state packets captured from bulbs
to a switch at the same mesh ID, which checks the routing and the byte offsets (on/off, then brightness)
but not that a switch reports its state in that layout. Josefmo has offered to confirm that on hardware."""
from unittest.mock import AsyncMock

import pytest

from opencync import CyncDevice, CyncHome, CyncLight, CyncRoom, CyncSwitch
from opencync.devices import device_storage
from opencync.devices.capabilities import CyncCapability
from opencync.devices.device_types import DEVICE_TYPES, DeviceType
from opencync.devices.devices import create_device
from opencync.exceptions import UnsupportedCapabilityError
from opencync.tcp import packet_parser
from opencync.tcp.command_client import CommandClient
from opencync.tcp.packet import MessageType
from opencync.user import User

DIMMER_TYPE = 55    # no-neutral dimmer: DIMMING, and a Wi-Fi proxy
ON_OFF_TYPE = 57    # on/off only switch, also a Wi-Fi proxy
PARSER_USER_ID = 876543
HUBS_USER_ID = 987654
HOME_ID = 5432


def _switch(type_id=DIMMER_TYPE, mesh_id=7, **kwargs):
    return CyncSwitch(True, True, 2345, mesh_id, HOME_ID, "Switch", type_id, DeviceType.SWITCH, "AB", "ID1", "Code",
                      **kwargs)


def _mesh_info(type_id):
    return {"deviceType": type_id, "deviceID": HOME_ID * 1000 + 7, "displayName": "Switch"}


def test_all_switch_type_ids_create_a_switch():
    switch_ids = [type_id for type_id, device_type in DEVICE_TYPES.items() if device_type == DeviceType.SWITCH]
    assert len(switch_ids) == 25
    for type_id in switch_ids:
        device = create_device({"id": 1, "is_online": True}, _mesh_info(type_id), HOME_ID, None)
        assert isinstance(device, CyncSwitch)
        assert isinstance(device, CyncDevice)
        assert not isinstance(device, CyncLight)
        assert device.supports_capability(CyncCapability.ON_OFF)
        assert DeviceType.is_switch(type_id)


def test_other_types_are_unchanged():
    fan = next(i for i, t in DEVICE_TYPES.items() if t == DeviceType.FAN_SPEED_SWITCH)
    wire_free = next(i for i, t in DEVICE_TYPES.items() if t == DeviceType.WIRE_FREE_SWITCH)
    for type_id in (fan, wire_free, 137, 172):
        device = create_device({"id": 1}, _mesh_info(type_id), HOME_ID, None)
        assert not isinstance(device, CyncSwitch)
        assert not DeviceType.is_switch(type_id)


def test_switch_from_dict():
    data = {"is_online": True, "wifi_connected": True, "device_id": 1, "mesh_device_id": HOME_ID * 1000 + 7,
            "home_id": HOME_ID, "name": "Hall", "device_type_id": DIMMER_TYPE, "device_type": "SWITCH",
            "mac_address": "AB", "product_id": "ID1", "authorize_code": "Code", "is_on": True, "brightness": 60}
    device = CyncDevice.from_dict(data)
    assert isinstance(device, CyncSwitch)
    assert device.is_on is True and device.brightness == 60


def test_dimmer_state_and_update():
    switch = _switch()
    assert switch.is_on is False and switch.brightness == 0
    switch.update_state(True, 40, is_online=False)
    assert switch.is_on is True and switch.brightness == 40 and switch.is_online is False
    switch.update_state(False)
    assert switch.is_on is False and switch.brightness == 40


def test_on_off_switch_has_no_brightness():
    switch = _switch(ON_OFF_TYPE)
    assert switch.is_on is False
    with pytest.raises(UnsupportedCapabilityError):
        switch.brightness


@pytest.mark.asyncio
async def test_commands_go_through_the_command_client():
    client = AsyncMock()
    dimmer = _switch(command_client=client)
    await dimmer.turn_on()
    await dimmer.turn_off()
    await dimmer.set_brightness(30)
    client.set_power_state.assert_any_await(dimmer, True)
    client.set_power_state.assert_any_await(dimmer, False)
    client.set_brightness.assert_awaited_once_with(dimmer, 30)


@pytest.mark.asyncio
async def test_on_off_switch_rejects_brightness():
    client = AsyncMock()
    switch = _switch(ON_OFF_TYPE, command_client=client)
    with pytest.raises(UnsupportedCapabilityError):
        await switch.set_brightness(30)
    client.set_brightness.assert_not_awaited()


def test_sync_packet_updates_switch(mocker):
    # The bulb SYNC packet from test_light_sync_packet (mesh ID 7, on, brightness 0x4c), read as a switch.
    switch = _switch(mesh_id=7)
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[switch])

    parsed = packet_parser.parse_packet(
        bytearray.fromhex("430000001a0000092901010606001007014cfef8383001141e000000000000"), PARSER_USER_ID)

    assert parsed.message_type == MessageType.SYNC.value
    assert parsed.data == {f"{HOME_ID}-7": switch}
    assert switch.is_on is True and switch.brightness == 0x4c


def test_status_page_updates_switch(mocker):
    # Entry layout from a captured status page: online at [3], on at [8], brightness at [12].
    switch = _switch(mesh_id=4)
    switch.is_online = False
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[switch])
    entry = bytearray(24)
    entry[0] = 4
    entry[3] = 1
    entry[8] = 1
    entry[12] = 55
    data = bytearray([0, 0, 0, 0, 1, 0]) + entry

    result = packet_parser._parse_device_status_pages_command(data, [switch])

    assert result == {f"{HOME_ID}-4": switch}
    assert switch.is_online is True and switch.is_on is True and switch.brightness == 55


def test_pipe_sync_device_status_updates_switch():
    # Payload from test_pipe_sync_device_status_on (mesh 6, on, brightness 5), for a switch at mesh 6.
    switch = _switch(mesh_id=6)
    payload = bytearray.fromhex("00221106000600db1102010105ff0000000000")

    result = packet_parser._parse_device_status_command(payload, [switch])

    assert result == {f"{HOME_ID}-6": switch}
    assert switch.is_on is True and switch.brightness == 5


def test_raw_switch_bytes_are_logged_at_debug(mocker, caplog):
    switch = _switch(mesh_id=7)
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[switch])
    sync = "430000001a0000092901010606001007014cfef8383001141e000000000000"
    page = bytearray(24)
    page[0] = 7
    page[8] = 1
    pipe = bytearray.fromhex("00221106000600db1102010105ff0000000000")
    pipe[3:5] = (7).to_bytes(2, "little")

    with caplog.at_level("DEBUG", logger="opencync"):
        packet_parser.parse_packet(bytearray.fromhex(sync), PARSER_USER_ID)
        packet_parser._parse_device_status_pages_command(bytearray([0, 0, 0, 0, 1, 0]) + page, [switch])
        packet_parser._parse_device_status_command(pipe, [switch])

    lines = [r.getMessage() for r in caplog.records if "Raw switch status" in r.getMessage()]
    assert len(lines) == 3
    assert all(f"device_type_id={DIMMER_TYPE} mesh_id=7 bytes=" in line for line in lines)
    assert "(SYNC)" in lines[0] and "07014cfef8383001141e00" in lines[0]
    assert "(status page)" in lines[1] and bytes(page).hex() in lines[1]
    assert "(PIPE_SYNC)" in lines[2] and pipe.hex() in lines[2]


def test_light_parsing_still_works(mocker):
    light = CyncLight(True, True, 2345, 7, HOME_ID, "Bulb", 137, DeviceType.LIGHT, "AB", "ID1", "Code")
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[light])
    packet_parser.parse_packet(
        bytearray.fromhex("430000001a0000092901010606001007014cfef8383001141e000000000000"), PARSER_USER_ID)
    assert light._is_on is True and light._brightness == 0x4c


@pytest.mark.asyncio
async def test_no_neutral_dimmer_is_still_a_hub():
    """Type 55 can act as a Wi-Fi proxy: a CyncSwitch must stay in the hub list, and commands go through it."""
    assert CyncCapability.CAN_ACT_AS_WIFI_PROXY in _switch(DIMMER_TYPE).capabilities
    dimmer = _switch(DIMMER_TYPE, mesh_id=9)
    dimmer.mesh_device_id = 9
    bulb = CyncLight(True, False, 8, 4, HOME_ID, "Bulb", 17, DeviceType.LIGHT, None, None, None)
    home = CyncHome("Home", HOME_ID, [CyncRoom("Room", 1, HOME_ID, [], [dimmer, bulb])], [])
    device_storage.set_user_homes(HUBS_USER_ID, [home])
    client = CommandClient(User("access", "refresh", "authorize", HUBS_USER_ID, 0))
    client._device_statuses_updated = True
    client._tcp_manager = AsyncMock()

    await client.set_power_state(bulb, True)
    await client.set_brightness(dimmer, 20)

    hubs = [call.args[0] for call in client._tcp_manager.set_power_state.await_args_list]
    assert hubs == [dimmer]
    assert [c.args[0] for c in client._tcp_manager.set_brightness.await_args_list] == [dimmer]


FOUR_WIRE_DIMMER_TYPE = 48  # FourWireSwitchDimmerGen1, as captured by a tester on #32


def _sync_packet(entry_hex: str) -> bytearray:
    """A SYNC packet from device 2345 carrying one 16-byte state entry."""
    return bytearray.fromhex("430000001a" "00000929" "010106" "060010" + entry_hex)


@pytest.mark.parametrize("entry_hex, is_on, brightness", [
    ("02000000000000012801000000000000", False, 0),     # paddle off
    ("02016400000000010002000000000000", True, 100),    # paddle on
    ("02015a00000000013001000000000000", True, 90),     # dimming down
    ("02010500000000013001000000000000", True, 5),
    ("02011e00000000012801000000000000", True, 30),     # dimming up
])
def test_captured_dimmer_sync_entries(mocker, entry_hex, is_on, brightness):
    # Real SYNC entries from two type 48 dimmers (mesh IDs 1 and 2) driven from the wall paddle.
    switch = CyncSwitch(True, True, 2345, 2, HOME_ID, "Mantle Lights", FOUR_WIRE_DIMMER_TYPE, DeviceType.SWITCH,
                        "AB", "ID1", "Code")
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[switch])

    parsed = packet_parser.parse_packet(_sync_packet(entry_hex), PARSER_USER_ID)

    assert parsed.data == {f"{HOME_ID}-2": switch}
    assert switch.is_on is is_on and switch.brightness == brightness


def test_both_copies_of_a_relayed_dimmer_change_give_the_same_state(mocker):
    # Each on/off arrived twice, once per Wi-Fi switch, differing only in bytes 8 and 9.
    switch = CyncSwitch(True, True, 2345, 1, HOME_ID, "Play Room Lights", FOUR_WIRE_DIMMER_TYPE, DeviceType.SWITCH,
                        "AB", "ID1", "Code")
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[switch])

    for first, second, is_on, brightness in [
        ("01016400000000013002000000000000", "01016400000000010001000000000000", True, 100),
        ("01000000000000013002000000000000", "01000000000000010001000000000000", False, 0),
    ]:
        packet_parser.parse_packet(_sync_packet(first), PARSER_USER_ID)
        after_first = (switch.is_on, switch.brightness)
        packet_parser.parse_packet(_sync_packet(second), PARSER_USER_ID)

        assert after_first == (switch.is_on, switch.brightness) == (is_on, brightness)
