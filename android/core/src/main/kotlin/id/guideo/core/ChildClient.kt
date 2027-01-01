package id.guideo.core

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.cos
import kotlin.math.hypot

/** Kode "vest ada di dekat sini" yang dipancarkan vest. HARUS sama dengan sbc/guardian/sensors/beacon.py. */
object Beacon {
    const val COMPANY = 0xFFFF
    const val MAGIC = "GUIDEO"

    /** Isi data pabrikan -> kode dalam hex, atau null bila bukan dari vest. */
    fun code(data: ByteArray?): String? {
        val magic = MAGIC.toByteArray()
        if (data == null || data.size != magic.size + 8 || !data.copyOf(magic.size).contentEquals(magic)) return null
        return data.drop(magic.size).joinToString("") { "%02x".format(it) }
    }
}

data class Fix(val lat: Double, val lon: Double, val accM: Double?, val ageS: Double)

/** HP sudah dilepas oleh orang tua, atau vest memakai pasangan baru. */
class RevokedException : IOException("HP ini sudah dilepas dari vest")
class WrongPasswordException : IOException("Password salah")

/** Pintu HP anak di vest (sbc/guardian/api/child.py). Memblokir; panggil dari thread latar belakang. */
class ChildApi(private val vest: Vest, private val http: VestHttp) {
    /** [phone]: nomor orang tua untuk tombol telepon. [yolo]: pengaturan bantuan YOLO (JSON, [AssistSettings]). */
    data class Reply(val near: Boolean, val moveS: Double, val idleS: Double, val phone: String, val yolo: String)
    data class Paired(val token: String, val phone: String)

    /** [password]: password dashboard atau kode undangan HP anak. [phone] kosong = nomor yang sudah ada di vest. */
    fun pair(path: VestPath, password: String, name: String, phone: String = ""): Paired =
        post(path, "/api/child/pair", null, JSONObject().put("password", password).put("name", name).put("phone", phone))
            .let { Paired(it.getString("token"), it.optString("phone")) }

    /** Setelah dilepas orang tua, tidak ada lagi yang perlu dilepas dari sini. */
    fun unpair(path: VestPath, token: String, password: String) {
        try { post(path, "/api/child/unpair", token, JSONObject().put("password", password)) } catch (_: RevokedException) { }
    }

    fun location(path: VestPath, token: String, fix: Fix?, code: String?, battery: Int?): Reply {
        val r = post(path, "/api/child/location", token, body(fix, code, battery))
        return Reply(r.getBoolean("near"), r.optDouble("move_s", 10.0), r.optDouble("idle_s", 20.0), r.optString("phone"), r.optJSONObject("yolo")?.toString().orEmpty())
    }

    /** Hasilnya id kejadian; menekan lagi sebelum ditandai aman = kejadian yang sama. */
    fun panic(path: VestPath, token: String, fix: Fix?, code: String?, battery: Int?): String =
        post(path, "/api/child/panic", token, body(fix, code, battery)).getString("id")

    fun panicOff(path: VestPath, token: String) { post(path, "/api/child/panic/off", token, JSONObject()) }

    /** Suara panggilan darurat (sbc/guardian/api/call.py): biner = µ-law 16 kHz, teks = keadaan. */
    fun call(path: VestPath, token: String, id: String, listener: WebSocketListener): WebSocket =
        http.client(path).newBuilder().connectTimeout(8, TimeUnit.SECONDS).pingInterval(5, TimeUnit.SECONDS).build()
            .newWebSocket(Request.Builder().url("${path.baseUrl(vest)}/ws/child/call?id=$id").header("Authorization", "Bearer $token").build(), listener)

    private fun body(fix: Fix?, code: String?, battery: Int?) = JSONObject().apply {
        if (fix != null) { put("lat", fix.lat); put("lon", fix.lon); put("acc_m", fix.accM); put("age_s", fix.ageS) }
        put("code", code)
        put("battery", battery)
    }

    private fun post(path: VestPath, url: String, token: String?, body: JSONObject): JSONObject {
        val request = Request.Builder().url(path.baseUrl(vest) + url).post(body.toString().toRequestBody(JSON))
        if (token != null) request.header("Authorization", "Bearer $token")
        val client = http.client(path).newBuilder().connectTimeout(5, TimeUnit.SECONDS).callTimeout(10, TimeUnit.SECONDS).build()
        client.newCall(request.build()).execute().use { r ->
            val text = r.body?.string().orEmpty()
            return when {
                r.isSuccessful -> JSONObject(text)
                r.code == 401 && token != null -> throw RevokedException()
                r.code == 403 -> throw WrongPasswordException()
                r.code == 400 -> throw IOException(JSONObject(text).optString("detail"))
                r.code == 404 -> throw IOException("Program di vest belum mendukung HP anak, perbarui dulu")
                else -> throw IOException("Vest menjawab galat ${r.code}")
            }
        }
    }

    private companion object { val JSON = "application/json".toMediaType() }
}

interface ChildSource {
    fun fix(): Fix?
    fun battery(): Int?
}

/** [hint]: HP mendengar vest atau ada di hotspotnya. [near]: vest sudah menerimanya. [okAt]: nanoTime laporan terakhir. */
data class ChildState(val hint: Boolean, val near: Boolean, val route: Route?, val okAt: Long?, val reason: String,
                      val revoked: Boolean = false)

interface ChildListener {
    /** Nyalakan atau matikan pencarian lokasi; jauh dari vest, lokasi anak tidak diperlukan. */
    fun onNearHint(near: Boolean)
    fun onState(state: ChildState)
    fun onPanic(state: PanicState)
    /** Simpan untuk [PanicLine.resume]; lihat `remember` di sana. */
    fun onPanicId(id: String?) {}
    /** Nomor orang tua dari vest; dipakai saat vest tidak terjangkau. */
    fun onPhone(number: String) {}
    /** Jalur ke vest setelah setiap laporan (null = putus), dan pengaturan bantuan YOLO untuk HP ini. */
    fun onYolo(path: VestPath?, settings: String) {}
}

/** Mengirim lokasi HP anak selama dekat vest. Tombol daruratnya di [panic]. [run] memblokir. */
class ChildClient(
    private val api: ChildApi,
    private val keeper: RouteKeeper,
    private val token: String,
    private val source: ChildSource,
    private val listener: ChildListener,
    audio: CallAudio,
    private val farEveryS: Double = 120.0,
    private val settleS: Double = 5.0,
    private val heardS: Double = 45.0,
    panicWaitS: List<Long> = listOf(1, 2, 3, 5),
    panicGiveUpS: Long = 600,
) {
    private val events = LinkedBlockingQueue<Boolean>()     // true = jaringan berubah, periksa jalur lagi
    val panic = PanicLine(api, keeper, token, { path -> api.panic(path, token, source.fix(), freshCode(), source.battery()) },
        audio, listener::onPanic, panicWaitS, panicGiveUpS, listener::onPanicId)
    @Volatile private var stopped = false
    @Volatile private var code: Pair<String, Long>? = null
    private var hint: Boolean? = null
    private var recheck = true
    private var lastSent: Fix? = null
    private var nearReports = 0
    private var okAt: Long? = null

    fun kick() { events.offer(true) }
    fun stop() { stopped = true; events.offer(false); panic.stop() }

    /** Dari pemindai BLE, sering kali beberapa kali per detik. */
    fun heard(newCode: String) {
        val wasFar = freshCode() == null
        code = newCode to System.nanoTime()
        if (wasFar) events.offer(false)     // baru mendekat: jangan menunggu laporan berikutnya
    }

    private fun freshCode() = code?.takeIf { System.nanoTime() - it.second < heardS * 1e9 }?.first

    fun run() {
        var failures = 0
        while (!stopped) {
            val waitS = try {
                report().also { failures = 0 }
            } catch (e: RevokedException) {
                setHint(false)
                listener.onYolo(null, "")
                listener.onState(ChildState(hint = false, near = false, route = null, okAt = okAt, reason = e.message!!, revoked = true))
                return
            } catch (e: IOException) {
                recheck = true
                listener.onYolo(null, "")
                setHint(freshCode() != null)
                listener.onState(ChildState(hint!!, false, null, okAt, e.message ?: "Sambungan terputus"))
                minOf(settleS * (1 shl minOf(failures++, 3)), 30.0)
            }
            if (events.poll((waitS * 1000).toLong(), TimeUnit.MILLISECONDS) == true) recheck = true
        }
    }

    private fun setHint(now: Boolean) {
        if (hint == now) return
        hint = now
        nearReports = 0
        listener.onNearHint(now)
    }

    /** Satu laporan; hasilnya jeda sampai laporan berikutnya. */
    private fun report(): Double {
        val state = if (recheck || keeper.state.path == null) keeper.check(Mode.AUTO) else keeper.state
        val path = state.path ?: throw IOException(state.reason)
        recheck = false
        val heard = freshCode()
        setHint(heard != null || path.route == Route.LOCAL)
        val fix = if (hint!!) source.fix() else null        // jauh: vest hanya diberi tahu bahwa HP ini masih hidup
        val reply = try {
            api.location(path, token, fix, heard, source.battery())
        } catch (e: RevokedException) { throw e } catch (e: IOException) {
            throw IOException(if (e is java.io.InterruptedIOException) "Vest tidak menjawab" else e.message ?: "Sambungan terputus")
        }
        okAt = System.nanoTime()
        listener.onPhone(reply.phone)
        listener.onYolo(path, reply.yolo)
        listener.onState(ChildState(hint!!, reply.near, path.route, okAt, ""))
        if (!hint!!) return farEveryS
        nearReports++
        val moved = fix != null && lastSent?.let { metres(it, fix) > maxOf(15.0, fix.accM ?: 0.0) } ?: true
        if (fix != null) lastSent = fix
        // vest baru memakai lokasi HP setelah dua laporan berturut-turut
        return if (fix == null || nearReports < 3) settleS else if (moved) reply.moveS else reply.idleS
    }

    private fun metres(a: Fix, b: Fix) =
        hypot(a.lat - b.lat, (a.lon - b.lon) * cos(Math.toRadians(a.lat))) * 111_320
}
