package id.guideo.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import id.guideo.core.Networks
import id.guideo.core.NoPathException
import id.guideo.core.Route
import id.guideo.core.VestPath
import java.io.IOException
import java.net.Inet4Address
import java.net.InetAddress
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Jaringan HP yang sebenarnya. Wi-Fi dipakai walau tanpa internet, dan data seluler walau HP sedang di Wi-Fi. */
class PhoneNetworks(context: Context, private val prefs: Prefs, private val onChange: () -> Unit) : Networks {
    private val cm = context.getSystemService(ConnectivityManager::class.java)
    private val wifi = ConcurrentHashMap<Network, LinkProperties>()
    private var cellular: CellularRequest? = null

    private val wifiCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onLinkPropertiesChanged(network: Network, lp: LinkProperties) { wifi[network] = lp; onChange() }
        override fun onLost(network: Network) { wifi.remove(network); onChange() }
    }
    private val defaultCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) = onChange()
        override fun onLost(network: Network) = onChange()
    }

    fun start() {
        cm.registerNetworkCallback(
            NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build(), wifiCallback)
        cm.registerDefaultNetworkCallback(defaultCallback)
    }

    fun stop() {
        cm.unregisterNetworkCallback(wifiCallback)
        cm.unregisterNetworkCallback(defaultCallback)
        wifi.clear()
        releaseCellular()
    }

    override fun local(): List<VestPath> = wifi.flatMap { (network, lp) ->
        // vest sendiri yang membuat hotspot, jadi vest = gateway Wi-Fi
        val gateway = lp.routes.firstOrNull { it.isDefaultRoute && it.gateway is Inet4Address }?.gateway
        val manual = prefs.manualIp.takeIf { it.isNotEmpty() }?.let(InetAddress::getByName)
        val ips = listOfNotNull(manual, gateway).distinct()
        ips.map { ip -> VestPath(Route.LOCAL, "wifi-$network-${ip.hostAddress}", network.socketFactory) { listOf(ip) } } +
            if (!prefs.allowHttp) emptyList()
            else ips.map { ip -> VestPath(Route.LOCAL, "http-$network-${ip.hostAddress}", network.socketFactory, ip) { listOf(ip) } }
    }

    @Synchronized
    override fun internet(): VestPath {
        val active = cm.activeNetwork
        // di hotspot GUIDEO nama vest dijawab IP lokal, jadi jalur internet harus lewat data seluler
        val usable = active != null && try {
            active.getAllByName(prefs.host).none { it.isSiteLocalAddress }
        } catch (_: IOException) { false }
        if (usable) {
            releaseCellular()
            return through(active!!)
        }
        val cell = (cellular ?: CellularRequest().also { cellular = it }).await()
            ?: throw NoPathException("HP tidak punya internet. Nyalakan data seluler.")
        return through(cell)
    }

    private fun through(n: Network) =
        VestPath(Route.INTERNET, "net-$n", n.socketFactory) { host -> n.getAllByName(host).toList() }

    @Synchronized
    fun releaseCellular() {
        cellular?.let { cm.unregisterNetworkCallback(it) }
        cellular = null
    }

    private inner class CellularRequest : ConnectivityManager.NetworkCallback() {
        @Volatile private var network: Network? = null
        private val first = CountDownLatch(1)

        init {
            cm.requestNetwork(NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_CELLULAR)
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build(), this)
        }

        override fun onAvailable(n: Network) { network = n; first.countDown(); onChange() }
        override fun onLost(n: Network) { if (network == n) network = null; onChange() }

        /** Radio seluler butuh beberapa detik untuk menyala saat HP memakai Wi-Fi. */
        fun await(): Network? { first.await(6, TimeUnit.SECONDS); return network }
    }
}
