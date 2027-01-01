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

/**
 * HP membantu YOLO lewat /ws/assist (kontrak di sbc/guardian/api/assist.py). Vest yang memutuskan kapan hasilnya dipakai dan
 * langsung bekerja sendiri bila HP ini berhenti, jadi di sini semua kegagalan cukup dicoba lagi nanti.
 *
 * [decode]: JPEG -> gambar. [unfit]: sebab HP ini tidak boleh membantu saat ini (baterai, panas), atau null.
 */
class AssistClient(
    private val vest: Vest,
    private val http: VestHttp,
    private val dir: File,
    private val decode: (ByteArray) -> Frame?,
    private val unfit: () -> String?,
    private val threads: Int = 2,
    private val retryS: Long = 30,
) : AutoCloseable {
    private data class Target(val path: VestPath, val cookie: String) {
        fun same(o: Target?) = o != null && path.key == o.path.key && cookie == o.cookie
    }

    // semua keadaan di bawah hanya disentuh thread ini
    private val work = Executors.newSingleThreadScheduledExecutor { Thread(it, "yolo").apply { isDaemon = true } }
    private var target: Target? = null
    private var ws: WebSocket? = null
    private var retry: ScheduledFuture<*>? = null
    private var yolo: Yolo? = null
    private var hash = ""
    private var conf = 0.25f
    private var iou = 0.45f

    /** Bantu lewat jalur ini; null = berhenti. Boleh dipanggil berulang dengan jalur yang sama. */
    fun use(path: VestPath?, cookie: String?) = post {
        val next = if (path != null && path.route == Route.LOCAL && cookie != null) Target(path, cookie) else null
        if (next == null && target == null || next != null && next.same(target)) return@post
        hangUp("aplikasi ditutup")
        target = next
        if (next != null) connect() else unload()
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

    private fun unload() { yolo?.close(); yolo = null; hash = "" }

    private fun later(s: Long = retryS) {
        ws = null
        if (target == null) return
        retry?.cancel(false)
        retry = try { work.schedule(::connect, s, TimeUnit.SECONDS) } catch (_: RejectedExecutionException) { null }
    }

    private fun connect() {
        val t = target ?: return
        if (unfit() != null) return later()
        val request = Request.Builder().url(t.path.baseUrl(vest) + "/ws/assist").header("Cookie", t.cookie).build()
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
                // 4401/4403: belum masuk atau HP pemantau, jadi tunggu sampai sesinya berganti
                mine(webSocket) { if (code == 4401 || code == 4403) ws = null else later() }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = mine(webSocket) { later() }
        })
    }

    private fun hello(s: WebSocket, t: Target, m: JSONObject) {
        conf = m.getDouble("conf").toFloat()
        iou = m.getDouble("iou").toFloat()
        val wanted = m.getString("model")
        require(Regex("[0-9a-f]{64}").matches(wanted) && m.getInt("size") in 1..MAX_MODEL) { "model dari vest tidak benar" }
        if (hash != wanted) {
            unload()
            yolo = Yolo(model(t, wanted), threads)
            hash = wanted
        }
        s.send(JSONObject().put("ready", hash).toString())
    }

    /** Model disimpan di HP dan hanya diunduh lagi bila vest memakai model lain. */
    private fun model(t: Target, wanted: String): ByteArray {
        val file = File(dir, "yolo-$wanted.onnx")
        if (file.isFile) file.readBytes().let { if (sha256(it) == wanted) return it }
        val request = Request.Builder().url(t.path.baseUrl(vest) + "/api/model").header("Cookie", t.cookie).build()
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
        unfit()?.let { hangUp(it); return later() }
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
