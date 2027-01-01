package id.guideo.core

import okhttp3.Dns
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.IOException
import java.net.InetAddress
import java.net.Proxy
import java.util.concurrent.TimeUnit
import javax.net.SocketFactory
import javax.net.ssl.SSLException

enum class Mode { AUTO, LOCAL, INTERNET }
enum class Route { LOCAL, INTERNET }

/** Vest dikenali dari nama (dicocokkan dengan sertifikat HTTPS), bukan dari IP. */
data class Vest(val host: String, val tlsPort: Int = 443, val plainPort: Int = 8000)

/**
 * Satu cara mencapai vest: lewat jaringan mana ([sockets]) dan ke IP mana ([resolve]).
 * [plain] = HTTP tanpa enkripsi langsung ke IP, hanya untuk uji coba tanpa sertifikat.
 */
class VestPath(
    val route: Route,
    /** Sama = jalur yang sama; berubah = sambungan lama harus diputus. */
    val key: String,
    val sockets: SocketFactory,
    val plain: InetAddress? = null,
    val resolve: (String) -> List<InetAddress>,
) {
    fun baseUrl(vest: Vest): String = when {
        plain != null -> "http://${plain.hostAddress}:${vest.plainPort}"
        vest.tlsPort == 443 -> "https://${vest.host}"
        else -> "https://${vest.host}:${vest.tlsPort}"
    }
}

/** Hasil pemeriksaan; [reason] siap ditampilkan ke pengguna. */
sealed class Probe {
    data object Ok : Probe()
    data class Failed(val reason: String) : Probe()
}

class VestHttp(private val vest: Vest, base: OkHttpClient = OkHttpClient()) {
    private val base = base.newBuilder().proxy(Proxy.NO_PROXY).retryOnConnectionFailure(false).build()
    private var cached: Pair<String, OkHttpClient>? = null

    /** Klien yang hanya memakai jalur ini. Sambungan dipakai ulang selama jalurnya sama. */
    @Synchronized
    fun client(path: VestPath): OkHttpClient {
        cached?.let { (key, c) -> if (key == path.key) return c }
        val client = base.newBuilder()
            .socketFactory(path.sockets)
            .connectionPool(okhttp3.ConnectionPool(2, 1, TimeUnit.MINUTES))
            .dns(object : Dns {
                override fun lookup(hostname: String) =
                    path.resolve(hostname).ifEmpty { throw IOException("alamat vest tidak ditemukan") }
            })
            .build()
        cached = path.key to client
        return client
    }

    /** Memastikan yang menjawab benar-benar vest: sertifikat cocok (kecuali jalur plain) dan API-nya dikenal. */
    fun probe(path: VestPath): Probe {
        val s = if (path.route == Route.LOCAL) 3L else 8L
        val client = client(path).newBuilder().connectTimeout(s, TimeUnit.SECONDS).callTimeout(s + 2, TimeUnit.SECONDS).build()
        val request = Request.Builder().url(path.baseUrl(vest) + "/api/auth").build()
        return try {
            client.newCall(request).execute().use { r ->
                val body = r.body?.string().orEmpty()
                val known = r.isSuccessful && runCatching { JSONObject(body).has("logged_in") }.getOrDefault(false)
                if (known) Probe.Ok else Probe.Failed("Yang menjawab bukan program vest (HTTP ${r.code})")
            }
        } catch (e: SSLException) {
            Probe.Failed("Sertifikat vest tidak cocok atau kedaluwarsa")
        } catch (e: IOException) {
            Probe.Failed(if (e is NoPathException) e.message!! else "Vest tidak menjawab")
        }
    }
}

/** Jalur tidak tersedia karena keadaan HP; pesannya ditampilkan apa adanya. */
class NoPathException(message: String) : IOException(message)
