package id.guideo.core

import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.ConcurrentHashMap
import kotlin.concurrent.thread

/**
 * Proxy kecil di dalam HP (127.0.0.1) antara WebView dan vest. WebView tidak bisa disuruh memakai jaringan atau IP
 * tertentu, tetapi bisa memakai proxy; di sinilah jalur lokal/internet dipilih tanpa DNS dan tanpa memuat ulang halaman.
 *
 * Isi HTTPS tidak dibuka di sini (CONNECT hanya meneruskan byte terenkripsi). Tujuan selain vest ditolak, supaya
 * aplikasi lain di HP tidak bisa memakainya sebagai proxy umum.
 */
class TunnelProxy(private val vest: Vest) : AutoCloseable {
    private val server = ServerSocket(0, 64, InetAddress.getByName("127.0.0.1"))
    private val open: MutableSet<Socket> = ConcurrentHashMap.newKeySet()
    @Volatile private var path: VestPath? = null
    val port: Int get() = server.localPort

    init {
        thread(name = "tunnel", isDaemon = true) {
            while (!server.isClosed) {
                val client = try { server.accept() } catch (_: IOException) { break }
                thread(name = "tunnel-conn", isDaemon = true) { serve(client) }
            }
        }
    }

    /** Ganti jalur. Sambungan lama diputus supaya halaman menyambung ulang lewat jalur baru. */
    fun use(next: VestPath?) {
        val changed = path?.key != next?.key
        path = next
        if (changed) dropAll()
    }

    private fun dropAll() = open.toList().forEach { close(it) }

    private fun serve(client: Socket) {
        var upstream: Socket? = null
        open += client
        try {
            client.tcpNoDelay = true
            client.soTimeout = 10_000
            val head = readHead(client.getInputStream()) ?: return
            val (method, target) = head.decodeToString().substringBefore("\r\n").split(" ").let {
                if (it.size < 3) return
                it[0] to it[1]
            }
            val connect = method == "CONNECT"
            val authority = if (connect) target else target.removePrefix("http://").substringBefore("/")
            val host = authority.substringBeforeLast(":")
            val port = authority.substringAfterLast(":", "").toIntOrNull() ?: if (connect) 443 else 80
            val p = path
            val allowed = p != null && if (p.plain != null) host == p.plain.hostAddress && port == vest.plainPort
            else connect && host.equals(vest.host, ignoreCase = true) && port == vest.tlsPort
            if (!allowed) return reply(client, if (p == null) "502 Vest Tidak Terjangkau" else "403 Bukan Vest")

            val up = try { dial(p!!, host, port) } catch (_: IOException) { return reply(client, "502 Vest Tidak Terjangkau") }
            upstream = up
            open += up
            if (path?.key != p.key) return // jalur berganti saat sedang menyambung
            client.soTimeout = 0
            // http://: permintaan utuh diteruskan; server wajib menerima bentuk "GET http://host/path" (RFC 9112 3.2.2)
            if (connect) client.getOutputStream().write("HTTP/1.1 200 OK\r\n\r\n".toByteArray())
            else up.getOutputStream().write(head)

            val back = thread(name = "tunnel-down", isDaemon = true) { pump(up, client) }
            pump(client, up)
            back.join()
        } catch (_: IOException) {
            // sambungan putus: browser menyambung ulang sendiri
        } finally {
            listOfNotNull(client, upstream).forEach { open -= it; close(it) }
        }
    }

    private fun dial(p: VestPath, host: String, port: Int): Socket {
        val addrs = if (p.plain != null) listOf(p.plain) else p.resolve(host)
        var last: IOException = IOException("alamat kosong")
        for (a in addrs) {
            val s = p.sockets.createSocket()
            try {
                s.tcpNoDelay = true // suara dan perintah kecil tidak ditahan
                s.connect(InetSocketAddress(a, port), if (p.route == Route.LOCAL) 3_000 else 8_000)
                return s
            } catch (e: IOException) {
                close(s)
                last = e
            }
        }
        throw last
    }

    private fun pump(from: Socket, to: Socket) {
        try {
            val buf = ByteArray(16 * 1024)
            val input: InputStream = from.getInputStream()
            val out: OutputStream = to.getOutputStream()
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                out.write(buf, 0, n)
            }
            to.shutdownOutput()
        } catch (_: IOException) {
            close(from)
            close(to)
        }
    }

    private fun readHead(input: InputStream): ByteArray? {
        val out = java.io.ByteArrayOutputStream()
        var tail = 0
        while (out.size() < 64 * 1024) {
            val b = input.read()
            if (b < 0) return null
            out.write(b)
            tail = (tail shl 8) or b
            if (tail == 0x0d0a0d0a) return out.toByteArray()
        }
        return null
    }

    private fun reply(s: Socket, status: String) =
        s.getOutputStream().write("HTTP/1.1 $status\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray())

    private fun close(s: Socket) = try { s.close() } catch (_: IOException) { }

    override fun close() {
        server.close()
        dropAll()
    }
}
