package id.guideo.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import id.guideo.core.ChildApi
import id.guideo.core.Mode
import id.guideo.core.RouteKeeper
import id.guideo.core.VestHttp
import id.guideo.core.VestPath
import java.io.IOException
import kotlin.concurrent.thread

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

/** Dialog yang meminta password dashboard, lalu menjalankan `work` ke vest di latar belakang dengan jalur otomatis. */
fun Activity.vestDialog(title: String, message: String, action: String, name: EditText?, cancel: () -> Unit,
                        work: (ChildApi, VestPath, String) -> Unit, done: () -> Unit) {
    val pass = EditText(this).apply {
        hint = "Password dashboard"
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
    }
    val info = TextView(this).apply { setPadding(dp(4), dp(8), dp(4), 0) }
    val box = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(24), dp(8), dp(24), 0)
        name?.let(::addView)
        addView(pass)
        addView(info)
    }
    val dialog = AlertDialog.Builder(this).setTitle(title).setMessage(message).setView(box).setCancelable(false)
        .setPositiveButton(action, null).setNegativeButton("Batal") { _, _ -> cancel() }.show()
    val button = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
    button.setOnClickListener {
        button.isEnabled = false
        info.text = "Menghubungi vest…"
        val typed = pass.text.toString()
        thread(name = "vest") {
            val error = try {
                withVest { api, path -> work(api, path, typed) }
                null
            } catch (e: IOException) {
                e.message ?: "Vest tidak menjawab"
            }
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                if (error == null) { dialog.dismiss(); done() } else { button.isEnabled = true; info.text = error }
            }
        }
    }
}

private fun Context.withVest(work: (ChildApi, VestPath) -> Unit) {
    val prefs = Prefs(this)
    val networks = PhoneNetworks(applicationContext, prefs) {}
    networks.start()
    try {
        val http = VestHttp(prefs.vest)
        val keeper = RouteKeeper(networks, http::probe)
        var state = keeper.check(Mode.AUTO)
        for (i in 1..4) { // Wi-Fi dan seluler baru dilaporkan Android beberapa saat setelah diminta
            if (state.path != null) break
            Thread.sleep(1000)
            state = keeper.check(Mode.AUTO)
        }
        work(ChildApi(prefs.vest, http), state.path ?: throw IOException(state.reason))
    } finally {
        networks.stop()
    }
}
