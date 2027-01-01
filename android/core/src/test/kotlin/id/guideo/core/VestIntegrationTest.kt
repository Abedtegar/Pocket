package id.guideo.core

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.ServerSocket
import java.security.KeyStore
import java.security.cert.CertificateFactory
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import javax.net.SocketFactory
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import kotlin.concurrent.thread

/** Terhadap API vest asli (src/test/python/vest.py). Butuh GUARDIAN_PY = python dengan dependensi sbc. */
class VestIntegrationTest {
    @get:Rule val dir = TemporaryFolder()
    private val loopback = InetAddress.getByName("127.0.0.1")
    private val ports = List(2) { ServerSocket(0) }.map { s -> s.localPort.also { s.close() } }
    private val vest = Vest("vest.test", ports[0], ports[1])
    private lateinit var server: Process
    private lateinit var trusting: OkHttpClient

    private fun path(route: Route = Route.LOCAL, key: String = "a", plain: Boolean = false) =
        VestPath(route, key, SocketFactory.getDefault(), if (plain) loopback else null) { listOf(loopback) }

    private fun startServer() {
        server = ProcessBuilder(System.getenv("GUARDIAN_PY"), File("src/test/python/vest.py").absolutePath,
            dir.root.path, "${vest.tlsPort}", "${vest.plainPort}").redirectError(ProcessBuilder.Redirect.INHERIT).start()
        assertEquals("siap", server.inputStream.bufferedReader().readLine())
    }
    private fun stopServer() { server.destroyForcibly().waitFor() }
    private fun command(s: String) { server.outputStream.write("$s\n".toByteArray()); server.outputStream.flush() }

    @Before fun setUp() {
        assumeTrue("GUARDIAN_PY tidak diisi", !System.getenv("GUARDIAN_PY").isNullOrEmpty())
        startServer()
        val ks = KeyStore.getInstance(KeyStore.getDefaultType()).apply { load(null) }
        ks.setCertificateEntry("v", CertificateFactory.getInstance("X.509").generateCertificate(File(dir.root, "cert.pem").inputStream()))
        val tm = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply { init(ks) }.trustManagers
        val ssl = SSLContext.getInstance("TLS").apply { init(null, tm, null) }
        trusting = OkHttpClient.Builder().sslSocketFactory(ssl.socketFactory, tm[0] as X509TrustManager).build()
    }
    @After fun tearDown() { if (::server.isInitialized) stopServer() }

    /** Peniru WebView: semua lewat TunnelProxy, tidak tahu IP vest. */
    private fun browser(t: TunnelProxy) = trusting.newBuilder().retryOnConnectionFailure(false)
        .proxy(Proxy(Proxy.Type.HTTP, InetSocketAddress(loopback, t.port))).callTimeout(5, TimeUnit.SECONDS).build()

    private fun login(c: OkHttpClient, base: String): String {
        val body = """{"password":"rahasia"}""".toRequestBody("application/json".toMediaType())
        return c.newCall(Request.Builder().url("$base/api/login").post(body).build()).execute()
            .use { it.header("Set-Cookie")!!.substringBefore(";") }
    }
    private fun get(c: OkHttpClient, url: String) =
        c.newCall(Request.Builder().url(url).build()).execute().use { it.code to it.body!!.string() }

    @Test fun `probe hanya menerima vest dengan sertifikat yang cocok`() {
        assertEquals(Probe.Ok, VestHttp(vest, trusting).probe(path()))
        assertEquals(Probe.Ok, VestHttp(vest).probe(path(plain = true)))
        assertTrue((VestHttp(vest).probe(path()) as Probe.Failed).reason.contains("Sertifikat"))        // CA tak dikenal
        val other = VestHttp(vest.copy(host = "lain.test"), trusting).probe(path())
        assertTrue((other as Probe.Failed).reason.contains("Sertifikat"))                              // nama lain
        stopServer()
        assertEquals(Probe.Failed("Vest tidak menjawab"), VestHttp(vest, trusting).probe(path()))
    }

    @Test fun `terowongan meneruskan https dan websocket, menolak tujuan lain, dan memutus saat jalur berganti`() {
        TunnelProxy(vest).use { t ->
            val c = browser(t)
            val base = path().baseUrl(vest)
            assertThrowsIo { get(c, base) }                                                            // belum ada jalur
            t.use(path())
            assertEquals(200 to "halaman vest", get(c, "$base/"))
            assertThrowsIo { get(c, "https://contoh.test/") }
            assertEquals(403, get(c, "http://127.0.0.1:${vest.plainPort}/").first)                     // http tidak diizinkan

            val cookie = login(c, base)
            val q = LinkedBlockingQueue<String>()
            fun open() = c.newBuilder().callTimeout(0, TimeUnit.SECONDS).build().newWebSocket(
                Request.Builder().url("$base/ws/alarm").header("Cookie", cookie).build(), object : WebSocketListener() {
                    override fun onMessage(webSocket: WebSocket, text: String) { q += text }
                    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { q += "putus" }
                })
            open()
            assertTrue(q.poll(5, TimeUnit.SECONDS)!!.contains("hello"))
            t.use(path(key = "a"))                                                                     // jalur sama: tetap
            command("alarm x1")
            assertTrue(q.poll(5, TimeUnit.SECONDS)!!.contains("x1"))
            t.use(path(key = "b"))
            assertEquals("putus", q.poll(5, TimeUnit.SECONDS))
            open()
            assertTrue(q.poll(5, TimeUnit.SECONDS)!!.contains("hello"))                                // lewat jalur baru
        }
    }

    @Test fun `cadangan http lewat terowongan`() {
        TunnelProxy(vest).use { t ->
            val p = path(plain = true)
            t.use(p)
            val c = browser(t)
            assertEquals("http://127.0.0.1:${vest.plainPort}", p.baseUrl(vest))
            repeat(3) { assertEquals(200 to "halaman vest", get(c, p.baseUrl(vest) + "/")) }
            val cookie = login(c, p.baseUrl(vest))
            val r = c.newCall(Request.Builder().url(p.baseUrl(vest) + "/api/auth?x=1").header("Cookie", cookie).build()).execute()
            assertTrue(r.use { it.body!!.string() }.contains("\"logged_in\":true"))
        }
    }

    @Test fun `alarm datang langsung, yang terlewat dikirim ulang sekali, dan sesi habis diberitahukan`() {
        val log = LinkedBlockingQueue<String>()
        val store = object : AlarmStore { override var lastTs = ""; override var seenIds = emptyList<String>() }
        var cookie: String? = null
        val http = VestHttp(vest, trusting)
        val keeper = RouteKeeper(object : Networks {
            override fun local() = listOf(path())
            override fun internet(): VestPath = throw NoPathException("tanpa internet")
        }, http::probe)
        val client = AlarmClient(vest, http, keeper, { cookie }, store, object : AlarmListener {
            override fun onAlarm(alarm: Alarm) { log += "alarm ${alarm.id} ${alarm.severity} ${alarm.missed}" }
            override fun onHandled(id: String) { log += "ditangani $id" }
            override fun onConnected(route: Route) { log += "tersambung $route" }
            override fun onDisconnected(reason: String, needLogin: Boolean) { log += if (needLogin) "masuk" else "putus" }
        }, backoffS = listOf(1))
        fun next(): String = log.poll(8, TimeUnit.SECONDS) ?: "(tidak ada)"
        fun until(s: String) { while (true) { val n = next(); if (n == s) return; if (n !in setOf("putus", "masuk")) fail("$n, bukan $s") } }
        val t = thread { client.run() }
        assertEquals("masuk", next())
        cookie = "guardian_session=palsu"; client.kick()
        assertEquals("masuk", next())                                                                  // ditolak server
        cookie = login(http.client(path()), path().baseUrl(vest)); client.kick()
        until("tersambung LOCAL")
        command("alarm a1"); assertEquals("alarm a1 3 false", next())
        command("ack a1"); assertEquals("ditangani a1", next())
        stopServer()
        assertEquals("putus", next())
        // alarm terjadi saat HP tidak tersambung
        startServer(); command("simpan a2")
        val seen = generateSequence { next().takeIf { it != "(tidak ada)" } }
            .filter { it != "putus" }.take(2).toMutableList()
        if (seen.size < 2) { client.kick(); fail("yang terlewat tidak datang: $seen") }
        assertEquals("tersambung LOCAL", seen[0])
        assertTrue(seen[1].startsWith("alarm a2"))                                                     // a1 tidak terulang
        client.stop(); t.join(5000)
        assertTrue(!t.isAlive)
    }

    private fun assertThrowsIo(f: () -> Unit) { try { f() } catch (_: IOException) { return }; fail("harus gagal") }
}
