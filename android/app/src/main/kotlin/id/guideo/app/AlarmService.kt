package id.guideo.app

import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.webkit.CookieManager
import id.guideo.core.Alarm
import id.guideo.core.AlarmClient
import id.guideo.core.AlarmListener
import id.guideo.core.Login
import id.guideo.core.Recording
import id.guideo.core.Route
import id.guideo.core.RouteKeeper
import id.guideo.core.VestHttp
import okhttp3.OkHttpClient
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/** Menerima alarm walau aplikasi ditutup. Jalurnya selalu otomatis, tidak mengikuti tombol di dashboard. */
class AlarmService : Service(), AlarmListener {
    private lateinit var notifier: Notifier
    private lateinit var networks: PhoneNetworks
    private lateinit var keeper: RouteKeeper
    private lateinit var client: AlarmClient
    private lateinit var wakeLock: PowerManager.WakeLock
    private val main = Handler(Looper.getMainLooper())
    private var reason = ""
    private var waiting = false
    private val siren by lazy { Siren(this) }
    private val recordings by lazy { Recordings(this) }
    private val saver = Executors.newSingleThreadExecutor()
    private var call: Alarm? = null             // panggilan darurat yang sedang diketahui (thread utama)
    private var silenced = false
    private var sounding = false
    private var rings = 0                       // dering ke berapa; naik = berdering lagi walau tadi didiamkan
    private val warn = Runnable { notifier.linkLost("$reason. Alarm dari vest tidak akan muncul di HP ini sampai tersambung lagi.") }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        notifier = Notifier(this)
        val n = notifier.service("Menyambung ke vest…")
        if (Build.VERSION.SDK_INT >= 29) startForeground(Notifier.ID_SERVICE, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        else startForeground(Notifier.ID_SERVICE, n)
        // tanpa ini CPU HP tidur dan alarm bisa baru terbaca saat layar dinyalakan
        wakeLock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "guideo:alarm")
        wakeLock.acquire()

        val prefs = Prefs(this)
        val http = VestHttp(prefs.vest)
        networks = PhoneNetworks(this, prefs) { client.kick() }
        keeper = RouteKeeper(networks, http::probe)
        client = AlarmClient(prefs.vest, http, keeper, ::sessionCookie, prefs, this)
        networks.start()
        running = this
        thread(name = "alarm") { client.run() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == SILENCE) silence() else client.kick()
        return START_STICKY
    }

    override fun onDestroy() {
        running = null
        ready = false
        siren.stop()
        saver.shutdown()
        client.stop()
        PhoneYolo.use(this, PhoneYolo.From.SERVICE, null, null)
        thread { networks.stop() } // bisa menunggu pemeriksaan yang sedang berjalan
        main.removeCallbacks(warn)
        wakeLock.release()
        super.onDestroy()
    }

    override fun onAlarm(alarm: Alarm) {
        // panggilan darurat langsung berbunyi, tanpa menunggu kabar berikutnya dari vest
        if (alarm.isCall && !alarm.missed) main.post { ring(alarm) } else notifier.alarm(alarm, quiet = MainActivity.visible)
        if (alarm.isCall && alarm.missed) main.post { if (call == null) call = alarm }
    }

    override fun onHandled(id: String) {
        main.post { if (id == "*" || id == call?.id) { quiet(); call = null } }
        notifier.handled(id)
    }

    // ---------------- sirene panggilan darurat ----------------
    override fun onCall(id: String, ringing: Boolean, ring: Int) {
        main.post {
            if (id == call?.id && ring != rings) silenced = false       // yang menjawab terputus: berdering lagi
            rings = ring
            if (ringing) ring(call?.takeIf { it.id == id } ?: Alarm(id, "", 3, "Panggilan darurat", "Buka GUIDEO untuk menjawab.", false, "panic"))
            else { quiet(); if (id.isEmpty()) call = null }
        }
    }

    private fun ring(a: Alarm) {
        if (a.id != call?.id) silenced = false
        call = a
        if (silenced) return
        sounding = true
        siren.start()
        notifier.ringing(a)
    }

    /** Dijawab, didiamkan, atau selesai: notifikasinya tinggal tanpa suara sampai ditandai aman. */
    private fun quiet() {
        if (!sounding) return
        sounding = false
        siren.stop()
        call?.let { notifier.alarm(it, quiet = true) }
    }

    private fun silence() {
        if (call == null) return
        silenced = true
        quiet()
    }

    override fun onRecording(r: Recording, http: OkHttpClient, baseUrl: String, cookie: String) {
        saver.execute { if (recordings.save(r, http, baseUrl, cookie)) notifier.recording(r.title, r.ts) }
    }

    override fun onYolo(settings: String) = PhoneYolo.settings(this, settings)

    override fun onConnected(route: Route) {
        ready = true
        val path = keeper.state.path
        PhoneYolo.use(this, PhoneYolo.From.SERVICE, path, path?.let { sessionCookie(it.baseUrl(Prefs(this).vest)) }?.let(Login::cookie))
        if (route == Route.LOCAL) networks.releaseCellular()
        main.post {
            waiting = false
            main.removeCallbacks(warn)
            notifier.linkOk()
            notifier.updateService("Alarm siap, lewat " + if (route == Route.LOCAL) "hotspot GUIDEO" else "internet")
        }
    }

    override fun onDisconnected(reason: String, needLogin: Boolean) {
        ready = false
        PhoneYolo.use(this, PhoneYolo.From.SERVICE, null, null)
        main.post {
            this.reason = if (needLogin) "Anda belum masuk. Buka GUIDEO dan masukkan password" else reason
            notifier.updateService(this.reason)
            if (!waiting) {
                waiting = true
                // gangguan singkat tidak perlu mengganggu; sesi habis tidak akan pulih sendiri
                main.postDelayed(warn, if (needLogin) 60_000 else 5 * 60_000)
            }
        }
    }

    companion object {
        const val SILENCE = "id.guideo.SILENCE"
        private var running: AlarmService? = null

        /** Tersambung ke vest, jadi sirenenya berbunyi dari sini. Bila tidak, dashboard yang membunyikannya. */
        @Volatile var ready = false
            private set

        /** Dari dashboard: dijawab atau didiamkan di HP ini, tanpa menunggu kabar dari vest. Panggil di thread utama. */
        fun silence() { running?.silence() }

        /** Cookie login dipakai bersama dengan dashboard di WebView, jadi cukup masuk sekali. */
        fun sessionCookie(baseUrl: String): String? = CookieManager.getInstance().getCookie(baseUrl)
            ?.split(";")?.map { it.trim() }?.firstOrNull { it.startsWith("guardian_session=") }

        fun sync(context: Context) {
            val intent = Intent(context, AlarmService::class.java)
            val prefs = Prefs(context)
            if (prefs.background && !prefs.isChild) context.startForegroundService(intent) else context.stopService(intent)
        }
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) =
        if (Prefs(context).isChild) ChildService.sync(context) else AlarmService.sync(context)
}
