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
import id.guideo.core.Route
import id.guideo.core.RouteKeeper
import id.guideo.core.VestHttp
import kotlin.concurrent.thread

/** Menerima alarm walau aplikasi ditutup. Jalurnya selalu otomatis, tidak mengikuti tombol di dashboard. */
class AlarmService : Service(), AlarmListener {
    private lateinit var notifier: Notifier
    private lateinit var networks: PhoneNetworks
    private lateinit var client: AlarmClient
    private lateinit var wakeLock: PowerManager.WakeLock
    private val main = Handler(Looper.getMainLooper())
    private var reason = ""
    private var waiting = false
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
        client = AlarmClient(prefs.vest, http, RouteKeeper(networks, http::probe), ::sessionCookie, prefs, this)
        networks.start()
        thread(name = "alarm") { client.run() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        client.kick()
        return START_STICKY
    }

    override fun onDestroy() {
        client.stop()
        thread { networks.stop() } // bisa menunggu pemeriksaan yang sedang berjalan
        main.removeCallbacks(warn)
        wakeLock.release()
        super.onDestroy()
    }

    override fun onAlarm(alarm: Alarm) = notifier.alarm(alarm, quiet = MainActivity.visible)
    override fun onHandled(id: String) = notifier.handled(id)

    override fun onConnected(route: Route) {
        if (route == Route.LOCAL) networks.releaseCellular()
        main.post {
            waiting = false
            main.removeCallbacks(warn)
            notifier.linkOk()
            notifier.updateService("Alarm siap, lewat " + if (route == Route.LOCAL) "hotspot GUIDEO" else "internet")
        }
    }

    override fun onDisconnected(reason: String, needLogin: Boolean) {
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
