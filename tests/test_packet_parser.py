import pytest

from opencync import CyncLight
from opencync.devices.device_types import DeviceType
from opencync.devices.devices import CyncPlug
from opencync.devices.groups import CyncHome
from opencync.tcp import packet_parser
from opencync.tcp.packet import MessageType, PipeCommandCode
from tests import TEST_USER_ID

TEST_HOME = CyncHome("test_home", 5432, [], [])

def test_login_packet():
    login_response = bytearray.fromhex("18000000020000")
    parsed_message = packet_parser.parse_packet(login_response, TEST_USER_ID)

    assert parsed_message.message_type == MessageType.LOGIN.value
    assert parsed_message.version == 0
    assert parsed_message.device_id is None
    assert parsed_message.is_response is True
    assert parsed_message.command_code is None
    assert parsed_message.data is None

def test_probe_packet():
    probe_response = bytearray.fromhex("ab00000149499602D273656E736F7273446174613A5B7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D2C7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D2C7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D2C7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D5D")
    parsed_message = packet_parser.parse_packet(probe_response, TEST_USER_ID)

    expected_data = bytearray.fromhex("73656E736F7273446174613A5B7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D2C7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D2C7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D2C7B2254797065223A224E6F6E65222C2254656D7065726174757265223A6E756C6C2C2248756D6964697479223A6E756C6C2C22416374697665223A66616C73652C2242617474223A6E756C6C7D5D")

    assert parsed_message.message_type == MessageType.PROBE.value
    assert parsed_message.version == 3
    assert parsed_message.device_id == 1234567890
    assert parsed_message.is_response is True
    assert parsed_message.command_code is None
    assert parsed_message.data == expected_data

def test_pipe_packet(mocker):
    device_1234 = CyncLight(True, True, 1234, 4, 5432, "Device 1", 137, DeviceType.LIGHT, "123456ABCDEF", "ID1","Code")
    device_2345 = CyncLight(True, True, 2345, 7, 5432, "Device 2", 137, DeviceType.LIGHT, "223456ABCDEF", "ID1","Code")
    device_3456 = CyncLight(True, True, 3456, 2, 5432, "Device 3", 137, DeviceType.LIGHT, "323456ABCDEF", "ID1","Code")
    device_4567 = CyncLight(True, True, 4567, 232, 5432, "Device 4", 137, DeviceType.LIGHT, "423456ABCDEF", "ID1","Code")
    device_5678 = CyncLight(True, True, 5678, 30, 5432, "Device 5", 137, DeviceType.LIGHT, "523456ABCDEF", "ID1","Code")

    mocked_devices = [
        device_1234,
        device_2345,
        device_3456,
        device_4567,
        device_5678
    ]
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=mocked_devices)

    pipe_response = bytearray.fromhex("730000009100000d8002e5007e01010000f9527d5e000500000005000400890100008901010000005000000039000000d796ff0007000001000000010000000000000000fe000000f8383000020000010000000101000000410000001e00000000000000e800000100000001010000005000000039000000000000001e0000010000000101000000500000003900000000000000d17e")
    parsed_message = packet_parser.parse_packet(pipe_response, TEST_USER_ID)

    expected_device_data = {
        "5432-4":   device_1234,
        "5432-7":   device_2345,
        "5432-2":   device_3456,
        "5432-232": device_4567,
        "5432-30":  device_5678,
    }

    assert parsed_message.message_type == MessageType.PIPE.value
    assert parsed_message.version == 3
    assert parsed_message.device_id == 3456
    assert parsed_message.is_response is False
    assert parsed_message.command_code is PipeCommandCode.QUERY_DEVICE_STATUS_PAGES.value
    assert parsed_message.data == expected_device_data

def test_pipe_packet_skips_unknown_mesh_id(mocker):
    # Same status page as test_pipe_packet, but mesh ID 7 (second entry) is not on the account.
    # The other four devices must still be parsed instead of the whole page being dropped.
    device_1234 = CyncLight(True, True, 1234, 4, 5432, "Device 1", 137, DeviceType.LIGHT, "123456ABCDEF", "ID1","Code")
    device_3456 = CyncLight(True, True, 3456, 2, 5432, "Device 3", 137, DeviceType.LIGHT, "323456ABCDEF", "ID1","Code")
    device_4567 = CyncLight(True, True, 4567, 232, 5432, "Device 4", 137, DeviceType.LIGHT, "423456ABCDEF", "ID1","Code")
    device_5678 = CyncLight(True, True, 5678, 30, 5432, "Device 5", 137, DeviceType.LIGHT, "523456ABCDEF", "ID1","Code")
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices",
                 return_value=[device_1234, device_3456, device_4567, device_5678])

    pipe_response = bytearray.fromhex("730000009100000d8002e5007e01010000f9527d5e000500000005000400890100008901010000005000000039000000d796ff0007000001000000010000000000000000fe000000f8383000020000010000000101000000410000001e00000000000000e800000100000001010000005000000039000000000000001e0000010000000101000000500000003900000000000000d17e")
    parsed_message = packet_parser.parse_packet(pipe_response, TEST_USER_ID)

    assert parsed_message.command_code is PipeCommandCode.QUERY_DEVICE_STATUS_PAGES.value
    assert parsed_message.data == {
        "5432-4":   device_1234,
        "5432-2":   device_3456,
        "5432-232": device_4567,
        "5432-30":  device_5678,
    }

def test_device_status_pages_ignores_short_non_page_payload():
    # Captured 20-byte payload that arrives under the status-pages command code. Bytes 4-5 read as a count of
    # 65280 and bytes 6-7 as "mesh ID" 60159; it is not a status page and must be ignored without raising.
    bulb = CyncLight(False, False, None, 1, 5432, "Bulb 1", 137, DeviceType.LIGHT, None, None, None)
    for payload in ("1622331100ffffea110211a10101010000000000", "4501001100ffffea110211a10101010000000000"):
        assert packet_parser._parse_device_status_pages_command(bytearray.fromhex(payload), [bulb]) == {}
    assert bulb.is_online is False

def test_device_status_pages_unknown_mesh_id_keeps_later_entries():
    # A captured 16-entry status page (one plug, mesh 15, then fifteen bulbs). Mesh 8, the first bulb entry,
    # is left off the account: every entry after it must still parse and keep its online flag.
    page = bytearray.fromhex(
        "1000000010000f00ac010000ac010000000064000000000000000000000008000001000000010100000005000000ff00"
        "0000000000000100000100000001010000004c000000ff0000000000000005000001000000010100000005000000ff00"
        "00000000000004000001000000010100000005000000ff000000000000000a000001000000010100000020000000ff00"
        "0000000000000b000001000000010100000020000000ff0000000000000006000001000000010100000005000000ff00"
        "00000000000002000001000000010100000005000000ff0000000000000007000001000000010100000005000000ff00"
        "00000000000003000001000000010100000005000000ff000000000000000c000001000000010100000064000000ff00"
        "0000000000000e000001000000010100000064000000ff000000000000000d000001000000010100000064000000ff00"
        "00000000000009000001000000010100000005000000ff00000000000000100000010000000100000000000000000000"
        "000000000000")
    bulbs = {mesh: CyncLight(False, False, None, mesh, 5432, f"Bulb {mesh}", 137, DeviceType.LIGHT, None, None, None)
             for mesh in range(1, 17) if mesh not in (8, 15)}

    parsed = packet_parser._parse_device_status_pages_command(page, list(bulbs.values()))

    assert set(parsed) == {f"5432-{mesh}" for mesh in bulbs}
    assert all(bulb.is_online for bulb in bulbs.values())
    assert bulbs[1]._is_on is True and bulbs[1]._brightness == 0x4c
    assert bulbs[16]._is_on is False

def test_thermostat_sync_packet(mocker):
    device_3456 = CyncLight(True, True, 3456, 2, 5432, "Device 3", 224, DeviceType.LIGHT, "323456ABCDEF", "ID1","Code")

    mocked_devices = [
        device_3456
    ]
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=mocked_devices)

    pipe_response = bytearray.fromhex("430000026700000d8001010657925d73656e736f7273446174613a5b7b2254797065223a22696e7465726e616c222c2254656d7065726174757265223a2237352e3946222c2248756d6964697479223a35302c22416374697665223a747275657d2c7b2254797065223a22736176616e742073656e736f72222c2250696e436f6465223a353332342c2254656d7065726174757265223a2237352e3746222c2248756d6964697479223a34382c22416374697665223a66616c73652c2242617474223a22322e3837227d2c7b2254797065223a22736176616e742073656e736f72222c2250696e436f6465223a353134302c2254656d7065726174757265223a2237352e3246222c2248756d6964697479223a35302c22416374697665223a66616c73652c2242617474223a22322e3930227d2c7b2254797065223a224e6f6e65222c2254656d7065726174757265223a6e756c6c2c2248756d6964697479223a6e756c6c2c22416374697665223a66616c73652c2242617474223a6e756c6c7d2c7b2254797065223a224e6f6e65222c2254656d7065726174757265223a6e756c6c2c2248756d6964697479223a6e756c6c2c22416374697665223a66616c73652c2242617474223a6e756c6c7d2c7b2254797065223a224e6f6e65222c2254656d7065726174757265223a6e756c6c2c2248756d6964697479223a6e756c6c2c22416374697665223a66616c73652c2242617474223a6e756c6c7d2c7b2254797065223a224e6f6e65222c2254656d7065726174757265223a6e756c6c2c2248756d6964697479223a6e756c6c2c22416374697665223a66616c73652c2242617474223a6e756c6c7d5d")

    with pytest.raises(NotImplementedError):
        packet_parser.parse_packet(pipe_response, TEST_USER_ID)

def test_light_sync_packet(mocker):
    device_2345 = CyncLight(True, True, 2345, 7, 5432, "Device 2", 137, DeviceType.LIGHT, "223456ABCDEF", "ID1","Code")

    mocked_devices = [
        device_2345
    ]
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=mocked_devices)

    pipe_response = bytearray.fromhex("430000001a0000092901010606001007014cfef8383001141e000000000000")
    parsed_message = packet_parser.parse_packet(pipe_response, TEST_USER_ID)

    expected_device_data = {
        "5432-7": device_2345
    }

    assert parsed_message.message_type == MessageType.SYNC.value
    assert parsed_message.version == 3
    assert parsed_message.device_id == 2345
    assert parsed_message.is_response is False
    assert parsed_message.command_code is None
    assert parsed_message.data == expected_device_data

def test_multi_entry_light_sync_packet(mocker):
    # Captured from a GE Cync plug acting as hub after turning several bulbs on in quick succession, with the
    # hub's device ID replaced by 2345. Two entries: mesh IDs 6 and 2, each on at brightness 5.
    hub = CyncLight(True, True, 2345, 7, 5432, "Hub", 137, DeviceType.LIGHT, "223456ABCDEF", "ID1", "Code")
    bulb_6 = CyncLight(True, False, None, 6, 5432, "Bulb 6", 137, DeviceType.LIGHT, None, None, None)
    bulb_2 = CyncLight(True, False, None, 2, 5432, "Bulb 2", 137, DeviceType.LIGHT, None, None, None)
    bulb_6.update_state(False, 100)
    bulb_2.update_state(False, 100)
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[hub, bulb_6, bulb_2])

    sync_response = bytearray.fromhex("430000002d00000929010106060010060105ff00000001ff0f000000000000070010020105ff00000001ff0f000000000000")
    parsed_message = packet_parser.parse_packet(sync_response, TEST_USER_ID)

    assert parsed_message.message_type == MessageType.SYNC.value
    assert parsed_message.device_id == 2345
    assert parsed_message.data == {"5432-6": bulb_6, "5432-2": bulb_2}
    assert bulb_6._is_on is True and bulb_6._brightness == 5
    assert bulb_2._is_on is True and bulb_2._brightness == 5

def test_sync_packet_skips_unknown_mesh_id(mocker):
    # Three entries with an unknown mesh ID (9) in the middle: the known devices on either side still update.
    hub = CyncLight(True, True, 2345, 7, 5432, "Hub", 137, DeviceType.LIGHT, "223456ABCDEF", "ID1", "Code")
    bulb_6 = CyncLight(True, False, None, 6, 5432, "Bulb 6", 137, DeviceType.LIGHT, None, None, None)
    bulb_2 = CyncLight(True, False, None, 2, 5432, "Bulb 2", 137, DeviceType.LIGHT, None, None, None)
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[hub, bulb_6, bulb_2])

    sync_response = bytearray.fromhex(
        "4300000040" "00000929" "010106"
        "060010" "060132ff00000001ff0f000000000000"
        "070010" "090164ff00000001ff0f000000000000"
        "080010" "020000ff00000001ff0f000000000000")
    parsed_message = packet_parser.parse_packet(sync_response, TEST_USER_ID)

    assert parsed_message.data == {"5432-6": bulb_6, "5432-2": bulb_2}
    assert bulb_6._is_on is True and bulb_6._brightness == 0x32
    assert bulb_2._is_on is False

def _pipe_sync_devices():
    hub = CyncPlug(True, True, 2345, 15, 5432, "Hub Plug", 172, DeviceType.PLUG, "223456ABCDEF", "ID1", "Code")
    bulb_6 = CyncLight(True, False, None, 6, 5432, "Bulb 6", 17, DeviceType.LIGHT, None, None, None)
    return hub, bulb_6

def test_pipe_sync_device_status_on(mocker):
    # Captured from a GE Cync plug hub right after a turn-on command (hub device ID replaced by 2345):
    # mesh ID 6, on, brightness 5.
    hub, bulb_6 = _pipe_sync_devices()
    bulb_6.update_state(False, 100)
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[hub, bulb_6])

    packet = bytearray.fromhex("830000002500000929005f007e09010000fadb130060221106000600db1102010105ff0000000000817e")
    parsed_message = packet_parser.parse_packet(packet, TEST_USER_ID)

    assert parsed_message.message_type == MessageType.PIPE_SYNC.value
    assert parsed_message.device_id == 2345
    assert parsed_message.command_code == PipeCommandCode.DEVICE_STATUS.value
    assert parsed_message.data == {"5432-6": bulb_6}
    assert bulb_6._is_on is True and bulb_6._brightness == 5

def test_pipe_sync_device_status_off(mocker):
    # Same bulb ten seconds later, after a turn-off command: off, brightness kept at 5.
    hub, bulb_6 = _pipe_sync_devices()
    bulb_6.update_state(True, 5)
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[hub, bulb_6])

    packet = bytearray.fromhex("83000000250000092900680 07e11010000fadb130068221106000600db1102010005ff0000000000887e".replace(" ", ""))
    parsed_message = packet_parser.parse_packet(packet, TEST_USER_ID)

    assert parsed_message.data == {"5432-6": bulb_6}
    assert bulb_6._is_on is False and bulb_6._brightness == 5

def test_pipe_sync_other_payload_ignored(mocker):
    # The same command code also carries a different 20-byte payload (22 33 ... ea 11 ...); it is not light
    # state, so nothing is updated.
    hub, bulb_6 = _pipe_sync_devices()
    bulb_6.update_state(True, 50)
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[hub, bulb_6])

    packet = bytearray.fromhex("830000002600000929005e007e29000000fadb14001d22330f00ffffea11020fa10108010000000000257e")
    parsed_message = packet_parser.parse_packet(packet, TEST_USER_ID)

    assert parsed_message.message_type == MessageType.PIPE_SYNC.value
    assert parsed_message.data == {}
    assert bulb_6._is_on is True and bulb_6._brightness == 50

def test_pipe_sync_unknown_mesh_id_ignored(mocker):
    hub, _ = _pipe_sync_devices()
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[hub])

    packet = bytearray.fromhex("830000002500000929005f007e09010000fadb130060221106000600db1102010105ff0000000000817e")
    parsed_message = packet_parser.parse_packet(packet, TEST_USER_ID)

    assert parsed_message.data == {}

def test_bad_checksum(mocker):
    device_3456 = CyncLight(True, True, 3456, 2, 5432, "Device 3", 224, DeviceType.LIGHT, "323456ABCDEF", "ID1","Code")

    mocked_devices = [
        device_3456
    ]
    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=mocked_devices)

    pipe_response = bytearray.fromhex("730000009100000d8002e5007e01010000f9527d5e000500000005000400890100008901010000005000000039000000d796ff0007000001000000010000000000000000fe000000f8383000020000010000000101000000410000001e00000000000000e800000100000001010000005000000039000000000000001e0000010000000101000000500000003900000000000000127e")

    with pytest.raises(ValueError, match='Invalid checksum for inner packet frame'):
        packet_parser.parse_packet(pipe_response, TEST_USER_ID)

def test_outdoor_plug_sync_packet(mocker):
    # Two outlets share isolated_mesh_id=6 but differ by mesh_group_id (1=left, 2=right)
    left_outlet = CyncPlug(True, True, 1234, 1006, 5432, "Left Outlet", 67, DeviceType.PLUG, "654321FEDCBA", "ID1", "Code")
    right_outlet = CyncPlug(True, True, 1234, 2006, 5432, "Right Outlet", 67, DeviceType.PLUG, "654321ABCDEF", "ID1", "Code")

    mocker.patch("opencync.devices.device_storage.get_associated_home_devices", return_value=[left_outlet, right_outlet])

    # Packet: device_id=1234, marker 010106, one entry: mesh_id=6, is_on=1, outlet_indicator=2 (right outlet on)
    sync_response = bytearray.fromhex("4300000011000004d201010600000706010200000000")
    parsed_message = packet_parser.parse_packet(sync_response, TEST_USER_ID)

    assert parsed_message.message_type == MessageType.SYNC.value
    assert parsed_message.device_id == 1234
    assert not left_outlet._is_on
    assert right_outlet._is_on

def test_incorrect_length():
    pipe_response = bytearray.fromhex("430000001c0000092901010606001007014cfef8383001141e000000000000")
    with pytest.raises(ValueError, match='Provided packet length did not match actual packet length. Expected: 28, got: 26'):
        packet_parser.parse_packet(pipe_response, TEST_USER_ID)
