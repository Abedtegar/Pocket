package id.guideo.app

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.BitmapFactory
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import id.guideo.core.AssistClient
import id.guideo.core.Frame
import id.guideo.core.VestHttp

/** YOLO untuk vest selama dashboard terbuka di hotspot; berhenti sendiri sebelum HP kehabisan baterai atau kepanasan. */
fun phoneYolo(c: Context, prefs: Prefs, http: VestHttp) =
    AssistClient(prefs.vest, http, c.noBackupFilesDir, ::decode, { unfit(c.applicationContext) })

private fun decode(jpeg: ByteArray): Frame? {
    val b = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: return null
    val pixels = IntArray(b.width * b.height)
    b.getPixels(pixels, 0, b.width, 0, 0, b.width, b.height)
    return Frame(pixels, b.width, b.height).also { b.recycle() }
}

private fun unfit(c: Context): String? {
    val b = c.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return null
    val pct = b.getIntExtra(BatteryManager.EXTRA_LEVEL, 100) * 100 / b.getIntExtra(BatteryManager.EXTRA_SCALE, 100).coerceAtLeast(1)
    return when {
        pct < MIN_BATTERY && b.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) == 0 -> "baterai HP rendah"
        b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) >= HOT_BATTERY -> "HP panas"
        Build.VERSION.SDK_INT >= 29 && c.getSystemService(PowerManager::class.java).currentThermalStatus >= PowerManager.THERMAL_STATUS_MODERATE -> "HP panas"
        else -> null
    }
}

private const val MIN_BATTERY = 20
private const val HOT_BATTERY = 430 // persepuluh °C
