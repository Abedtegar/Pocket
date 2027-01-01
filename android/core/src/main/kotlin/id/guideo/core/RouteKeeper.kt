package id.guideo.core

/** Jaringan HP saat ini. Dipanggil dari thread latar belakang. */
interface Networks {
    /** Jalur lokal yang mungkin (gateway Wi-Fi, IP manual), urut dari yang paling mungkin. */
    fun local(): List<VestPath>

    /** Jalur internet. Melempar [NoPathException] bila HP tidak punya internet. */
    fun internet(): VestPath
}

data class RouteState(val path: VestPath?, val reason: String = "") {
    val route get() = path?.route
}

/**
 * Memilih dan menjaga jalur ke vest. [check] dipanggil berkala dan setiap jaringan HP berubah.
 * AUTO: lokal selalu didahulukan. LOCAL/INTERNET: hanya jalur itu, tanpa diam-diam pindah.
 */
class RouteKeeper(
    private val networks: Networks,
    private val probe: (VestPath) -> Probe,
    /** true selama pengguna bicara langsung: perpindahan ditunda selama jalur lama masih hidup. */
    private val busy: () -> Boolean = { false },
) {
    @Volatile var state = RouteState(null, "Mencari vest…")
        private set
    private var failures = 0
    private var lastMode: Mode? = null

    @Synchronized
    fun check(mode: Mode): RouteState {
        val modeChanged = mode != lastMode
        lastMode = mode
        val current = state.path
        val local = if (mode == Mode.INTERNET) emptyList() else networks.local()

        // jalur lama tetap dipakai hanya bila masih boleh dan jaringannya masih ada
        val allowed = current != null && when (current.route) {
            Route.LOCAL -> local.any { it.key == current.key }
            Route.INTERNET -> mode != Mode.LOCAL
        }
        var reason = ""
        val found = local.firstOrNull { p ->
            when (val r = probe(p)) {
                is Probe.Ok -> true
                is Probe.Failed -> { if (reason.isEmpty()) reason = r.reason; false }
            }
        }
        if (found != null) {
            // tombol manual langsung berlaku; perpindahan otomatis menunggu selesai bicara
            val wait = current != null && allowed && current.key != found.key && !modeChanged && busy()
            return if (wait && probe(current!!) is Probe.Ok) keep(current) else keep(found)
        }
        // satu kegagalan bisa hanya gangguan sesaat di Wi-Fi ramai
        if (current?.route == Route.LOCAL && allowed && ++failures < MAX_FAILURES) return state

        if (mode == Mode.LOCAL) {
            return lost(reason.ifEmpty { "HP tidak tersambung ke Wi-Fi" })
        }
        return try {
            val p = networks.internet()
            when (val r = probe(p)) {
                is Probe.Ok -> keep(p)
                is Probe.Failed ->
                    if (current?.key == p.key && allowed && ++failures < MAX_FAILURES) state else lost(both(mode, reason, r.reason))
            }
        } catch (e: NoPathException) {
            lost(both(mode, reason, e.message!!))
        }
    }

    /** Di AUTO, sebab jalur lokal (mis. sertifikat kedaluwarsa) jangan tertutup oleh sebab jalur internet. */
    private fun both(mode: Mode, local: String, internet: String) =
        if (mode != Mode.AUTO) internet
        else "Lokal: ${local.ifEmpty { "HP tidak tersambung ke Wi-Fi" }}.\nInternet: $internet"

    private fun keep(path: VestPath): RouteState {
        failures = 0
        // objek lama dipertahankan supaya sambungannya tidak diputus
        if (state.path?.key != path.key) state = RouteState(path)
        return state
    }

    private fun lost(reason: String): RouteState {
        failures = 0
        state = RouteState(null, reason)
        return state
    }

    companion object { const val MAX_FAILURES = 2 }
}
