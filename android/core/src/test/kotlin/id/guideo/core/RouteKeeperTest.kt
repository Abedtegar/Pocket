package id.guideo.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test
import javax.net.SocketFactory

class RouteKeeperTest {
    private fun path(route: Route, key: String) = VestPath(route, key, SocketFactory.getDefault()) { emptyList() }
    private val wifi = path(Route.LOCAL, "wifi")
    private val net = path(Route.INTERNET, "4g")

    private var local = listOf(wifi)
    private var internet: VestPath? = net
    private val alive = mutableSetOf("wifi", "4g")
    private var busy = false
    private val keeper = RouteKeeper(object : Networks {
        override fun local() = local
        override fun internet() = internet ?: throw NoPathException("HP tidak punya internet")
    }, { if (it.key in alive) Probe.Ok else Probe.Failed("mati: ${it.key}") }, { busy })

    private fun route(mode: Mode) = keeper.check(mode).route

    @Test fun `otomatis mendahulukan lokal dan pindah bila hotspot hilang`() {
        assertEquals(Route.LOCAL, route(Mode.AUTO))
        local = emptyList()                                   // Wi-Fi putus: langsung pindah
        assertEquals(Route.INTERNET, route(Mode.AUTO))
        local = listOf(wifi)
        assertEquals(Route.LOCAL, route(Mode.AUTO))
    }

    @Test fun `satu kegagalan sesaat tidak memindahkan jalur`() {
        route(Mode.AUTO)
        alive -= "wifi"
        assertEquals(Route.LOCAL, route(Mode.AUTO))
        assertEquals(Route.INTERNET, route(Mode.AUTO))
    }

    @Test fun `mode manual tidak pernah pindah diam-diam`() {
        assertEquals(Route.INTERNET, route(Mode.INTERNET))    // walau hotspot tersedia
        local = emptyList()
        assertNull(route(Mode.LOCAL))                         // walau internet tersedia, dan langsung
        assertEquals("HP tidak tersambung ke Wi-Fi", keeper.state.reason)
        local = listOf(wifi); alive -= "wifi"
        assertEquals("mati: wifi", keeper.check(Mode.LOCAL).reason)
        internet = null
        assertEquals("HP tidak punya internet", keeper.check(Mode.INTERNET).reason)
        assertEquals("Lokal: mati: wifi.\nInternet: HP tidak punya internet", keeper.check(Mode.AUTO).reason)
    }

    @Test fun `bicara langsung menunda perpindahan otomatis, bukan tombol`() {
        local = emptyList()
        assertEquals(Route.INTERNET, route(Mode.AUTO))
        busy = true
        local = listOf(wifi)
        assertEquals(Route.INTERNET, route(Mode.AUTO))        // sedang bicara
        alive -= "4g"
        assertEquals(Route.LOCAL, route(Mode.AUTO))           // jalur lama mati: tidak ada gunanya menunggu
        alive += "4g"
        assertEquals(Route.INTERNET, route(Mode.INTERNET))
        assertEquals(Route.LOCAL, route(Mode.LOCAL))
    }

    @Test fun `jalur yang sama tidak menghasilkan objek baru`() {
        val first = keeper.check(Mode.AUTO).path
        local = listOf(path(Route.LOCAL, "wifi"))
        assertSame(first, keeper.check(Mode.AUTO).path)
    }
}
