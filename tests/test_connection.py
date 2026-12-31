"""Connection, reconnection and subscriber error tests against a fake IFSEI."""

import asyncio

import pytest
import pytest_asyncio
import yaml
from pyscenario import NetworkConfiguration
from pyscenario.const import QUEUE_MAX_SIZE
from pyscenario.ifsei import IFSEI
from pyscenario.manager import Cover, DeviceManager, Light
from voluptuous import Invalid


class FakeIFSEI:
    """Minimal TCP server that behaves like an IFSEI."""

    def __init__(self) -> None:
        """Initialize the server state."""
        self.port = 0
        self.connections: asyncio.Queue = asyncio.Queue()
        self._server: asyncio.Server | None = None
        self._writers: list = []

    async def start(self) -> None:
        """Listen on the same port as before, or on a free one."""
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def _accept(self, reader, writer) -> None:
        self._writers.append(writer)
        await self.connections.put((reader, writer))

    async def stop(self) -> None:
        """Drop the clients and stop listening."""
        assert self._server is not None
        self._server.close()
        for writer in self._writers:
            writer.close()
        self._writers.clear()
        await self._server.wait_closed()


async def wait_until(condition) -> None:
    """Wait for a condition to become true."""
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


async def read_command(reader, command: str) -> None:
    """Read from the client until the command arrives."""
    async with asyncio.timeout(5):
        await reader.readuntil(f"{command}\r".encode())


def make_device_manager() -> DeviceManager:
    """Create a device manager with two lights and a cover."""
    lights = [
        Light(
            str(n),
            f"Light {n}",
            "Room",
            False,
            [{"name": "w", "module": "1", "channel": str(n)}],
        )
        for n in (1, 2)
    ]
    cover = Cover("1", "Curtain", "Room", "0001", "0002", "0003")
    return DeviceManager(lights, [cover], {})


@pytest_asyncio.fixture
async def server():
    """Run a fake IFSEI."""
    fake = FakeIFSEI()
    await fake.start()
    yield fake
    await fake.stop()


@pytest_asyncio.fixture
async def ifsei(server):
    """Create an IFSEI pointed at the fake server."""
    client = IFSEI(
        NetworkConfiguration(
            host="127.0.0.1", tcp_port=server.port, reconnect_delay=0.05
        )
    )
    client.device_manager = make_device_manager()
    yield client
    await client.async_close()


@pytest.mark.asyncio
async def test_connect_and_receive_updates(server, ifsei):
    """Test the ready signal, monitor command and a zone update."""
    received = []
    ifsei.device_manager.lights[0].add_subscriber(lambda **k: received.append(k))

    assert await ifsei.async_connect()
    reader, writer = await server.connections.get()
    writer.write(b"*IFSEION\r\n>")
    await read_command(reader, "MON7")
    writer.write(b"*Z0101L050\r\n>")
    await wait_until(lambda: {"w": 50} in received)

    assert ifsei.is_connected


@pytest.mark.asyncio
async def test_reconnects_after_connection_lost(server, ifsei):
    """Test that a dropped connection is re-established."""
    received = []
    ifsei.device_manager.lights[0].add_subscriber(lambda **k: received.append(k))
    await ifsei.async_connect()
    _, writer = await server.connections.get()
    writer.write(b"*IFSEION\r\n>")
    await wait_until(lambda: ifsei.is_connected)

    await server.stop()
    await wait_until(lambda: not ifsei.is_connected)
    await server.start()

    async with asyncio.timeout(5):
        reader, writer = await server.connections.get()
    writer.write(b"*IFSEION\r\n>")
    await read_command(reader, "MON7")
    writer.write(b"*Z0101L070\r\n>")
    await wait_until(lambda: {"w": 70} in received)


@pytest.mark.asyncio
async def test_retries_until_the_device_is_reachable(server, ifsei):
    """Test that a refused first connection is retried."""
    await server.stop()

    assert not await ifsei.async_connect()
    await asyncio.sleep(0.15)
    await server.start()

    async with asyncio.timeout(5):
        await server.connections.get()
    await wait_until(lambda: ifsei.connection is not None)


@pytest.mark.asyncio
async def test_no_reconnect_when_disabled(server, ifsei):
    """Test that nothing is retried with reconnect turned off."""
    await server.stop()
    ifsei.set_reconnect_options(False, 0.05)

    assert not await ifsei.async_connect()

    assert ifsei._reconnect_task is None


@pytest.mark.asyncio
async def test_subscriber_error_does_not_stop_updates(server, ifsei):
    """Test that a failing subscriber does not affect others or later messages."""
    received = []

    def broken(**kwargs):
        raise RuntimeError("subscriber bug")

    first, second = ifsei.device_manager.lights
    first.add_subscriber(broken)
    second.add_subscriber(lambda **k: received.append(k))
    await ifsei.async_connect()
    _, writer = await server.connections.get()

    writer.write(b"*Z0101L050\r\n>*Z0102L060\r\n>")

    await wait_until(lambda: {"w": 60} in received)


@pytest.mark.asyncio
async def test_subscriber_error_does_not_block_reconnect(server, ifsei):
    """Test that a failing subscriber does not prevent reconnection."""

    def broken(**kwargs):
        raise RuntimeError("subscriber bug")

    received = []
    ifsei.device_manager.lights[0].add_subscriber(broken)
    ifsei.device_manager.covers[0].add_subscriber(lambda **k: received.append(k))
    await ifsei.async_connect()
    await server.connections.get()

    await server.stop()
    await wait_until(lambda: {"available": "False"} in received)
    await server.start()

    async with asyncio.timeout(5):
        await server.connections.get()


@pytest.mark.asyncio
async def test_handler_error_does_not_stop_processing(monkeypatch):
    """Test that an unexpected handling error leaves the processing loop running."""
    ifsei = IFSEI()
    handled = []

    async def handle(response):
        handled.append(response)
        if response == "first":
            raise RuntimeError("unexpected")

    monkeypatch.setattr(ifsei, "_async_handle_response", handle)
    task = asyncio.create_task(ifsei._async_process_responses())
    for response in ("first", "second"):
        await ifsei.queue_manager.receive_queue.put(response)

    await wait_until(lambda: handled == ["first", "second"])
    task.cancel()
    await task


@pytest.mark.asyncio
async def test_no_deprecated_telnetlib3_calls(server, ifsei, recwarn):
    """Test that a full connection cycle raises no deprecation from the client."""
    await ifsei.async_connect()
    _, writer = await server.connections.get()
    writer.write(b"*IFSEION\r\n>")
    await wait_until(lambda: ifsei.is_connected)
    await server.stop()
    await wait_until(lambda: not ifsei.is_connected)
    await server.start()
    async with asyncio.timeout(5):
        await server.connections.get()
    await wait_until(lambda: ifsei.connection is not None)
    await ifsei.async_close()

    deprecated = [
        f"{w.lineno}: {w.message}"
        for w in recwarn
        if issubclass(w.category, DeprecationWarning)
        and w.filename.endswith("client.py")
    ]
    assert not deprecated


async def drop(server, ifsei) -> None:
    """Drop the connection and wait for the client to notice."""
    await server.stop()
    await wait_until(lambda: not ifsei.is_connected)


async def connect(server, ifsei):
    """Connect and complete the ready handshake."""
    await ifsei.async_connect()
    reader, writer = await server.connections.get()
    writer.write(b"*IFSEION\r\n>")
    await read_command(reader, "MON7")
    return reader, writer


@pytest.mark.asyncio
async def test_one_processing_task_across_reconnects(server, ifsei):
    """Test that reconnecting does not add processing tasks."""
    await connect(server, ifsei)
    task = ifsei.process_task

    for _ in range(3):
        await drop(server, ifsei)
        await server.start()
        async with asyncio.timeout(5):
            reader, writer = await server.connections.get()
        writer.write(b"*IFSEION\r\n>")
        await read_command(reader, "MON7")

    assert ifsei.process_task is task
    assert not task.done()


@pytest.mark.asyncio
async def test_no_reconnect_after_lost_connection_when_disabled(server, ifsei):
    """Test that turning reconnect off also applies to established connections."""
    ifsei.set_reconnect_options(False, 0.05)
    await connect(server, ifsei)

    await drop(server, ifsei)
    await server.start()
    await asyncio.sleep(0.2)

    assert server.connections.empty()
    assert ifsei._reconnect_task is None
    assert ifsei.connection is None


@pytest.mark.asyncio
async def test_offline_commands_are_not_replayed(server, ifsei):
    """Test that commands sent while offline are discarded without blocking."""
    await connect(server, ifsei)
    await drop(server, ifsei)

    async with asyncio.timeout(1):
        for _ in range(QUEUE_MAX_SIZE + 1):
            await ifsei.async_send_command("OFFLINE")

    await server.start()
    async with asyncio.timeout(5):
        reader, writer = await server.connections.get()
    writer.write(b"*IFSEION\r\n>")
    await wait_until(lambda: ifsei.is_connected)
    await ifsei.async_send_command("ONLINE")

    async with asyncio.timeout(5):
        received = await reader.readuntil(b"ONLINE\r")
    assert b"OFFLINE" not in received


@pytest.mark.asyncio
async def test_queued_commands_are_discarded_on_connection_loss(server, ifsei):
    """Test that commands still waiting to be sent are dropped with the connection."""
    reader, _ = await connect(server, ifsei)
    ifsei.set_send_delay(30)
    await ifsei.async_send_command("FIRST")
    await read_command(reader, "FIRST")
    await ifsei.async_send_command("PENDING")
    assert not ifsei.queue_manager.send_queue.empty()

    await drop(server, ifsei)

    assert ifsei.queue_manager.send_queue.empty()


@pytest.mark.parametrize("section", ["lights", "shades"])
def test_undeclared_zone_is_a_configuration_error(tmp_path, section):
    """Test that an unknown zone is reported as invalid configuration."""
    device = {"id": 1, "name": "Lamp", "zone": 9}
    if section == "lights":
        address = {"name": "w", "module": 1, "channel": 1, "isDimmeable": False}
        device |= {"isRGB": False, "address": [address]}
    else:
        device |= {"address1": "1", "address2": "2", "address3": "3"}
    config = tmp_path / "devices.yaml"
    config.write_text(yaml.safe_dump({section: [device]}))

    with pytest.raises(Invalid, match="undeclared zone 9"):
        DeviceManager.from_config(str(config))
