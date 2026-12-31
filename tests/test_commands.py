"""Tests for the exact commands sent to the IFSEI."""

import pytest
from pyscenario.ifsei import IFSEI


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "args", "command"),
    [
        ("async_set_zone_intensity", (4, 5, 80), "Z045L080T1"),
        ("async_set_zone_intensity", (12, 8, 0), "Z128L000T1"),
        ("async_set_shader_state", (2,), "C0002"),
        ("async_change_scene", (3, 7), "D03C07"),
        ("async_toggle_zone", (3, 2, 1), "$D03Z21"),
        ("async_get_scene_status", (3,), "$D03ST"),
        ("async_get_zone_intensity", (3, 2), "$D03Z2I"),
        ("async_increase_scene_intensity", (3,), "$D03C+"),
        ("async_decrease_scene_intensity", (3,), "$D03C-"),
        ("async_increase_zone_intensity", (3, 2), "$D03Z2+"),
        ("async_decrease_zone_intensity", (3, 2), "$D03Z2-"),
        ("async_get_module_configuration", (3, 1), "$D03P1ST"),
        ("async_execute_macro_key_press", ("0001", 4), "I00014P"),
        ("async_execute_macro_key_release", ("0001", 4), "I00014R"),
        ("async_monitor", (7,), "MON7"),
        ("async_get_netmask", (), "$NETMASK"),
        ("async_get_gateway", (), "$GATEWAY"),
        ("async_get_tcp_port", (), "$PORT TCP"),
        ("async_get_udp_port", (), "$PORT UDP"),
    ],
)
async def test_command_format(method, args, command):
    """Test that each method queues the exact protocol command."""
    ifsei = IFSEI()

    await getattr(ifsei, method)(*args)

    assert ifsei.queue_manager.send_queue.get_nowait() == command
    assert ifsei.queue_manager.send_queue.empty()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("async_set_zone_intensity", (1, 1, -1)),
        ("async_set_zone_intensity", (1, 1, 101)),
        ("async_toggle_zone", (1, 1, 2)),
        ("async_monitor", (0,)),
        ("async_monitor", (8,)),
    ],
)
async def test_command_rejects_out_of_range(method, args):
    """Test that out of range values are rejected and nothing is queued."""
    ifsei = IFSEI()

    with pytest.raises(ValueError):
        await getattr(ifsei, method)(*args)

    assert ifsei.queue_manager.send_queue.empty()
