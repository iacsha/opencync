"""The ping loop doubles as a watchdog. A half-open connection still accepts writes, so before this, pings kept going
out, nothing came back, and the client never reconnected: commands were sent "via hubs" and silently went nowhere."""
import asyncio
import socket
from unittest.mock import AsyncMock, MagicMock

import pytest

from opencync.tcp import inner_packet_builder, packet_builder, tcp_manager
from opencync.tcp.packet import MessageType, ParsedMessage, PipeCommandCode
from opencync.tcp.tcp_manager import CyncTcpProtocol, TcpManager


@pytest.fixture(autouse=True)
def no_login(monkeypatch):
    # connection_made sends a login packet; these tests only care about timing.
    monkeypatch.setattr(CyncTcpProtocol, "_log_in", lambda self: None)


@pytest.fixture(autouse=True)
def keep_packet_counter(monkeypatch):
    # Building status queries advances the global packet counters; test_packet_builder expects it untouched.
    monkeypatch.setattr(packet_builder, "_packet_counter", packet_builder._packet_counter)
    monkeypatch.setattr(inner_packet_builder, "_inner_packet_counter", inner_packet_builder._inner_packet_counter)


@pytest.fixture
def fast_heartbeat(monkeypatch):
    monkeypatch.setattr(tcp_manager, "_HEARTBEAT_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(tcp_manager, "_HEARTBEAT_TIMEOUT_SECONDS", 0.15)


def _manager(login_acknowledged=True):
    manager = TcpManager.__new__(TcpManager)  # skip __init__, which opens a connection
    manager._transport = MagicMock()
    manager._protocol = CyncTcpProtocol(asyncio.Queue(), MagicMock())
    manager._login_acknowledged = login_acknowledged
    manager._status_query_pending_since = None
    manager._shutting_down = False
    manager._reconnect_task = None
    manager._heartbeat_task = None
    manager._process_packet_task = None
    return manager


def test_silent_connection_is_aborted(fast_heartbeat):
    async def run():
        manager = _manager()
        manager._protocol.connection_made(MagicMock())
        await asyncio.wait_for(manager._send_pings(), timeout=2)  # returns once the watchdog fires
        return manager

    manager = asyncio.run(run())
    manager._transport.abort.assert_called_once()
    manager._transport.write.assert_called_with(tcp_manager._PING_PACKET)


def test_live_connection_keeps_pinging(fast_heartbeat):
    async def run():
        manager = _manager()
        manager._protocol.connection_made(MagicMock())

        async def server_replies():
            while True:
                await asyncio.sleep(0.01)
                manager._protocol.data_received(b"\xd8\x00\x00\x00\x00")

        replies = asyncio.create_task(server_replies())
        pings = asyncio.create_task(manager._send_pings())
        await asyncio.sleep(0.3)  # several timeout windows
        pings.cancel()
        replies.cancel()
        return manager

    manager = asyncio.run(run())
    manager._transport.abort.assert_not_called()
    assert manager._transport.write.call_count >= 3


def test_watchdog_fires_even_if_login_never_acknowledged(fast_heartbeat):
    async def run():
        manager = _manager(login_acknowledged=False)
        manager._protocol.connection_made(MagicMock())
        await asyncio.wait_for(manager._send_pings(), timeout=2)
        return manager

    manager = asyncio.run(run())
    manager._transport.abort.assert_called_once()
    manager._transport.write.assert_not_called()


def test_any_data_resets_the_silence_timer():
    async def run():
        protocol = CyncTcpProtocol(asyncio.Queue(), MagicMock())
        assert protocol.seconds_since_last_data() == 0  # not connected yet: never reports silence
        protocol.connection_made(MagicMock())
        await asyncio.sleep(0.05)
        before = protocol.seconds_since_last_data()
        protocol.data_received(b"\xd8\x00\x00\x00\x00")  # unparsed pong still counts as life
        return before, protocol.seconds_since_last_data()

    before, after = asyncio.run(run())
    assert before >= 0.04
    assert after < before


def test_tcp_keepalive_enabled():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        transport = MagicMock()
        transport.get_extra_info.return_value = sock
        TcpManager._enable_tcp_keepalive(transport)
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
        if hasattr(socket, "TCP_KEEPIDLE"):
            assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == 60
    finally:
        sock.close()


def test_tcp_keepalive_tolerates_missing_socket():
    transport = MagicMock()
    transport.get_extra_info.return_value = None
    TcpManager._enable_tcp_keepalive(transport)
    TcpManager._enable_tcp_keepalive(None)


def _hub(device_id=2345):
    hub = MagicMock()
    hub.device_id = device_id
    return hub


def _status_page_reply():
    return ParsedMessage(MessageType.PIPE.value, True, 2345, {}, 1, PipeCommandCode.QUERY_DEVICE_STATUS_PAGES.value)


def test_unanswered_status_query_triggers_reconnect_even_while_pings_are_answered(fast_heartbeat, monkeypatch):
    # The failure seen in production: the connection stays up, but hub status stops coming back.
    monkeypatch.setattr(tcp_manager, "_STATUS_REPLY_TIMEOUT_SECONDS", 0.2)

    async def run():
        manager = _manager()
        manager._protocol.connection_made(MagicMock())
        await manager.update_mesh_devices([_hub()])

        async def pongs():
            while True:
                await asyncio.sleep(0.01)
                manager._protocol.data_received(b"\xd8\x00\x00\x00\x00")

        chatter = asyncio.create_task(pongs())
        await asyncio.wait_for(manager._send_pings(), timeout=2)
        chatter.cancel()
        return manager

    manager = asyncio.run(run())
    manager._transport.abort.assert_called_once()


def test_status_page_reply_clears_the_pending_query():
    async def run():
        manager = _manager()
        manager._client_callback = AsyncMock()
        manager._packet_queue = asyncio.Queue()
        await manager.update_mesh_devices([_hub()])
        assert manager._status_query_pending_since is not None
        manager._packet_queue.put_nowait(_status_page_reply())
        manager._packet_queue.shutdown()
        await manager._process_packets()
        return manager

    manager = asyncio.run(run())
    assert manager._status_query_pending_since is None
    manager._client_callback.assert_awaited_once()


def test_deadline_runs_from_the_oldest_unanswered_query():
    async def run():
        manager = _manager()
        await manager.update_mesh_devices([_hub()])
        first = manager._status_query_pending_since
        await asyncio.sleep(0.02)
        await manager.update_mesh_devices([_hub()])
        return first, manager._status_query_pending_since

    first, after_second_poll = asyncio.run(run())
    assert after_second_poll == first


def test_answered_polls_never_trip_the_status_watchdog(fast_heartbeat, monkeypatch):
    monkeypatch.setattr(tcp_manager, "_STATUS_REPLY_TIMEOUT_SECONDS", 0.1)

    async def run():
        manager = _manager()
        manager._client_callback = AsyncMock()
        manager._packet_queue = asyncio.Queue()
        manager._protocol.connection_made(MagicMock())
        processing = asyncio.create_task(manager._process_packets())

        async def poll_and_answer():
            while True:
                await manager.update_mesh_devices([_hub()])
                await asyncio.sleep(0.01)
                manager._protocol.data_received(b"\xd8\x00\x00\x00\x00")
                manager._packet_queue.put_nowait(_status_page_reply())
                await asyncio.sleep(0.02)

        poller = asyncio.create_task(poll_and_answer())
        pings = asyncio.create_task(manager._send_pings())
        await asyncio.sleep(0.6)
        for task in (poller, pings, processing):
            task.cancel()
        return manager

    manager = asyncio.run(run())
    manager._transport.abort.assert_not_called()


def test_shut_down_does_not_hang_without_login_and_cancels_pending_reconnect():
    async def run():
        manager = _manager(login_acknowledged=False)
        manager._reconnect_task = asyncio.create_task(asyncio.sleep(10))
        await asyncio.wait_for(manager.shut_down(), timeout=1)
        await asyncio.sleep(0)
        return manager

    manager = asyncio.run(run())
    assert manager._reconnect_task.cancelled()
    manager._transport.write.assert_not_called()


def test_crashed_heartbeat_drops_the_connection():
    async def run():
        manager = _manager()
        future = asyncio.get_running_loop().create_future()
        future.set_exception(RuntimeError("boom"))
        manager._heartbeat_finished(future)
        return manager

    manager = asyncio.run(run())
    manager._transport.abort.assert_called_once()


def test_silent_server_reconnects_once_per_timeout_and_stops_after_shut_down(fast_heartbeat, monkeypatch):
    """Real sockets against a local server that accepts and never answers (plain TCP: ssl_context=False)."""
    monkeypatch.setattr(tcp_manager, "_RECONNECT_DELAY_SECONDS", 0.01)

    async def run():
        connections = []

        async def silent(reader, writer):
            connections.append(writer)
            try:
                await reader.read()
            finally:
                writer.close()

        server = await asyncio.start_server(silent, "127.0.0.1", 0)
        monkeypatch.setattr(tcp_manager, "TCP_API_HOSTNAME", "127.0.0.1")
        monkeypatch.setattr(tcp_manager, "TCP_API_TLS_PORT", server.sockets[0].getsockname()[1])

        manager = TcpManager(MagicMock(), AsyncMock(), ssl_context=False)
        await asyncio.sleep(1.0)

        live_heartbeats = [t for t in asyncio.all_tasks() if t.get_name() == "Send Heartbeats" and not t.done()]
        live_reconnects = [t for t in asyncio.all_tasks() if t.get_name() == "Reconnect to Cync" and not t.done()]
        keepalive = None
        for _ in range(100):  # the watchdog keeps dropping connections: read options from one that is still open
            transport = manager._transport
            if transport is not None and not transport.is_closing():
                try:
                    keepalive = transport.get_extra_info("socket").getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
                    break
                except OSError:
                    pass
            await asyncio.sleep(0.005)

        await manager.shut_down()
        await asyncio.sleep(0.1)
        after_shutdown = len(connections)
        await asyncio.sleep(0.4)

        server.close()
        return len(connections), after_shutdown, live_heartbeats, live_reconnects, keepalive

    total, after_shutdown, live_heartbeats, live_reconnects, keepalive = asyncio.run(run())
    assert total >= 3  # each silent connection was dropped and rebuilt
    assert total == after_shutdown  # no reconnect after shut_down
    assert len(live_heartbeats) <= 1
    assert len(live_reconnects) <= 1
    assert keepalive  # SO_KEEPALIVE set on the real transport socket
