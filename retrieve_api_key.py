import sys
import asyncio
import requests

from bleak import BleakClient, BleakError, BleakScanner
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
import questionary

console = Console()

pairingCodeChar = '59DA0011-12F4-25A6-7D4F-55961DCE4205'
powerpalUUIDChar ='59DA0009-12F4-25A6-7D4F-55961DCE4205'
powerpalSerialChar = '59DA0010-12F4-25A6-7D4F-55961DCE4205'

if sys.platform == 'linux':
    from dbus_fast.aio import MessageBus
    from dbus_fast.service import ServiceInterface, method
    from dbus_fast import BusType

    AGENT_PATH = '/com/powerpalextractor/Agent'

    class PairingAgent(ServiceInterface):
        """BlueZ pairing agent for Just Works bonding without user prompts.

        AuthorizeService and RequestAuthorization must return success or BlueZ
        will abort the connection after bonding.
        """

        def __init__(self):
            super().__init__('org.bluez.Agent1')

        @method()
        def Release(self):
            pass

        @method()
        def RequestAuthorization(self, device: 'o'):  # type: ignore[override]
            pass

        @method()
        def AuthorizeService(self, device: 'o', uuid: 's'):  # type: ignore[override]
            pass

        @method()
        def Cancel(self):
            pass


    async def register_agent(bus: 'MessageBus') -> PairingAgent:
        agent = PairingAgent()
        bus.export(AGENT_PATH, agent)
        introspection = await bus.introspect('org.bluez', '/org/bluez')
        bluez_proxy = bus.get_proxy_object('org.bluez', '/org/bluez', introspection)
        agent_mgr = bluez_proxy.get_interface('org.bluez.AgentManager1')
        await agent_mgr.call_register_agent(AGENT_PATH, 'NoInputNoOutput')
        await agent_mgr.call_request_default_agent(AGENT_PATH)
        return agent


    async def unregister_agent(bus: 'MessageBus'):
        try:
            introspection = await bus.introspect('org.bluez', '/org/bluez')
            bluez_proxy = bus.get_proxy_object('org.bluez', '/org/bluez', introspection)
            agent_mgr = bluez_proxy.get_interface('org.bluez.AgentManager1')
            await agent_mgr.call_unregister_agent(AGENT_PATH)
        except Exception:
            pass

def convert_pairing_code(original_pairing_code):
    return int(original_pairing_code).to_bytes(4, byteorder='little')

async def scan_for_powerpal() -> str:
    """Scan repeatedly until a Powerpal is found, then return its address."""
    while True:
        with console.status("Scanning for Powerpal devices..."):
            powerpals = [d for d in await BleakScanner.discover(timeout=5.0)
                         if d.name and d.name.startswith('Powerpal')]
        if len(powerpals) == 1:
            console.print(f"[green]Found:[/green] {powerpals[0].name} ({powerpals[0].address})")
            return powerpals[0].address
        if len(powerpals) > 1:
            choice = await questionary.select(
                "Multiple Powerpal devices found. Select one:",
                choices=[f"{d.name} ({d.address})" for d in powerpals],
            ).ask_async()
            if choice:
                return next(d.address for d in powerpals if f"{d.name} ({d.address})" == choice)

async def main(address, my_pairing_code):
    if address is None:
        address = await scan_for_powerpal()
    else:
        if (address.count(':') != 5) or (len(address) != 17):
            console.print("[red]Incorrect MAC address format.[/red] Should look like 12:34:56:78:9A:BC")
            address = await scan_for_powerpal()

    if my_pairing_code is None:
        raw = await questionary.text(
            "Your Powerpal pairing code:",
            validate=lambda v: True if (v.isdigit() and 0 <= int(v) <= 999999) else "Must be a 6-digit number",
        ).ask_async()
        if raw is None:
            return
        my_pairing_code = int(raw)

    # On Linux, register a BlueZ D-Bus pairing agent so that the passkey
    # exchange during BLE bonding completes automatically without user prompts.
    # On macOS/Windows the OS handles pairing through its own native dialogs.
    bus = None
    if sys.platform == 'linux':
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        await register_agent(bus)

    try:
        while True:
            pairing_ok = False
            for attempt in range(1, 4):
                try:
                    with console.status(f"Pairing with {address}..."):
                        async with BleakClient(address, timeout=30.0) as client:
                            await client.write_gatt_char(pairingCodeChar, convert_pairing_code(my_pairing_code), response=False)
                            await client.read_gatt_char(powerpalSerialChar)  # validate code is correct
                    console.print(f"[green]✓[/green] Paired")
                    pairing_ok = True
                    break
                except BleakError as e:
                    if 'NotPermitted' in str(e):
                        console.print(f"[red]✗[/red] Incorrect pairing code.")
                        break
                    console.print(f"[yellow]Pairing attempt {attempt} failed:[/yellow] {e}")
                    if attempt < 3:
                        ok = await questionary.confirm(
                            "Ensure Bluetooth is enabled and no other device is connected to the Powerpal. Ready to retry?",
                            default=True,
                        ).ask_async()
                        if not ok:
                            return
                    else:
                        raise
            if pairing_ok:
                break
            raw = await questionary.text(
                "Your Powerpal pairing code:",
                validate=lambda v: True if (v.isdigit() and 0 <= int(v) <= 999999) else "Must be a 6-digit number",
            ).ask_async()
            if raw is None:
                return
            my_pairing_code = int(raw)

        with console.status("Waiting for device to settle..."):
            await asyncio.sleep(2)

        formatted_serial = None
        formatted_apikey = None
        for attempt in range(1, 4):
            try:
                with console.status("Authenticating and reading credentials..."):
                    async with BleakClient(address, timeout=30.0) as client:
                        await client.write_gatt_char(pairingCodeChar, convert_pairing_code(my_pairing_code), response=False)
                        serial = await client.read_gatt_char(powerpalSerialChar)
                        apikey = await client.read_gatt_char(powerpalUUIDChar)
                if len(serial) != 4:
                    raise ValueError(f"Unexpected serial length: {len(serial)} bytes (expected 4)")
                if not any(serial):
                    raise ValueError("Serial is all zeros")
                formatted_serial = ''.join('{:02x}'.format(x) for x in reversed(serial)).lower()
                if len(apikey) != 16:
                    raise ValueError(f"Unexpected apikey length: {len(apikey)} bytes (expected 16)")
                if not any(apikey):
                    raise ValueError("API key is all zeros")
                joined_apikey = ''.join('{:02x}'.format(x) for x in apikey)
                formatted_apikey = f"{joined_apikey[:8]}-{joined_apikey[8:12]}-{joined_apikey[12:16]}-{joined_apikey[16:20]}-{joined_apikey[20:]}".lower()
                break
            except (BleakError, ValueError) as e:
                console.print(f"[yellow]Read attempt {attempt} failed:[/yellow] {e}")
                if attempt < 3:
                    await asyncio.sleep(3)
                else:
                    raise

        table = Table(show_header=False, box=None, padding=(0, 1))
        table.add_row("[bold]Serial[/bold] [dim](Device ID)[/dim]", formatted_serial)
        table.add_row("[bold]API key[/bold] [dim](Authorisation Key)[/dim]", formatted_apikey)
        table.add_row("[bold]Readings endpoint[/bold]", f"https://readings.powerpal.net/api/v1/meter_reading/{formatted_serial}")
        console.print(Panel(table, title="[bold green]Powerpal Credentials[/bold green]", expand=False))

        if await questionary.confirm(
            f"Validate credentials by calling the Powerpal API for device {formatted_serial}?",
            default=False,
        ).ask_async():
            response = requests.get(
                f"https://readings.powerpal.net/api/v1/device/{formatted_serial}",
                headers={'Authorization': formatted_apikey},
            )
            if (response.status_code < 300):
                console.print(f"[green]✓[/green] Credentials verified — your Device ID and Authorisation Key were successfully retrieved!")
                console.print(Panel(response.text, title="[bold green]API Response[/bold green]"))
            else:
                console.print(f"[red]Request failed:[/red] {response.status_code} {response.reason}\n{response.text}")
        else:
            console.print(f'[dim]Tip:[/dim] curl -H "Authorization: {formatted_apikey}" https://readings.powerpal.net/api/v1/device/{formatted_serial}')
    finally:
        if bus is not None:
            await unregister_agent(bus)
            bus.disconnect()

if __name__ == "__main__":
    asyncio.run(main((sys.argv[1] if len(sys.argv) >= 2 else None),(sys.argv[2] if len(sys.argv) == 3 else None)))