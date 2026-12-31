# Scenario IFSEI Interface

[![Tests](https://github.com/carlosmazzei/pyscenario/actions/workflows/cicd.yaml/badge.svg)](https://github.com/carlosmazzei/pyscenario/actions/workflows/cicd.yaml)
[![codecov](https://codecov.io/gh/carlosmazzei/pyscenario/graph/badge.svg)](https://codecov.io/gh/carlosmazzei/pyscenario)
[![PyPI version](https://badge.fury.io/py/pyscenario.svg)](https://pypi.org/project/pyscenario/)
[![Documentation Status](https://readthedocs.org/projects/pyscenario/badge/?version=latest)](https://pyscenario.readthedocs.io/en/latest/?badge=latest)

Python Scenario Automation contains a library to interface with Scenario IFSEI Classic for home automation.

> **NOTE:** This library was designed and tested with IFSEI version *Ver 04.12.15 - NS 00.00.00 - DS 05.02*.

## Table of Contents

- [Installation](#installation)
- [Usage](#usage)
  - [Controlling devices](#controlling-devices)
  - [Supported devices](#supported-devices)
  - [Devices config file](#devices-config-file)
    - [Light](#light)
    - [Shades / Covers](#shades--covers)
- [Message reception and processing](#message-reception-and-processing)
  - [Connection handling](#connection-handling)
  - [Device updates](#device-updates)
- [Example](#example)
- [Contributing](#contributing)
- [Contact](#contact)

## Installation

pyscenario requires Python 3.12 or higher. To install the package, use pip, which is the package installer for Python:

```bash
pip install pyscenario
```

This command will download and install the latest version of pyscenario from the Python Package Index (PyPI).

## Usage

To use the package, first import the necessary modules:

```python
from pyscenario import NetworkConfiguration, Protocol
from pyscenario.ifsei import IFSEI
```

To connect to an IFSEI device, you need to create an IFSEI instance with the appropriate network configuration. Here’s how you can do that:

```python

# Create a NetworkConfiguration object with the IP address, and port numbers for 
# command and data channels, and protocol
network_configuration = NetworkConfiguration("192.168.1.20", 28000, 23000, Protocol.TCP)

# Create an IFSEI instance with the network configuration
ifsei = IFSEI(network_config=network_configuration)

# Load devices from a device configuration file
ifsei.load_devices("device_config.yaml")

# Connect to the IFSEI device asynchronously
await ifsei.async_connect()

```

Only TCP is implemented. `Protocol.UDP` is accepted by the configuration, but sending and receiving over UDP raise `NotImplementedError`.

### Controlling devices

Each device has a `unique_id` made of its `id` and zone name, in lowercase and with spaces replaced by underscores (for example, `1_banho`). It is unique among lights and among covers, but a light and a cover can share the same value.

```python
# Lights: values from 0 to 100, always in the order [red, green, blue, white]
light = ifsei.device_manager.lights[0]
await ifsei.async_update_light_state(light.unique_id, [0, 0, 0, 80])

# Shades / covers: send the address of cover.up, cover.stop or cover.down
cover = ifsei.device_manager.covers[0]
await ifsei.async_update_cover_state(cover.unique_id, int(cover.up))
```

### Supported devices

The `IFSEI.load_devices()` function reads three sections: zones, lights, and shades (covers). Lights and shades are the devices managed by the IFSEI interface, and zones group them. All three sections are optional, but every `zone` referred to by a light or shade must be declared under `zones`.

> Device Manager supports only Light and Shade/Cover devices.

The file `config_schema.py` contains the valid schema for the yaml file. This file gets validated using Voluptuous lib.

### Devices config file

To properly load and interact with devices, they must be defined in a YAML configuration file. Without this configuration, the integration will have no devices to interact with. Pass the path of the file to `load_devices()`. If no path is given, it looks for `scenario_device_config.yaml` in the installed package directory, not in the current directory.

**Example of device config file:**

```yaml
# Zone config
zones:
  - id: 1
    name: Area de Servico
  - id: 2
    name: Banho

# Lights config
lights:
  - id: 1
    name: Bancada
    zone: 2
    isRGB: false
    address:
      - name: w
        module: 4
        channel: 5
        isDimmeable: false
  - id: 2
    name: Sanca
    zone: 1
    isRGB: false
    address:
      - name: w
        module: 3
        channel: 8
        isDimmeable: false
# Shades config
shades:
  - id: 1
    name: Cortina
    zone: 2
    address1: "0002"
    address2: "0003"
    address3: "0004"
    module: 1            # Optional physical relay module
    open_channel: 7      # Optional physical open/up channel
    close_channel: 8     # Optional physical close/down channel
  - id: 2
    name: Persiana LD
    zone: 1
    address1: "0005"
    address2: "0006"
    address3: "0007"
```

#### Light

Light devices support both dimmable `(isDimmeable: bool)` and RGB `(isRGB: bool)` configurations. Each light must have at least one address, usually the `w` for the white channel. RGB lights should also have `r`, `g`, and `b` addresses.

The update callback should support `**kwargs` with the following parameters. Each call carries only the values that changed:

- IFSEI_ATTR_AVAILABLE: availability of the device, as the string `"True"` or `"False"`
- IFSEI_ATTR_BRIGHTNESS: white channel with value from 0 (off) to 100 (max brightness)
- IFSEI_ATTR_RED: red channel with value from 0 (off) to 100 (max brightness)
- IFSEI_ATTR_GREEN: green channel with value from 0 (off) to 100 (max brightness)
- IFSEI_ATTR_BLUE: blue channel with value from 0 (off) to 100 (max brightness)

```python
from typing import Any

from pyscenario.const import (
    IFSEI_ATTR_AVAILABLE,
    IFSEI_ATTR_BLUE,
    IFSEI_ATTR_BRIGHTNESS,
    IFSEI_ATTR_GREEN,
    IFSEI_ATTR_RED,
)

def light_update_callback(self, **kwargs: Any):
    brightness = kwargs.pop(IFSEI_ATTR_BRIGHTNESS, None)
    available = kwargs.pop(IFSEI_ATTR_AVAILABLE, None)
    red = kwargs.pop(IFSEI_ATTR_RED, None)
    green = kwargs.pop(IFSEI_ATTR_GREEN, None)
    blue = kwargs.pop(IFSEI_ATTR_BLUE, None)
    print(f"Light Update - Brightness: {brightness}, Available: {available}, Red: {red}, Green: {green}, Blue: {blue}")
```

#### Shades / Covers

Shade devices typically have three addresses. The first corresponds to the up command (`address1`), the second to stop (`address2`), and the third to down (`address3`).

Optionally, you can map the physical relay module and channels using `module`, `open_channel`, and `close_channel`. Doing so will allow the library to intercept physical relay feedback signals (`*Z` commands) and forward them to the cover's callback to track intermediate curtain positions (e.g. for Home Assistant position calculation).

The update callback should support `**kwargs` with the following parameters:

- `IFSEI_ATTR_AVAILABLE`: Availability of the device, as the string `"True"` or `"False"`.
- `IFSEI_ATTR_COMMAND`: Command for the device (e.g., `IFSEI_COVER_DOWN`, `IFSEI_COVER_UP`, or `IFSEI_COVER_STOP`).
- `IFSEI_ATTR_STATE`: State of the scene (`IFSEI_ATTR_SCENE_ACTIVE`, the string `"1"`, or `IFSEI_ATTR_SCENE_INACTIVE`, the string `"0"`).
- `open_relay`: The state of the physical opening relay (e.g., `100` for active/ON, `0` for inactive/OFF) if configured.
- `close_relay`: The state of the physical closing relay (e.g., `100` for active/ON, `0` for inactive/OFF) if configured.

```python
def shade_update_callback(self, **kwargs: Any):
    available = kwargs.pop(IFSEI_ATTR_AVAILABLE, None)
    command = kwargs.pop(IFSEI_ATTR_COMMAND, None)
    state = kwargs.pop(IFSEI_ATTR_STATE, None)
    open_relay = kwargs.pop("open_relay", None)
    close_relay = kwargs.pop("close_relay", None)
    print(
        f"Shade Update - Available: {available}, Command: {command}, State: {state}, "
        f"Open Relay: {open_relay}, Close Relay: {close_relay}"
    )
```

For a detailed guide on how to consume these physical relay events inside a Home Assistant custom integration to track cover positions, see [ha_integration_spec.md](ha_integration_spec.md).

## Message reception and processing

The IFSEI class creates two queues: one for receiving messages and another for sending messages. These queues are also used by the telnet client to process incoming and outgoing messages. All messages are processed by the IFSEI class, and the IFSEITelnetClient puts and gets messages from these queues.

It is possible to set a delay between messages to be sent. This can be done by calling the set_send_delay function with a time in seconds:

```python
ifsei.set_send_delay(0.2)
```

### Connection handling

If the connection is lost, or an attempt to connect is refused or times out, the IFSEI instance tries to reconnect in a background asyncio task, waiting 10 seconds between attempts. Use `set_reconnect_options(reconnect, delay)` to change the delay or to turn reconnection off.

While the connection is down, pending and new commands are discarded with a warning, so that they are not applied later, when the device is reachable again.

Upon connection, the device should respond with `*IFSEION`, indicating that it is available. The library then enables monitoring (`MON7`) and notifies all devices in the device manager that have a registered callback.

To close the connection and stop all read, send, and processing tasks, call:

```python
await ifsei.async_close()
```

### Device updates

Each device accepts one subscriber, which is notified when specific state changes occur. Calling `add_subscriber` again replaces it. The callback is called directly, so it must be a regular function, not a coroutine. Device availability and state status are sent to the callback when received by the IFSEI instance.

**Example of adding a subscriber:**

```python
light.add_subscriber(self.update_callback)

def update_callback(self, **kwargs: Any):
  """Update callback."""
  brightness = kwargs.pop(IFSEI_ATTR_BRIGHTNESS, None)
  available = kwargs.pop(IFSEI_ATTR_AVAILABLE, None)
  red = kwargs.pop(IFSEI_ATTR_RED, None)
  green = kwargs.pop(IFSEI_ATTR_GREEN, None)
  blue = kwargs.pop(IFSEI_ATTR_BLUE, None)

  if available is not None:
      self._attr_available = available
      _LOGGER.debug("Set device %s availability to %s", self.name, available)

```

## Example

This library is used in Home Assistant custom integration for Scenario Automation.

## Contributing

If you feel you can contribute to the project, please read the contribution guide at [CONTRIBUTING](CONTRIBUTING.md).

## Contact

Carlos Mazzei
  ([carlos.mazzei@gmail.com](mailto:carlos.mazzei@gmail.com))
