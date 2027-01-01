package id.guideo.core

import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import org.json.JSONObject
import java.io.IOException
import java.io.InterruptedIOException
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** G.711 µ-law, sama dengan guardian/emergency.py. */
object Ulaw {
    private val table = ShortArray(256) { b ->
        val u = b.inv() and 0xFF
        val s = ((((u and 0x0F) shl 3) + 132) shl (u shr 4 and 7)) - 132
        (if (u and 0x80 != 0) -s else s).toShort()
    }

    fun encode(pcm: ShortArray, n: Int = pcm.size) = ByteArray(n) { i ->
        val sign = if (pcm[i] < 0) 0x80 else 0
        val v = minOf(kotlin.math.abs(pcm[i].toInt()), 32635) + 132
        val exp = 24 - v.countLeadingZeroBits()
        (sign or (exp shl 4) or (v shr exp + 3 and 0x0F)).inv().toByte()
    }

    fun decode(data: ByteArray) = ShortArray(data.size) { table[data[it].toInt() and 0xFF] }
}

/** Mikrofon dan speaker HP anak. [mic] tidak boleh memblokir; potongan suara dikirim ke `send` dari thread mana pun. */
interface CallAudio {
    fun mic(send: ((ByteArray) -> Unit)?)
    fun play(ulaw: ByteArray)
    /** Panggilan selesai atau dimatikan: lepaskan mikrofon dan speaker. */
    fun stop()
}

sealed class PanicState {
    data object Sending : PanicState()
    data class Retrying(val reason: String) : PanicState()
    /** Vest sudah menerima. [connected]: suaranya tersambung. [answeredBy] null = belum dijawab. */
    data class Live(val connected: Boolean, val answeredBy: String?) : PanicState()
    data class Failed(val reason: String) : PanicState()
    /** Dimatikan anak; alarm di HP orang tua tetap sampai ditandai aman. */
    data object Off : PanicState()
    /** Selesai di vest. [safe]: ditandai aman oleh orang tua; selain itu tidak ada yang menjawab sampai batas waktunya. */
    data class Ended(val safe: Boolean) : PanicState()

    /** Tombol dalam keadaan menyala. */
    val isOn get() = this is Sending || this is Retrying || this is Live
}

/** Tombol darurat HP anak: dicoba terus sampai vest menerima, lalu suaranya dijaga tersambung sampai dimatikan atau ditandai aman. */
class PanicLine(
    private val api: ChildApi,
    private val keeper: RouteKeeper,
    private val token: String,
    private val send: (VestPath) -> String,
    private val audio: CallAudio,
    private val report: (PanicState) -> Unit,
    private val waitS: List<Long>,
    private val giveUpS: Long,
    /** Panggilan yang sedang berjalan, untuk [resume] setelah aplikasi dimatikan sistem: "" = belum diterima vest, null = tidak ada. */
    private val remember: (String?) -> Unit,
) {
    private sealed class Ev {
        data object On : Ev()
        data class Resume(val id: String) : Ev()
        data object Off : Ev()
        data object Stop : Ev()
        data class Opened(val n: Int) : Ev()
        data class Text(val n: Int, val text: String) : Ev()
        data class Closed(val n: Int, val code: Int) : Ev()
    }

    private val events = LinkedBlockingQueue<Ev>()
    private var worker: Thread? = null
    @Volatile private var session = 0

    fun on() = put(Ev.On)
    /** Lanjutkan panggilan [id] yang sudah diterima vest. */
    fun resume(id: String) = put(Ev.Resume(id))
    fun off() = put(Ev.Off)
    fun stop() = put(Ev.Stop)

    @Synchronized
    private fun put(e: Ev) {
        events.offer(e)
        if (worker == null && (e == Ev.On || e is Ev.Resume)) worker = thread(name = "darurat") { run() }
    }

    private fun run() {
        var next: Ev? = null
        while (true) {
            val e = next ?: events.take()
            next = null
            if (e == Ev.On || e is Ev.Resume) {
                next = try { if (e is Ev.Resume) talk(e.id) else call() } finally { audio.stop() }
                if (next != Ev.Stop) remember(null)
            }
            if (e == Ev.Stop || next == Ev.Stop) return
        }
    }

    /** Satu kali tombol menyala. Hasilnya perintah berikutnya bila datang di tengah jalan. */
    private fun call(): Ev? {
        report(PanicState.Sending)
        remember("")
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(giveUpS)
        var tries = 0
        var id: String
        while (true) {
            val reason = try {
                id = send(path(fresh = tries > 0))
                break
            } catch (e: RevokedException) {
                report(PanicState.Failed(e.message!!))
                return null
            } catch (e: IOException) { text(e) }
            if (System.nanoTime() > end) { report(PanicState.Failed(reason)); return null }
            report(PanicState.Retrying(reason))
            when (command(waitS[minOf(tries++, waitS.size - 1)])) {
                Ev.Off -> return release()      // jawabannya bisa saja hilang padahal vest sudah menerima
                Ev.Stop -> return Ev.Stop
                else -> {}
            }
        }
        remember(id)
        return talk(id)
    }

    private fun talk(id: String): Ev? {
        var answered: String? = null
        var tries = 0
        var known = false           // vest sudah memastikan panggilan ini masih ada
        var pressed = false         // tombol ditekan sebelum itu
        while (true) {
            report(PanicState.Live(false, answered))
            val n = ++session
            val ws = try { api.call(path(fresh = tries > 0), token, id, Socket(n)) } catch (_: IOException) { null }
            try {
                while (ws != null) {
                    when (val e = events.take()) {
                        Ev.Off -> { audio.stop(); report(PanicState.Off); return release() }
                        Ev.Stop -> return Ev.Stop
                        is Ev.Opened -> if (e.n == n) tries = 0
                        is Ev.Text -> if (e.n == n) {
                            val m = JSONObject(e.text)
                            if (m.optBoolean("ended")) {
                                if (pressed && !known) return Ev.On         // yang dilanjutkan sudah selesai: ini darurat baru
                                report(PanicState.Ended(safe = m.optString("why") != "timeout"))
                                return null
                            }
                            known = true
                            if (!m.getBoolean("on")) { report(PanicState.Off); return null }
                            answered = if (m.isNull("answered_by")) null else m.getString("answered_by")
                            audio.mic(if (m.getBoolean("send")) { data ->
                                // jaringan macet: buang, jangan menumpuk suara lama
                                if (session == n && ws.queueSize() < 16_000) ws.send(data.toByteString())
                            } else null)
                            report(PanicState.Live(true, answered))
                        }
                        is Ev.Closed -> if (e.n == n) {
                            if (e.code == 403 || e.code == 401) { report(PanicState.Failed(RevokedException().message!!)); return null }
                            break
                        }
                        Ev.On -> pressed = true
                        is Ev.Resume -> {}
                    }
                }
            } finally {
                session++
                ws?.cancel()
                audio.mic(null)
            }
            report(PanicState.Live(false, answered))
            when (command(waitS[minOf(tries++, waitS.size - 1)])) {
                Ev.Off -> { report(PanicState.Off); return release() }
                Ev.Stop -> return Ev.Stop
                Ev.On -> pressed = true
                else -> {}
            }
        }
    }

    /** Beri tahu vest tombolnya dimatikan. Mikrofon sudah mati di sini, jadi kegagalannya tidak ditampilkan. */
    private fun release(): Ev? {
        remember(null)
        report(PanicState.Off)
        for (i in 0 until 20) {
            try { api.panicOff(path(fresh = i > 0), token); return null } catch (_: RevokedException) { return null } catch (_: IOException) { }
            val e = command(waitS.last())
            if (e == Ev.On || e == Ev.Stop) return e
        }
        return null
    }

    /** Menunggu sambil tetap mendengarkan tombol. */
    private fun command(seconds: Long): Ev? {
        val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
        while (true) {
            val e = events.poll(until - System.nanoTime(), TimeUnit.NANOSECONDS) ?: return null
            if (e == Ev.On || e == Ev.Off || e == Ev.Stop) return e
        }
    }

    /** Percobaan pertama memakai jalur yang sudah ada, tanpa menunggu pemeriksaan. */
    private fun path(fresh: Boolean): VestPath = (if (fresh) null else keeper.state.path)
        ?: keeper.check(Mode.AUTO).let { it.path ?: throw IOException(it.reason) }

    private fun text(e: IOException) = if (e is InterruptedIOException) "Vest tidak menjawab" else e.message ?: "Sambungan terputus"

    private inner class Socket(val n: Int) : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) { events.offer(Ev.Opened(n)) }
        override fun onMessage(webSocket: WebSocket, text: String) { events.offer(Ev.Text(n, text)) }
        override fun onMessage(webSocket: WebSocket, bytes: ByteString) { if (session == n) audio.play(bytes.toByteArray()) }
        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null); events.offer(Ev.Closed(n, code)) }
        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { events.offer(Ev.Closed(n, response?.code ?: 0)) }
    }
}
