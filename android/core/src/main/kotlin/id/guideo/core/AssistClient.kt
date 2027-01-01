package id.guideo.core

import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

/** Pengaturan HP ini dari menu Perangkat; HARUS cocok dengan for_phone di sbc/guardian/vision/assist.py. */
data class AssistSettings(val on: Boolean, val threads: Int, val whenTo: When, val battery: Int, val heat: Int) {
    /** Hanya saat aplikasi terbuka, juga saat layar mati, atau hanya saat dicas. */
    enum class When { OPEN, ALWAYS, CHARGING }

    companion object {
        fun from(text: String): AssistSettings = try {
            val o = JSONObject(text)
            AssistSettings(o.getBoolean("on"), o.getInt("threads").coerceIn(1, 8), When.valueOf(o.getString("when").uppercase()),
                o.getInt("battery"), o.getInt("heat"))
        } catch (_: Exception) { AssistSettings(true, 2, When.OPEN, 20, 43) }   // belum pernah dikirim vest, atau vest versi lama
    }
}

/** Pengaturan terakhir dari vest (JSON) diingat HP, supaya di latar belakang HP tidak perlu menyambung hanya untuk bertanya. */
interface AssistStore { var yoloSettings: String }

/** Tanda masuk ke vest: cookie HP orang tua atau token HP anak, sebagai header HTTP. */
data class Login(val header: String, val value: String) {
    companion object {
        fun cookie(v: String) = Login("Cookie", v)
        fun child(token: String) = Login("Authorization", "Bearer $token")
    }
}

/**
 * HP membantu YOLO lewat /ws/assist (kontrak di sbc/guardian/api/assist.py). Vest yang memilih HP dan memutuskan kapan hasilnya
 * dipakai, dan langsung bekerja sendiri bila HP ini berhenti, jadi di sini semua kegagalan cukup dicoba lagi nanti.
 *
 * [decode]: JPEG -> gambar. [unfit]: sebab HP ini tidak boleh membantu saat ini (pengaturan, baterai, panas), atau null.
 * [open]: aplikasi sedang terbuka, jadi boleh menyambung untuk menanyakan pengaturan walau saat ini belum boleh membantu.
 */
class AssistClient(
    private val vest: Vest,
    private val http: VestHttp,
    private val dir: File,
    private val store: AssistStore,
    private val decode: (ByteArray) -> Frame?,
    private val open: () -> Boolean,
    private val unfit: (AssistSettings) -> String?,
    private val retryS: Long = 30,
) : AutoCloseable {
    private data class Target(val path: VestPath, val login: Login) {
        fun same(o: Target?) = o != null && path.key == o.path.key && login == o.login
    }

    // semua keadaan di bawah hanya disentuh thread ini
    private val work = Executors.newSingleThreadScheduledExecutor { Thread(it, "yolo").apply { isDaemon = true } }
    private var target: Target? = null
    private var ws: WebSocket? = null
    private var retry: ScheduledFuture<*>? = null
    private var yolo: Yolo? = null
    private var hash = ""
    private var threads = 0
    private var resting = false             // berhenti karena [unfit], bukan karena gangguan
    private var conf = 0.25f
    private var iou = 0.45f

    /** Bantu lewat jalur ini; null = berhenti. Boleh dipanggil berulang dengan jalur yang sama. */
    fun use(path: VestPath?, login: Login?) = post {
        val next = if (path != null && path.route == Route.LOCAL && login != null) Target(path, login) else null
        if (next == null && target == null) return@post
        if (next != null && next.same(target)) return@post check()
        hangUp("aplikasi ditutup")
        target = next
        if (next != null) connect() else unload()
    }

    /** Pengaturan dari vest lewat jalur lain (/ws/alarm atau laporan HP anak). */
    fun settings(json: String) = post {
        if (json == store.yoloSettings) return@post
        store.yoloSettings = json
        check()
    }

    /** Keadaan HP atau pengaturannya berubah: berhenti sekarang, atau mulai lagi bila tadi berhenti karena itu. */
    private fun check() {
        val why = unfit(AssistSettings.from(store.yoloSettings))
        if (why != null && ws != null) rest(why) else if (why == null && resting) connect()
    }

    private fun rest(why: String) {
        hangUp(why)
        later()
        resting = true
    }

    override fun close() {
        post { hangUp("aplikasi ditutup"); unload() }
        work.shutdown()
    }

    private fun post(f: () -> Unit) { try { work.execute(f) } catch (_: RejectedExecutionException) { } }

    private fun hangUp(reason: String) {
        retry?.cancel(false)
        ws?.let { it.send(JSONObject().put("bye", reason).toString()); it.close(1000, null) }
        ws = null
    }

    private fun unload() { yolo?.close(); yolo = null; hash = ""; threads = 0 }

    private fun later(s: Long = retryS) {
        ws = null
        if (target == null) return
        retry?.cancel(false)
        retry = try { work.schedule(::connect, s, TimeUnit.SECONDS) } catch (_: RejectedExecutionException) { null }
    }

    private fun connect() {
        val t = target ?: return
        if (!open() && unfit(AssistSettings.from(store.yoloSettings)) != null) return later().also { resting = true }
        retry?.cancel(false)
        resting = false
        val request = Request.Builder().url(t.path.baseUrl(vest) + "/ws/assist").header(t.login.header, t.login.value).build()
        val client = http.client(t.path).newBuilder().readTimeout(0, TimeUnit.SECONDS).pingInterval(5, TimeUnit.SECONDS).build()
        ws = client.newWebSocket(request, object : WebSocketListener() {
            private fun mine(s: WebSocket, f: () -> Unit) = post {
                if (s !== ws) return@post
                try { f() } catch (e: Throwable) { // model atau pustaka tidak cocok dengan HP ini: dashboard tidak boleh ikut mati
                    if (e is OutOfMemoryError) unload()
                    hangUp("HP gagal menjalankan YOLO")
                    later(if (e is IOException) retryS else 10 * retryS)
                }
            }
            override fun onMessage(webSocket: WebSocket, text: String) = mine(webSocket) { hello(webSocket, t, JSONObject(text)) }
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) = mine(webSocket) { frame(webSocket, bytes) }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
                // 4401/4403: belum masuk, dicabut, atau perannya baru diganti
                mine(webSocket) { later(if (code == 4401 || code == 4403) 10 * retryS else retryS) }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = mine(webSocket) { later() }
        })
    }

    private fun hello(s: WebSocket, t: Target, m: JSONObject) {
        conf = m.getDouble("conf").toFloat()
        iou = m.getDouble("iou").toFloat()
        m.optJSONObject("phone")?.let { store.yoloSettings = it.toString() }
        val settings = AssistSettings.from(store.yoloSettings)
        unfit(settings)?.let { return rest(it) }
        val wanted = m.getString("model")
        require(Regex("[0-9a-f]{64}").matches(wanted) && m.getInt("size") in 1..MAX_MODEL) { "model dari vest tidak benar" }
        if (hash != wanted || threads != settings.threads) {
            unload()
            yolo = Yolo(model(t, wanted), settings.threads)
            hash = wanted
            threads = settings.threads
        }
        s.send(JSONObject().put("ready", hash).toString())
    }

    /** Model disimpan di HP dan hanya diunduh lagi bila vest memakai model lain. */
    private fun model(t: Target, wanted: String): ByteArray {
        val file = File(dir, "yolo-$wanted.onnx")
        if (file.isFile) file.readBytes().let { if (sha256(it) == wanted) return it }
        val request = Request.Builder().url(t.path.baseUrl(vest) + "/api/model").header(t.login.header, t.login.value).build()
        val bytes = http.client(t.path).newCall(request).execute().use { r ->
            if (!r.isSuccessful) throw IOException("HTTP ${r.code}")
            val source = r.body!!.source()
            source.request(MAX_MODEL + 1L)
            if (source.buffer.size > MAX_MODEL) throw IOException("model terlalu besar")
            source.readByteArray()
        }
        if (sha256(bytes) != wanted) throw IOException("model rusak")
        dir.mkdirs()
        dir.listFiles { f -> f.name.startsWith("yolo-") }?.forEach { it.delete() }
        val part = File(dir, "yolo-unduhan")
        part.writeBytes(bytes)
        part.renameTo(file)
        return bytes
    }

    private fun sha256(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

    private fun frame(s: WebSocket, b: ByteString) {
        val seq = b.substring(0, 4).asByteBuffer().order(ByteOrder.LITTLE_ENDIAN).int
        unfit(AssistSettings.from(store.yoloSettings))?.let { return rest(it) }
        val start = System.nanoTime()
        val image = decode(b.substring(4).toByteArray()) ?: throw IOException("gambar rusak")
        val dets = JSONArray()
        for (d in yolo!!.detect(image, conf, iou)) {
            dets.put(JSONArray().put(d.cls).put(d.conf.toDouble()).apply { d.box.forEach { put(it.toDouble()) } })
        }
        s.send(JSONObject().put("seq", seq).put("w", image.width).put("h", image.height)
            .put("ms", (System.nanoTime() - start) / 1_000_000).put("dets", dets).toString())
    }

    private companion object { const val MAX_MODEL = 64 * 1024 * 1024 }
}
