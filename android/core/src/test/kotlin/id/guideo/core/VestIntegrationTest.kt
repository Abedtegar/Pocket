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
    private lateinit var answers: java.io.BufferedReader
    private lateinit var trusting: OkHttpClient

    private fun path(route: Route = Route.LOCAL, key: String = "a", plain: Boolean = false) =
        VestPath(route, key, SocketFactory.getDefault(), if (plain) loopback else null) { listOf(loopback) }

    private fun startServer() {
        server = ProcessBuilder(System.getenv("GUARDIAN_PY"), File("src/test/python/vest.py").absolutePath,
            dir.root.path, "${vest.tlsPort}", "${vest.plainPort}").redirectError(ProcessBuilder.Redirect.INHERIT).start()
        answers = server.inputStream.bufferedReader()
        assertEquals("siap", answers.readLine())
    }
    private fun stopServer() { server.destroyForcibly().waitFor() }
    private fun command(s: String) { server.outputStream.write("$s\n".toByteArray()); server.outputStream.flush() }

    private fun ask(s: String): String { command("$s x"); return answers.readLine() }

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
            assertTrue(q.poll(5, TimeUnit.SECONDS)!!.contains("yolo"))                                 // pengaturan bantuan YOLO HP ini
            t.use(path(key = "a"))                                                                     // jalur sama: tetap
            assertTrue(q.poll(5, TimeUnit.SECONDS)!!.contains("idle"))                                 // tidak ada panggilan darurat
            command("alarm x1")
            repeat(2) { assertTrue(q.poll(5, TimeUnit.SECONDS)!!.contains("x1")) }                     // alarm dan panggilannya
            t.use(path(key = "b"))
            assertEquals("putus", q.poll(5, TimeUnit.SECONDS))
            open()
            assertTrue(q.poll(5, TimeUnit.SECONDS)!!.contains("hello"))                                // lewat jalur baru
        }
    }

    @Test fun `sambungan diam yang sudah ditutup vest tidak dianggap vest hilang`() {
        val http = VestHttp(vest)
        assertEquals(Probe.Ok, http.probe(path(plain = true)))
        Thread.sleep(1500)                                  // vest.py menutup sambungan diam setelah 1 s
        assertEquals(Probe.Ok, http.probe(path(plain = true)))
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
        val store = object : AlarmStore { override var lastSeq = -1L; override var seenIds = emptyList<String>() }
        var cookie: String? = null
        val http = VestHttp(vest, trusting)
        val keeper = RouteKeeper(object : Networks {
            override fun local() = listOf(path())
            override fun internet(): VestPath = throw NoPathException("tanpa internet")
        }, http::probe)
        val client = AlarmClient(vest, http, keeper, { cookie }, store, object : AlarmListener {
            override fun onAlarm(alarm: Alarm) { log += "alarm ${alarm.id} ${alarm.severity} ${alarm.missed}" }
            override fun onHandled(id: String) { log += "ditangani $id" }
            override fun onCall(id: String, ringing: Boolean, ring: Int) { if (id.isNotEmpty()) log += "panggilan $id $ringing" }
            override fun onRecording(r: Recording, http: OkHttpClient, baseUrl: String, cookie: String) {
                val req = Request.Builder().url(baseUrl + r.url).header("Cookie", cookie).build()
                log += "rekaman ${r.id} " + http.newCall(req).execute().use { it.body!!.string().take(4) }
            }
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
        command("alarm a1")
        assertEquals(setOf("alarm a1 3 false", "panggilan a1 true"), setOf(next(), next()))
        command("ack a1")
        assertEquals(setOf("ditangani a1", "panggilan a1 false"), setOf(next(), next()))
        stopServer()
        assertEquals("putus", next())
        // alarm terjadi saat HP tidak tersambung
        startServer(); command("simpan a2")
        val seen = generateSequence { next().takeIf { it != "(tidak ada)" } }
            .filter { it != "putus" }.take(2).toMutableList()
        if (seen.size < 2) { client.kick(); fail("yang terlewat tidak datang: $seen") }
        assertEquals("tersambung LOCAL", seen[0])
        assertTrue(seen[1].startsWith("alarm a2"))                                                     // a1 tidak terulang
        // rekaman yang tidak dijawab, diunduh dengan sesi yang sama
        command("rekam a2")
        assertEquals("rekaman a2 OggS", next())
        client.stop(); t.join(5000)
        assertTrue(!t.isAlive)
        // database vest dibuat baru, nomornya mulai lagi dari awal: alarm di sana tetap datang
        store.lastSeq = 1000
        command("simpan a3")
        val again = AlarmClient(vest, http, keeper, { cookie }, store, object : AlarmListener {
            override fun onAlarm(alarm: Alarm) { log += "alarm ${alarm.id}" }
            override fun onHandled(id: String) {}
            override fun onConnected(route: Route) {}
            override fun onDisconnected(reason: String, needLogin: Boolean) {}
        })
        val t2 = thread { again.run() }
        assertEquals("alarm a3", generateSequence { next() }.first { it == "alarm a3" || it == "(tidak ada)" })
        again.stop(); t2.join(5000)
        assertTrue("${store.lastSeq}", store.lastSeq in 1..10)
    }

    @Test fun `hp anak dipasangkan, lokasinya diterima hanya saat dekat, dan darurat sampai`() {
        // lewat HTTP: tidak dihitung sebagai hotspot, jadi kedekatan hanya dari kode BLE
        val p = path(Route.INTERNET, plain = true)
        val http = VestHttp(vest)
        val api = ChildApi(vest, http)
        try { api.pair(p, "salah", "HP"); fail("password salah diterima") } catch (_: WrongPasswordException) { }
        val token = api.pair(p, "rahasia", "HP Budi", "0812-345").also { assertEquals("0812345", it.phone) }.token
        val child = Request.Builder().url(p.baseUrl(vest) + "/api/status").header("Authorization", "Bearer $token").build()
        assertEquals(401, http.client(p).newCall(child).execute().use { it.code })                     // bukan kunci dashboard

        val log = LinkedBlockingQueue<Any>()
        var online = true
        val keeper = RouteKeeper(object : Networks {
            override fun local() = emptyList<VestPath>()
            override fun internet() = if (online) p else throw NoPathException("HP tidak punya internet, nyalakan data seluler")
        }, http::probe)
        var saved: String? = null
        val heard = LinkedBlockingQueue<ByteArray>()
        val mic = java.util.concurrent.atomic.AtomicReference<((ByteArray) -> Unit)?>()
        val audio = object : CallAudio {
            override fun mic(send: ((ByteArray) -> Unit)?) { mic.set(send) }
            override fun play(ulaw: ByteArray) { heard += ulaw }
            override fun stop() { mic.set(null) }
        }
        val client = ChildClient(api, keeper, token, object : ChildSource {
            override fun fix() = Fix(-7.25, 112.75, 12.0, 1.0)
            override fun battery() = 77
        }, object : ChildListener {
            override fun onNearHint(near: Boolean) { log += near }
            override fun onState(state: ChildState) { log += state }
            override fun onPanic(state: PanicState) { log += state }
            override fun onPanicId(id: String?) { saved = id }
        }, audio, farEveryS = 30.0, settleS = 0.2, panicWaitS = listOf(1))
        fun <T> until(what: String, pick: (Any) -> T?): T {
            val end = System.nanoTime() + 10_000_000_000
            while (System.nanoTime() < end) pick(log.poll(10, TimeUnit.SECONDS) ?: break)?.let { return it }
            throw AssertionError("tidak terjadi: $what")
        }
        fun state(what: String, f: (ChildState) -> Boolean) = until(what) { (it as? ChildState)?.takeIf(f) }
        fun hp() = org.json.JSONObject(ask("hp"))
        val t = thread { client.run() }
        state("laporan dari jauh") { !it.hint && it.okAt != null }
        assertTrue(hp().run { isNull("lat") && !getBoolean("near") && getInt("battery") == 77 })       // jauh: tanpa lokasi

        client.heard(ask("kode"))
        state("dekat") { it.near }
        val end = System.nanoTime() + 5_000_000_000
        while (!hp().getBoolean("near") && System.nanoTime() < end) Thread.sleep(50)
        hp().run { assertEquals(-7.25, getDouble("lat"), 0.0); assertEquals("ble", getString("near_via")) }

        online = false; client.kick(); keeper.check(Mode.AUTO); keeper.check(Mode.AUTO)
        client.panic.on(); client.panic.on()                                                              // ketukan ganda
        until("gagal dilaporkan") { (it as? PanicState.Retrying)?.also { r -> assertTrue(r.reason.contains("seluler")) } }
        assertTrue(hp().isNull("panic"))
        online = true
        fun live(answered: String?) = until("suara tersambung, dijawab $answered") { (it as? PanicState.Live)?.takeIf { l -> l.connected && l.answeredBy == answered } }
        live(null)
        hp().getJSONObject("panic").run {
            assertEquals("phone", getString("loc_src")); assertEquals(112.75, getDouble("lon"), 0.0)
        }

        // dua arah
        assertEquals("True", ask("jawab"))
        live("HP Ibu")
        assertEquals(0x33.toByte(), heard.poll(5, TimeUnit.SECONDS)!![0])
        mic.get()!!(ByteArray(320) { 0x22 })
        assertEquals("34", ask("suara"))
        // dimatikan lalu dinyalakan lagi: darurat baru, dan orang tua yang masih mendengar tidak terputus
        fun call() = org.json.JSONObject(ask("panggilan"))
        fun waitCall(what: String, f: (org.json.JSONObject) -> Boolean) {
            repeat(100) { if (f(call())) return; Thread.sleep(50) }
            fail("tidak terjadi: $what, ${call()}")
        }
        val first = call().getString("id")
        client.panic.off()
        until("dimatikan") { it as? PanicState.Off }
        waitCall("mati di vest") { !it.getBoolean("on") }
        assertEquals(null, mic.get())
        client.panic.on()
        live("HP Ibu")
        val id = call().getString("id")
        assertTrue(id != first)
        // vest mati di tengah panggilan, lalu hidup lagi: dilanjutkan
        stopServer()
        until("terputus") { (it as? PanicState.Live)?.takeIf { l -> !l.connected } }
        startServer()
        live(null)
        assertEquals(id, call().getString("id"))
        // aplikasi HP anak dimatikan sistem, lalu dijalankan lagi: panggilan yang sama dilanjutkan
        assertEquals(id, saved)
        client.panic.stop()
        fun line(report: (PanicState) -> Unit) = PanicLine(api, keeper, token, { api.panic(it, token, null, null, 77) }, audio, report, listOf(1), 60) { saved = it }
        for (i in 0 until 100) if (mic.get() != null) Thread.sleep(20)
        assertEquals(null, mic.get())
        assertEquals(id, saved)
        val second = line { log += it }
        second.resume(id)
        live(null)
        assertEquals(id, call().getString("id"))
        command("ack $id")
        assertTrue(until("ditandai aman") { it as? PanicState.Ended }.safe)
        repeat(50) { if (saved != null) Thread.sleep(20) }
        assertEquals(null, saved)
        // panggilan yang dilanjutkan ternyata sudah selesai, dan tombolnya ditekan lagi: darurat baru
        second.resume(id); second.on()
        live(null)
        assertTrue(id != call().getString("id") && saved == call().getString("id"))
        command("tak_dijawab x")
        assertTrue(!until("tidak ada yang menjawab") { it as? PanicState.Ended }.safe)
        second.stop()

        assertEquals("lepas", ask("lepas")); client.kick()
        state("dilepas") { it.revoked }
        t.join(5000); assertTrue(!t.isAlive)
        line { log += it }.on()
        until("darurat ditolak") { it as? PanicState.Failed }
        client.stop()
        api.unpair(p, token, "apa saja")                                                               // sudah lepas: boleh keluar
    }

    @Test fun `di hotspot hp anak dianggap dekat tanpa bluetooth, dan keluar butuh password`() {
        val api = ChildApi(vest, VestHttp(vest, trusting))
        val token = api.pair(path(), "rahasia", "HP").token
        assertTrue(api.location(path(), token, null, null, null).near)
        try { api.unpair(path(), token, "salah"); fail("password salah diterima") } catch (_: WrongPasswordException) { }
        assertTrue(api.location(path(), token, null, null, null).near)
        api.unpair(path(), token, "rahasia")
        try { api.location(path(), token, null, null, null); fail("token lama masih berlaku") } catch (_: RevokedException) { }
    }

    @Test fun `kode ble hanya dari vest`() {
        val code = ByteArray(8) { (it * 30).toByte() }
        assertEquals("001e3c5a7896b4d2", Beacon.code("GUIDEO".toByteArray() + code))
        for (bad in listOf(null, code, "GUIDEX".toByteArray() + code, "GUIDEO".toByteArray() + code + 1)) assertEquals(null, Beacon.code(bad))
    }

    @Test fun `hp membantu yolo, dan vest langsung tahu saat hp berhenti`() {
        val py = System.getenv("GUARDIAN_PY")
        assertEquals(0, ProcessBuilder(py, "src/test/python/yolo_ref.py", dir.root.path).inheritIO().start().waitFor())
        stopServer(); startServer()                                     // kamera vest sekarang melihat gambar contoh
        val p = path()
        val cookie = Login.cookie(login(VestHttp(vest, trusting).client(p), p.baseUrl(vest)))
        fun yolo() = org.json.JSONObject(ask("yolo"))
        fun until(what: String, f: (org.json.JSONObject) -> Boolean): org.json.JSONObject {
            val end = System.nanoTime() + 15_000_000_000
            while (true) { val y = yolo(); if (f(y)) return y; if (System.nanoTime() > end) fail("$what: $y"); Thread.sleep(50) }
        }
        var tired: String? = null
        val cache = dir.newFolder("model")
        fun client(open: () -> Boolean = { true }, store: AssistStore = object : AssistStore { override var yoloSettings = "" }, unfit: (AssistSettings) -> String? = { tired }) =
            AssistClient(vest, VestHttp(vest, trusting), cache, store, ::frame, open, unfit, retryS = 1)
        val hp = client()
        hp.use(path(Route.INTERNET, "i"), cookie)                       // lewat internet tidak pernah membantu
        Thread.sleep(300)
        assertEquals("off", yolo().getString("mode"))
        hp.use(p, cookie)
        val y = until("HP membantu") { it.getString("mode") == "active" && !it.isNull("last") }
        val d = y.getJSONObject("last").getJSONArray("dets").getJSONObject(0)
        assertEquals("gunting", d.getString("label"))
        assertEquals(1, cache.list()!!.size)
        hp.use(p, cookie)                                               // pemeriksaan jalur berkala tidak memutus
        Thread.sleep(200)
        assertEquals("active", yolo().getString("mode"))
        tired = "HP panas"
        until("berhenti karena panas") { it.getString("mode") == "off" && it.getString("reason") == "HP panas" }
        tired = null
        until("membantu lagi") { it.getString("mode") == "active" }
        hp.use(null, null)
        until("aplikasi ditutup") { it.getString("mode") == "off" && it.getString("reason") == "aplikasi ditutup" }
        // model yang rusak di HP diunduh ulang
        cache.listFiles()!!.single().writeText("rusak")
        val two = client()
        two.use(p, cookie)
        until("HP kedua membantu") { it.getString("mode") == "active" }
        stopServer(); startServer()                                     // vest dinyalakan ulang: tersambung lagi sendiri
        until("tersambung lagi") { it.getString("mode") == "active" }
        // HP anak (token) didahulukan; pengaturannya diikuti juga saat aplikasinya tertutup
        val anak = ChildApi(vest, VestHttp(vest, trusting)).pair(p, "rahasia", "HP Anak").token
        fun atur(s: String) { command("atur $s"); answers.readLine() }
        var open = false
        val store = object : AssistStore { @Volatile override var yoloSettings = "" }
        val three = client({ open }, store) { s -> when { !s.on -> "dimatikan"; s.whenTo == AssistSettings.When.OPEN && !open -> "aplikasi ditutup"; else -> null } }
        three.use(p, Login.child(anak))                                 // belum tahu pengaturannya dan tertutup: diam saja
        Thread.sleep(300)
        assertEquals("", store.yoloSettings)
        three.settings(ChildApi(vest, VestHttp(vest, trusting)).location(p, anak, null, null, 90).yolo)     // dari laporan lokasi
        until("HP anak menggantikan") { it.getString("mode") == "active" && it.getString("name") == "HP Anak" }
        assertEquals(AssistSettings(true, 2, AssistSettings.When.ALWAYS, 50, 43), AssistSettings.from(store.yoloSettings))
        atur("speed=\"cepat\"")                                  // diubah saat sedang membantu
        until("4 thread") { AssistSettings.from(store.yoloSettings).threads == 4 && it.getString("name") == "HP Anak" }
        atur("when=\"open\"")
        until("HP kedua menggantikan") { it.getString("mode") == "active" && it.getString("name") == "Perangkat" }
        open = true
        three.use(p, Login.child(anak))                                 // aplikasi HP anak dibuka
        until("HP anak lagi") { it.getString("mode") == "active" && it.getString("name") == "HP Anak" }
        three.close(); two.close()
        until("ditutup") { it.getString("mode") == "off" }
        hp.close()
    }

    private fun assertThrowsIo(f: () -> Unit) { try { f() } catch (_: IOException) { return }; fail("harus gagal") }

    @Test fun `ulaw sama dengan vest`() {
        val x = shortArrayOf(0, 1, -1, 100, -100, 5000, -5000, 32767, -32768)
        assertEquals(listOf(0xFF, 0xFF, 0x7F, 0xF2, 0x72, 0xAB, 0x2B, 0x80, 0x00), Ulaw.encode(x).map { it.toInt() and 0xFF })
        x.zip(Ulaw.decode(Ulaw.encode(x)).toList()).forEach { (a, b) -> assertTrue("$a $b", kotlin.math.abs(a - b) <= maxOf(8, kotlin.math.abs(a.toInt()) / 16)) }
    }
}
