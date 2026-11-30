"""
This TCP manager is responsible for maintaining the open TCP connection against the Cync server, and sending/receiving
packets associated with device events.
"""

from __future__ import annotations

from asyncio import CancelledError, QueueShutDown
from typing import TYPE_CHECKING

import asyncio
import logging
import socket
import ssl
import struct
from typing import Callable

from opencync import User
from . import packet_builder, packet_parser
from .packet import MessageType, PipeCommandCode

if TYPE_CHECKING:
    from opencync.devices import CyncDevice

TCP_API_HOSTNAME = "cm-sec.gelighting.com"
TCP_API_TLS_PORT = 23779
_CONNECTION_LOST_STRING = "CyncConnectionLost"

# The server answers every ping, so a connection that has been silent for several ping intervals is dead even if the
# socket still accepts writes (a half-open connection, e.g. after a NAT or server-side drop without a FIN/RST).
_HEARTBEAT_INTERVAL_SECONDS = 20
_HEARTBEAT_TIMEOUT_SECONDS = 70
_PING_PACKET = bytes.fromhex('d300000000')

# A connection can also stay alive (pings answered) while the server stops relaying anything from the hubs, so device
# state silently goes stale and commands go nowhere. Status queries are normally answered within a second; if one has
# gone unanswered this long, reconnect. Callers that poll (Home Assistant polls every 30 s) are covered automatically.
_STATUS_REPLY_TIMEOUT_SECONDS = 150

# Linux sends no keepalive probes while data is unacknowledged, which is exactly the half-open case: bound how long
# written data may stay unacknowledged instead.
_TCP_USER_TIMEOUT_MS = 90_000

_RECONNECT_DELAY_SECONDS = 10

class TcpManager:
    _LOGGER = logging.getLogger(__name__)

    def __init__(self, user: User, client_callback: Callable, ssl_context: ssl.SSLContext = None, ssl_context_no_verify: ssl.SSLContext = None):
        self._user = user

        self._packet_queue = None
        self._client_callback = client_callback

        self._ssl_context = ssl_context
        self._ssl_context_no_verify = ssl_context_no_verify

        self._login_acknowledged = False

        self._tcp_client_startup = asyncio.create_task(self._start_tcp_client())
        self._process_packet_task = None
        self._heartbeat_task = None
        self._reconnect_task = None
        self._status_query_pending_since = None
        self._shutting_down = False
        self._transport = None
        self._protocol = None

    async def _start_tcp_client(self, delay_seconds: int | None = None):
        connected = False

        if delay_seconds:
            await asyncio.sleep(delay_seconds)

        while not connected:
            try:
                await self._establish_tcp_connection()
            except Exception:
                self._LOGGER.error("Failed to connect to Cync server. Retrying in 5 seconds...")
                await asyncio.sleep(5)
            else:
                connected = True
                self._enable_tcp_keepalive(self._transport)
                self._status_query_pending_since = None

                self._process_packet_task = asyncio.create_task(self._process_packets(), name="Process Cync Packets")
                self._heartbeat_task = asyncio.create_task(self._send_pings(), name="Send Heartbeats")
                self._heartbeat_task.add_done_callback(self._heartbeat_finished)

                self._process_packet_task.add_done_callback(self._read_task_finished)

    @staticmethod
    def _enable_tcp_keepalive(transport):
        """Ask the OS to probe an idle connection, as a second line of defence behind the ping watchdog."""

        sock = transport.get_extra_info("socket") if transport is not None else None
        if sock is None:
            return
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            for option, value in (("TCP_KEEPIDLE", 60), ("TCP_KEEPINTVL", 20), ("TCP_KEEPCNT", 3),
                                  ("TCP_USER_TIMEOUT", _TCP_USER_TIMEOUT_MS)):
                if hasattr(socket, option):
                    sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, option), value)
        except OSError:
            TcpManager._LOGGER.debug("Could not enable TCP keepalive on the Cync connection.")

    async def _establish_tcp_connection(self):
        if self._ssl_context is None:
            context = ssl.create_default_context()
        else:
            context = self._ssl_context

        self._packet_queue = asyncio.Queue()

        try:
            self._transport, self._protocol = await asyncio.get_event_loop().create_connection(lambda: CyncTcpProtocol(self._packet_queue, self._user), host=TCP_API_HOSTNAME, port=TCP_API_TLS_PORT, ssl=context)
        except Exception:
            # Normally this isn't something you'd want to do.
            # However, Cync's server has a 2+ year expired certificate and the common name doesn't match.
            # Why they haven't renewed/fixed it, and why their devices allow this, who knows...
            self._LOGGER.debug("Could not connect to Cync TCP server with strict TLS. Using relaxed TLS.")

            if self._ssl_context_no_verify is None:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            else:
                context = self._ssl_context_no_verify

            self._transport, self._protocol = await asyncio.get_event_loop().create_connection(lambda: CyncTcpProtocol(self._packet_queue, self._user), host=TCP_API_HOSTNAME, port=TCP_API_TLS_PORT, ssl=context)

    async def _process_packets(self):
        """Process parsed packets as they're added to the async queue."""

        while True:
            try:
                parsed_packet = await self._packet_queue.get()
            except QueueShutDown:
                self._LOGGER.debug("Shutting down queue")
                break

            if parsed_packet == _CONNECTION_LOST_STRING:
                self._process_packet_task.cancel()
                self._schedule_reconnect()
            else:
                match parsed_packet.message_type:
                    case MessageType.LOGIN.value:
                        self._login_acknowledged = True
                    case MessageType.PIPE.value if parsed_packet.command_code == PipeCommandCode.QUERY_DEVICE_STATUS_PAGES.value:
                        self._status_query_pending_since = None
                    case MessageType.DISCONNECT.value:
                        self._login_acknowledged = False
                        raise ConnectionClosedError

                await self._client_callback(parsed_packet)

    def _read_task_finished(self, future):
        self._packet_queue.shutdown()
        self._transport.close()

        try:
            self._login_acknowledged = False
            self._heartbeat_task.cancel()
            future.result()
        except CancelledError:
            self._LOGGER.info("Cync client shutting down")
        except Exception:
            self._schedule_reconnect()

    def _schedule_reconnect(self):
        if self._shutting_down:
            return
        self._LOGGER.error("Cync server connection closed. Reconnecting in %d seconds...", _RECONNECT_DELAY_SECONDS)
        # Keep a reference: an unreferenced task can be garbage-collected mid-sleep, and shut_down() must cancel it.
        self._reconnect_task = asyncio.create_task(self._start_tcp_client(_RECONNECT_DELAY_SECONDS),
                                                   name="Reconnect to Cync")

    def _heartbeat_finished(self, future):
        """If the watchdog itself dies, the connection would never be checked again: drop it so it gets rebuilt."""

        if future.cancelled():
            return
        exception = future.exception()
        if exception is not None and not self._shutting_down:
            self._LOGGER.error("Cync heartbeat failed, reconnecting: %s", exception)
            if self._transport is not None:
                self._transport.abort()

    async def _send_request(self, request):
        while not self._login_acknowledged:
            await asyncio.sleep(1)
            self._LOGGER.debug("Awaiting login acknowledge before sending request.")
        self._transport.write(request)

    async def _send_pings(self):
        """Periodically send a ping to the Cync server as a connection heartbeat.

        Also acts as a watchdog: if nothing at all has been received for _HEARTBEAT_TIMEOUT_SECONDS (no ping replies,
        no status pushes, no login acknowledgement), the connection is aborted so the normal reconnect path runs.
        """

        while True:
            await asyncio.sleep(_HEARTBEAT_INTERVAL_SECONDS)

            silent_for = self._protocol.seconds_since_last_data() if self._protocol is not None else 0
            if silent_for > _HEARTBEAT_TIMEOUT_SECONDS:
                self._LOGGER.warning(
                    "No data from Cync server in %d seconds. Dropping the connection to reconnect.", silent_for
                )
                self._transport.abort()
                return

            pending_since = self._status_query_pending_since
            if pending_since is not None:
                unanswered_for = asyncio.get_running_loop().time() - pending_since
                if unanswered_for > _STATUS_REPLY_TIMEOUT_SECONDS:
                    self._LOGGER.warning(
                        "Cync server has not answered a device status query in %d seconds. Dropping the connection "
                        "to reconnect.", unanswered_for
                    )
                    self._transport.abort()
                    return

            # Don't block on login here: if the login is never acknowledged, the watchdog above must still fire.
            if self._login_acknowledged:
                self._transport.write(_PING_PACKET)

    async def probe_devices(self, devices: list[CyncDevice]):
        """Probe all account devices to see which ones are responsive over Wi-Fi."""

        for device in devices:
            if device.bluetooth_only:
                # No Wi-Fi radio to probe, it is reached through a hub. Probing its stand-in ID is also unsafe:
                # the server has never issued that ID.
                continue
            probe_device_packet = packet_builder.build_probe_request_packet(device.device_id)
            await self._send_request(probe_device_packet)

    async def shut_down(self):
        """Shut down the Cync client connection."""

        self._shutting_down = True
        if self._reconnect_task is not None:
            self._reconnect_task.cancel()
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
        # Only say goodbye on a logged-in connection: _send_request waits for a login that may never come.
        if self._login_acknowledged and self._transport is not None:
            self._transport.write(bytes.fromhex('e30000000103'))
        if self._process_packet_task is not None:
            self._process_packet_task.cancel()

    async def update_mesh_devices(self, hub_devices: list[CyncDevice]):
        """Get new device state."""
        for hub_device in hub_devices:
            state_request_packet = packet_builder.build_state_query_request_packet(hub_device.device_id)
            await self._send_request(state_request_packet)
        if hub_devices and self._status_query_pending_since is None:
            # Measured from the oldest unanswered query, so steady polling can't keep pushing the deadline back.
            self._status_query_pending_since = asyncio.get_running_loop().time()

    async def set_power_state(self, hub_device: CyncDevice, mesh_id: int, mesh_group_id: int, is_on: bool):
        """Set device(s) to either on or off."""
        request_packet = packet_builder.build_power_state_request_packet(hub_device.device_id, mesh_id, mesh_group_id, is_on)
        await self._send_request(request_packet)

    async def set_brightness(self, hub_device: CyncDevice, mesh_id: int, brightness: int):
        """Sets the brightness."""
        request_packet = packet_builder.build_brightness_request_packet(hub_device.device_id, mesh_id, brightness)
        await self._send_request(request_packet)

    async def set_color_temp(self, hub_device: CyncDevice, mesh_id: int, color_temp: int):
        """Sets the color temperature."""
        request_packet = packet_builder.build_color_temp_request_packet(hub_device.device_id, mesh_id, color_temp)
        await self._send_request(request_packet)

    async def set_rgb(self, hub_device: CyncDevice, mesh_id: int, rgb: tuple[int, int, int]):
        """Sets the RGB color."""
        request_packet = packet_builder.build_rgb_request_packet(hub_device.device_id, mesh_id, rgb)
        await self._send_request(request_packet)

    async def set_combo(self, hub_device: CyncDevice, mesh_id: int, is_on: bool, brightness: int, color_temp: int | None, rgb: tuple[int, int, int] | None):
        """Set multiple datapoints in one command."""
        request_packet = packet_builder.build_combo_request_packet(hub_device.device_id, mesh_id, is_on, brightness, color_temp, rgb)
        await self._send_request(request_packet)

class CyncTcpProtocol(asyncio.Protocol):
    """Protocol class for processing the Cync TCP packets."""

    _LOGGER = logging.getLogger(__name__)

    def __init__(self, packet_queue: asyncio.Queue, user):
        self._transport = None
        self._packet_queue = packet_queue
        self._user = user
        self._last_data_time = None

    def seconds_since_last_data(self) -> float:
        """Seconds since the server last sent anything (or since the connection opened, if it has sent nothing)."""

        if self._last_data_time is None:
            return 0.0
        return asyncio.get_running_loop().time() - self._last_data_time

    def connection_made(self, transport):
        self._transport = transport
        self._last_data_time = asyncio.get_running_loop().time()

        self._log_in()

    def connection_lost(self, exc):
        try:
            self._packet_queue.put_nowait(_CONNECTION_LOST_STRING)
        except QueueShutDown:
            self._LOGGER.debug("Queue already shut down.")

    def data_received(self, data):
        self._last_data_time = asyncio.get_running_loop().time()
        while len(data) > 0:
            try:
                if len(data) < 5:
                    break
                packet_length = struct.unpack(">I", data[1:5])[0]
                if packet_length + 5 > len(data):
                    self._LOGGER.debug(
                        "Incomplete packet received, waiting for more data. "
                        "Expected: {}, got: {}".format(packet_length + 5, len(data))
                    )
                    break
                packet = data[:packet_length + 5]
                try:
                    parsed_packet = packet_parser.parse_packet(packet, self._user.user_id)
                    self._packet_queue.put_nowait(parsed_packet)
                except NotImplementedError:
                    # Simply ignore the packet for now
                    pass
                except Exception as ex:
                    self._LOGGER.debug(
                        "Skipping unrecognized packet: {}".format(str(ex))
                    )
                finally:
                    data = data[packet_length + 5:]
            except struct.error as ex:
                self._LOGGER.error(
                    "Fatal packet structure error, resetting buffer: {}".format(str(ex))
                )
                break

    def _log_in(self):
        login_request_packet = packet_builder.build_login_request_packet(self._user.authorize, self._user.user_id)
        self._transport.write(login_request_packet)

class ConnectionClosedError(Exception):
    """Connection closed error"""
