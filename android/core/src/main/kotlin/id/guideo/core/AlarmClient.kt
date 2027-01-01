package id.guideo.core

import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

data class Alarm(val id: String, val ts: String, val severity: Int, val title: String, val body: String, val missed: Boolean,
                 val event: String = "") {
    /** Membuka panggilan suara di vest. HARUS sama dengan TYPES di sbc/guardian/emergency.py. */
    val isCall get() = event in setOf("panic", "help_call", "distress")
}

/** Rekaman darurat yang tidak dijawab siapa pun; [url] relatif terhadap alamat vest. */
data class Recording(val id: String, val ts: String, val title: String, val url: String)

/** Ingatan antar-restart: alarm terakhir yang diterima, supaya yang terlewat diminta ulang dan tidak ada yang ganda. */
interface AlarmStore {
    /** Nomor urut kejadian terakhir di vest (`seq`), -1 = belum pernah tersambung. Bukan jam, karena jam vest bisa mundur. */
    var lastSeq: Long
    var seenIds: List<String>
}

interface AlarmListener {
    fun onAlarm(alarm: Alarm)
    /** Alarm ditangani (di HP ini atau HP lain); "*" = semua. */
    fun onHandled(id: String)
    /** Panggilan darurat [id] sedang berdering, atau sudah tidak (dijawab, selesai; id kosong = tidak ada). [ring] naik setiap berdering lagi. */
    fun onCall(id: String, ringing: Boolean, ring: Int) {}
    /** Dikirim ulang setiap tersambung; yang sudah tersimpan dilewati. [http] sudah memakai jalur yang sedang hidup. */
    fun onRecording(r: Recording, http: OkHttpClient, baseUrl: String, cookie: String) {}
    /** Pengaturan bantuan YOLO untuk HP ini (JSON, [AssistSettings]). */
    fun onYolo(settings: String) {}
    fun onConnected(route: Route)
    /** [needLogin]: sesi habis atau belum pernah masuk, jadi alarm tidak akan datang sampai pengguna masuk lagi. */
    fun onDisconnected(reason: String, needLogin: Boolean)
}

/** Menjaga satu sambungan /ws/alarm, selalu dengan jalur AUTO. [run] memblokir; jalankan di thread sendiri. */
class AlarmClient(
    private val vest: Vest,
    private val http: VestHttp,
    private val keeper: RouteKeeper,
    private val cookie: (baseUrl: String) -> String?,
    private val store: AlarmStore,
    private val listener: AlarmListener,
    private val backoffS: List<Long> = listOf(2, 5, 10, 30, 60),
) {
    private sealed class Ev {
        data object Kick : Ev()
        data object Stop : Ev()
        data class Opened(val id: Int) : Ev()
        data class Message(val id: Int, val text: String) : Ev()
        data class Closed(val id: Int, val reason: String, val needLogin: Boolean) : Ev()
    }

    private val events = LinkedBlockingQueue<Ev>()
    private var lastSession = 0

    /** Jaringan berubah atau pengguna baru masuk: periksa sekarang, jangan menunggu jeda. */
    fun kick() { events.offer(Ev.Kick) }
    fun stop() { events.offer(Ev.Stop) }

    fun run() {
        var tries = 0
        while (true) {
            val (wait, stop, wasConnected) = connectOnce()
            if (stop) return
            if (wasConnected) tries = 0
            if (!wait) continue
            val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(backoffS[tries])
            tries = minOf(tries + 1, backoffS.size - 1)
            while (true) {
                when (events.poll(until - System.nanoTime(), TimeUnit.NANOSECONDS)) {
                    null -> break
                    Ev.Stop -> return
                    Ev.Kick -> { tries = 0; break }
                    else -> {}
                }
            }
        }
    }

    private data class End(val wait: Boolean, val stop: Boolean = false, val wasConnected: Boolean = false)

    private fun connectOnce(): End {
        val st = keeper.check(Mode.AUTO)
        val path = st.path ?: return End(true).also { listener.onDisconnected(st.reason, false) }
        val base = path.baseUrl(vest)
        val auth = cookie(base) ?: return End(true).also { listener.onDisconnected("Belum masuk", true) }
        val url = "$base/ws/alarm".toHttpUrl().newBuilder().addQueryParameter("after", store.lastSeq.toString()).build()
        val id = ++lastSession
        val ws = http.client(path).newBuilder()
            .connectTimeout(8, TimeUnit.SECONDS)
            // sambungan mati tanpa kabar ketahuan dari sini
            .pingInterval(if (path.route == Route.LOCAL) 15 else 45, TimeUnit.SECONDS)
            .build()
            .newWebSocket(Request.Builder().url(url).header("Cookie", auth).build(), Socket(id))
        var connected = false
        try {
            while (true) {
                when (val e = events.take()) {
                    Ev.Stop -> return End(false, stop = true)
                    Ev.Kick -> if (keeper.check(Mode.AUTO).path?.key != path.key) {
                        // pindah ke hotspot atau sebaliknya; yang terlewat di sela-selanya diminta ulang lewat `after`
                        return End(false, wasConnected = connected)
                    }
                    is Ev.Opened -> if (e.id == id) { connected = true; listener.onConnected(path.route) }
                    is Ev.Message -> if (e.id == id) {
                        val m = JSONObject(e.text)
                        if (m.optString("type") == "recording") listener.onRecording(Recording(m.getString("id"), m.getString("ts"),
                            m.getString("title"), m.getString("url")), http.client(path), base, auth)
                        else handle(m)
                    }
                    is Ev.Closed -> if (e.id == id) {
                        listener.onDisconnected(e.reason, e.needLogin)
                        return End(true, wasConnected = connected)
                    }
                }
            }
        } finally {
            ws.cancel()
        }
    }

    private fun handle(m: JSONObject) {
        when (m.optString("type")) {
            "hello" -> m.getLong("seq").let {
                if (store.lastSeq < 0) store.lastSeq = it           // pertama kali: mulai dari sekarang, bukan dari seluruh riwayat
                else if (it < store.lastSeq) store.lastSeq = 0      // database vest dibuat baru: vest mengirim semua yang ada di sana
            }
            "yolo" -> listener.onYolo(m.apply { remove("type") }.toString())
            "ack" -> listener.onHandled(m.optString("id"))
            "call" -> listener.onCall(m.optString("id"), m.optString("phase") == "ringing", m.optInt("ring"))
            "alarm" -> {
                val a = Alarm(m.getString("id"), m.getString("ts"), m.optInt("severity"), m.getString("title"),
                    m.optString("body"), m.optBoolean("missed"), m.optString("event"))
                if (a.id !in store.seenIds) {
                    listener.onAlarm(a) // tampilkan dulu, baru dicatat: lebih baik ganda daripada hilang
                    store.seenIds = (store.seenIds + a.id).takeLast(50)
                }
                store.lastSeq = maxOf(store.lastSeq, m.getLong("seq"))
            }
        }
    }

    private inner class Socket(val id: Int) : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) { events.offer(Ev.Opened(id)) }
        override fun onMessage(webSocket: WebSocket, text: String) { events.offer(Ev.Message(id, text)) }
        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(1000, null)
            events.offer(Ev.Closed(id, "Sambungan ditutup vest", code == 4401))
        }
        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            // server menolak sebelum upgrade (belum masuk / sesi habis) terlihat sebagai HTTP 401/403
            val login = response?.code == 401 || response?.code == 403
            events.offer(Ev.Closed(id, if (login) "Sesi habis" else "Sambungan terputus", login))
        }
    }
}
