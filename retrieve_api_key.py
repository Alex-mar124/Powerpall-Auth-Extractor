import sys
import asyncio
import requests

from bleak import BleakClient, BleakError, BleakScanner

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
        print("Scanning for Powerpal devices (5 s)...")
        powerpals = [d for d in await BleakScanner.discover(timeout=5.0)
                     if d.name and d.name.startswith('Powerpal')]
        if not powerpals:
            print("No Powerpal devices found, retrying...")
        elif len(powerpals) == 1:
            print(f"Found: {powerpals[0].name} ({powerpals[0].address})")
            return powerpals[0].address
        else:
            for i, d in enumerate(powerpals):
                print(f"  {i + 1}: {d.name} ({d.address})")
            choice = input(f"Select device (1-{len(powerpals)}): ")
            if choice.isdigit() and 1 <= int(choice) <= len(powerpals):
                return powerpals[int(choice) - 1].address

async def main(address, my_pairing_code):
    if address is None:
        address = await scan_for_powerpal()
    else:
        if (address.count(':') != 5) or (len(address) != 17):
            print("Incorrect MAC address formatting, should look like -> 12:34:56:78:9A:BC")
            address = await scan_for_powerpal()
    while my_pairing_code is None:
        my_pairing_code = int(input("Your Powerpal pairing code: "))
        if not (0 <= my_pairing_code <= 999999):
            my_pairing_code = None
            print("Pairing Code should be 6 digits...")
    input("Please confirm that you are NOT connected to the Powerpal via Bluetooth using any devices, and that bluetooth is enabled on your computer, and hit enter to continue...")

    # On Linux, register a BlueZ D-Bus pairing agent so that the passkey
    # exchange during BLE bonding completes automatically without user prompts.
    # On macOS/Windows the OS handles pairing through its own native dialogs.
    bus = None
    if sys.platform == 'linux':
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        await register_agent(bus)

    try:
        # First connection: write pairing code, which triggers BLE pairing/bonding.
        # The Powerpal requires a reconnect after bonding before reads are permitted.
        for attempt in range(1, 4):
            try:
                async with BleakClient(address, timeout=30.0) as client:
                    print(f"Authenticating with pairing_code: {my_pairing_code}...")
                    await client.write_gatt_char(pairingCodeChar, convert_pairing_code(my_pairing_code), response=False)
                    print('Auth Success\n')
                break
            except BleakError as e:
                print(f"Pairing attempt {attempt} failed: {e}")
                if attempt < 3:
                    await asyncio.sleep(3)
                else:
                    raise

        # Give BlueZ a moment to settle after bonding before reconnecting.
        await asyncio.sleep(2)

        # Second connection: bond is now established; write pairing code again to
        # authenticate the session, then reads succeed.
        formatted_serial = None
        formatted_apikey = None
        for attempt in range(1, 4):
            try:
                async with BleakClient(address, timeout=30.0) as client:
                    await client.write_gatt_char(pairingCodeChar, convert_pairing_code(my_pairing_code), response=False)

                    print(f"Attempting to retrieve Powerpal Serial Number...")
                    serial = await client.read_gatt_char(powerpalSerialChar)
                    if len(serial) != 4:
                        raise ValueError(f"Unexpected serial length: {len(serial)} bytes (expected 4)")
                    if not any(serial):
                        raise ValueError("Serial is all zeros")
                    formatted_serial = ''.join('{:02x}'.format(x) for x in reversed(serial)).lower()
                    print(f"Retrieved Device Serial:   {formatted_serial}")
                    print(f"Meaning your meter reading endpoint is:  https://readings.powerpal.net/api/v1/meter_reading/{formatted_serial}\n")

                    print(f"Attempting to retrieve apikey (Powerpal UUID)...")
                    apikey = await client.read_gatt_char(powerpalUUIDChar)
                    if len(apikey) != 16:
                        raise ValueError(f"Unexpected apikey length: {len(apikey)} bytes (expected 16)")
                    if not any(apikey):
                        raise ValueError("API key is all zeros")
                    joined_apikey = ''.join('{:02x}'.format(x) for x in apikey)
                    formatted_apikey = f"{joined_apikey[:8]}-{joined_apikey[8:12]}-{joined_apikey[12:16]}-{joined_apikey[16:20]}-{joined_apikey[20:]}".lower()
                    print(f"Retrieved apikey: {formatted_apikey}\n")
                break
            except (BleakError, ValueError) as e:
                print(f"Read attempt {attempt} failed: {e}")
                if attempt < 3:
                    await asyncio.sleep(3)
                else:
                    raise

        test_endpoint = input(f"Would you like this script to validate your apikey by using it to make a request for your device information from https://readings.powerpal.net/api/v1/device/{formatted_serial}? (y/n): ")
        if test_endpoint.lower().startswith('y'):
            url = f"https://readings.powerpal.net/api/v1/device/{formatted_serial}"
            headers = { 'Authorization': formatted_apikey }
            response = requests.request("GET", url, headers=headers)
            if (response.status_code < 300):
                print("Success! Looks like your Device Serial and apikey were succesfully retrieved! Here is the device information returned from https://readings.powerpal.net/api/ :")
                print(response.text)
            else:
                print("Failure!")
                print(f"{response.status_code} - {response.reason} - {response.text}")
        else:
            print(f'You may also confirm your apikey by using curl:\ncurl -H "Authorization: {formatted_apikey}" https://readings.powerpal.net/api/v1/device/{formatted_serial}')
    finally:
        if bus is not None:
            await unregister_agent(bus)
            bus.disconnect()

if __name__ == "__main__":
    asyncio.run(main((sys.argv[1] if len(sys.argv) >= 2 else None),(sys.argv[2] if len(sys.argv) == 3 else None)))