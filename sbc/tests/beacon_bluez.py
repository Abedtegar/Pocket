"""BlueZ tiruan (LEAdvertisingManager1) untuk tests/test_child.py."""
from dbus_fast import DBusError, Message
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, method


class Manager(ServiceInterface):
    def __init__(self, bus):
        super().__init__("org.bluez.LEAdvertisingManager1")
        self.bus, self.seen, self.active, self.refuse = bus, [], set(), False

    async def _register(self, sender, path):
        reply = await self.bus.call(Message(destination=sender, path=path, interface="org.freedesktop.DBus.Properties",
                                            member="GetAll", signature="s", body=["org.bluez.LEAdvertisement1"]))
        self.seen.append(reply.body[0])

    @method()
    async def RegisterAdvertisement(self, path: "o", options: "a{sv}"):
        if self.refuse:
            raise DBusError("org.bluez.Error.NotPermitted", "tempat iklan penuh")
        # BlueZ asli tahu pengirimnya; di sini satu-satunya klien lain di bus
        names = (await self.bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                             interface="org.freedesktop.DBus", member="ListNames"))).body[0]
        for n in names:
            if n.startswith(":") and n != self.bus.unique_name:
                await self._register(n, path)
        self.active.add(path)

    @method()
    def UnregisterAdvertisement(self, path: "o"):
        self.active.discard(path)


async def start(addr):
    bus = await MessageBus(bus_address=addr).connect()
    m = Manager(bus)
    bus.export("/org/bluez/hci0", m)
    await bus.request_name("org.bluez")
    return m
