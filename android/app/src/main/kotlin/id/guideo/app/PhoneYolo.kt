package id.guideo.app

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.BitmapFactory
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import id.guideo.core.AssistClient
import id.guideo.core.AssistSettings
import id.guideo.core.AssistSettings.When
import id.guideo.core.Frame
import id.guideo.core.Login
import id.guideo.core.Route
import id.guideo.core.Vest
import id.guideo.core.VestHttp
import id.guideo.core.VestPath

/** YOLO untuk vest selama HP di hotspot. Satu untuk seluruh aplikasi: jalurnya dari dashboard, atau dari layanan saat layar mati. */
object PhoneYolo {
    enum class From { SCREEN, SERVICE }

    /** Dashboard atau layar HP anak sedang terbuka. */
    @Volatile var open = false
    private val ways = sortedMapOf<From, Pair<VestPath, Login>>()     // SCREEN didahulukan
    private var client: Pair<Vest, AssistClient>? = null

    /** null = jalur ini tidak ada lagi. Dipanggil berkala, dan setiap kali keadaan HP berubah. */
    @Synchronized
    fun use(c: Context, from: From, path: VestPath?, login: Login?) {
        if (path?.route == Route.LOCAL && login != null) ways[from] = path to login else ways.remove(from)
        val (way, auth) = ways.values.firstOrNull() ?: run { client?.second?.use(null, null); return }
        client(c.applicationContext).use(way, auth)
    }

    @Synchronized
    fun settings(c: Context, json: String) = client(c.applicationContext).settings(json)

    private fun client(c: Context): AssistClient {
        val prefs = Prefs(c)
        client?.let { (vest, known) -> if (vest == prefs.vest) return known else known.close() }
        return AssistClient(prefs.vest, VestHttp(prefs.vest), c.noBackupFilesDir, prefs, ::decode, { open }, { unfit(c, it) })
            .also { client = prefs.vest to it }
    }

    private fun decode(jpeg: ByteArray): Frame? {
        val b = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: return null
        val pixels = IntArray(b.width * b.height)
        b.getPixels(pixels, 0, b.width, 0, 0, b.width, b.height)
        return Frame(pixels, b.width, b.height).also { b.recycle() }
    }

    /** Sebabnya tampil di menu Perangkat. */
    private fun unfit(c: Context, s: AssistSettings): String? {
        val b = c.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return null
        val pct = b.getIntExtra(BatteryManager.EXTRA_LEVEL, 100) * 100 / b.getIntExtra(BatteryManager.EXTRA_SCALE, 100).coerceAtLeast(1)
        val charging = b.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0
        val celsius = b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) / 10
        return when {
            !s.on -> "dimatikan di pengaturan"
            ChildService.panic?.isOn == true -> "sedang panggilan darurat"
            s.whenTo == When.OPEN && !open -> "aplikasi ditutup"
            s.whenTo == When.CHARGING && !charging -> "HP tidak sedang dicas"
            pct < s.battery && !charging -> "baterai HP $pct%, batasnya ${s.battery}%"
            celsius >= s.heat -> "HP panas, baterainya $celsius °C"
            Build.VERSION.SDK_INT >= 29 && c.getSystemService(PowerManager::class.java).currentThermalStatus >= PowerManager.THERMAL_STATUS_MODERATE -> "HP panas"
            else -> null
        }
    }
}
