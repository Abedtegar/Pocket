package id.guideo.app

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.PowerManager
import android.provider.Settings

/** Hal kecil yang dipakai layar orang tua dan layar anak. */
fun Context.dp(v: Int) = (v * resources.displayMetrics.density).toInt()

fun Context.has(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

fun Context.batteryFree() = getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

fun Activity.openAppDetails() =
    startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))

@SuppressLint("BatteryLife") // alarm keselamatan; aplikasi tidak lewat Play Store
fun Activity.openBattery() {
    try {
        startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName")))
    } catch (_: ActivityNotFoundException) {
        openAppDetails()
    }
}
