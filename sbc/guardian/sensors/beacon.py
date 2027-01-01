"""Pemancar kode BLE "vest ada di dekat sini" untuk HP anak, lewat BlueZ (LEAdvertisingManager1).

Paket tidak bisa disambung: data pabrikan COMPANY + MAGIC + 8 byte kode acak. Tiap `child.code_s` iklan lama dilepas dan
yang baru didaftarkan, supaya kode DAN alamat acaknya berganti. COMPANY dan MAGIC HARUS sama dengan `Beacon` di
android/core/.../ChildClient.kt (dicek tests/test_child.py). Bukan data layanan: saringan pemindai di sebagian HP
Android tidak mengenali UUID 128-bit di sana, sehingga kode tidak terdengar saat layar mati. Hanya memancar selama ada HP anak yang dipasangkan.
"""
from __future__ import annotations

import asyncio
import logging

log = logging.getLogger(__name__)

COMPANY = 0xFFFF        # nomor untuk pemakaian sendiri, tidak dimiliki perusahaan mana pun
MAGIC = b"GUIDEO"
PATH = "/id/guideo/beacon"
MANAGER = "org.bluez.LEAdvertisingManager1"


def _interface(code: bytes):
    """Objek org.bluez.LEAdvertisement1. Dibuat di fungsi: dbus-fast hanya ada di Linux."""
    from dbus_fast import PropertyAccess, Variant
    from dbus_fast.service import ServiceInterface, dbus_property, method

    class Advertisement(ServiceInterface):
        def __init__(self):
            super().__init__("org.bluez.LEAdvertisement1")

        @dbus_property(access=PropertyAccess.READ)
        def Type(self) -> "s":  # noqa: F821
            return "broadcast"

        @dbus_property(access=PropertyAccess.READ)
        def ManufacturerData(self) -> "a{qv}":  # noqa: F722
            return {COMPANY: Variant("ay", MAGIC + code)}

        @method()
        def Release(self):
            pass

    return Advertisement()


class Beacon:
    def __init__(self, cfg, state, child, bus_address: str | None = None):
        self.cfg = cfg
        self.state = state
        self.child = child
        self.bus_address = bus_address      # untuk test
        self._wake = asyncio.Event()
        child.on_change = lambda _paired: self._wake.set()

    async def run(self) -> None:
        last_error = None
        while True:
            if not self.child.paired or not self.cfg.get("child.beacon", True):
                self.state.update("child", beacon=None)
                await self._sleep(3600)
                continue
            try:
                await self._session()
                last_error = None
            except asyncio.CancelledError:
                raise
            except Exception as e:
                msg = f"{type(e).__name__}: {e}"
                if msg != last_error:
                    log.warning("pemancar kode BLE gagal (HP anak hanya dikenali lewat hotspot): %s", msg)
                    last_error = msg
                self.state.update("child", beacon=msg[:200])
                await self._sleep(30)

    async def _sleep(self, seconds: float) -> None:
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except asyncio.TimeoutError:
            pass

    async def _session(self) -> None:
        from dbus_fast import BusType
        from dbus_fast.aio import MessageBus
        bus = await MessageBus(bus_address=self.bus_address, bus_type=BusType.SYSTEM).connect()
        path = None
        try:
            adapter = await self._manager(bus)
            n = 0
            while self.child.paired:
                if not bus.connected:
                    raise ConnectionError("sambungan D-Bus terputus")
                if path:
                    await self._call(bus, adapter, MANAGER, "UnregisterAdvertisement", "o", [path])
                    bus.unexport(path)
                    path = None
                code, n = self.child.new_code(), n + 1
                new = f"{PATH}{n % 2}"
                bus.export(new, _interface(code))
                path = new
                await self._call(bus, adapter, MANAGER, "RegisterAdvertisement", "oa{sv}", [path, {}])
                self.child.code_sent(code)
                if n == 1:
                    log.info("kode BLE untuk HP anak dipancarkan")
                self.state.update("child", beacon="ok")
                await self._sleep(float(self.cfg.get("child.code_s", 60)))
            if path:
                await self._call(bus, adapter, MANAGER, "UnregisterAdvertisement", "o", [path])
        finally:
            bus.disconnect()                # BlueZ melepas iklan milik sambungan yang putus

    async def _manager(self, bus) -> str:
        """Jalur adaptor Bluetooth yang bisa memancar."""
        objects = (await self._call(bus, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))[0]
        for path, ifaces in objects.items():
            if MANAGER in ifaces:
                return path
        raise RuntimeError(f"Bluetooth Orange Pi tidak mendukung pemancaran ({MANAGER} tidak ada)")

    @staticmethod
    async def _call(bus, path: str, iface: str, member: str, signature: str = "", body: list | None = None) -> list:
        from dbus_fast import Message, MessageType
        reply = await bus.call(Message(destination="org.bluez", path=path, interface=iface, member=member,
                                       signature=signature, body=body or []))
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(f"{reply.error_name}: {(reply.body or [''])[0]}")
        return reply.body
