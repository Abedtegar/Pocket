package id.guideo.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.app.NotificationManager
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.widget.EditText
import android.widget.Button
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.ScrollView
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

fun Context.field(hint: String, value: String, type: Int) = EditText(this).apply {
    this.hint = hint; setText(value); inputType = type; isSingleLine = true
}

/** Dialog yang meminta password, lalu menjalankan `work` ke vest di latar belakang dengan jalur otomatis. */
fun Activity.vestDialog(title: String, message: String, action: String, passwordHint: String, fields: List<EditText>,
                        work: (ChildApi, VestPath, String) -> Unit, done: () -> Unit) {
    val pass = EditText(this).apply {
        hint = passwordHint
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
    }
    val info = TextView(this).apply { setPadding(dp(4), dp(8), dp(4), 0) }
    val box = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(24), dp(8), dp(24), 0)
        addView(pass)
        fields.forEach(::addView)
        addView(info)
    }
    val dialog = AlertDialog.Builder(this).setTitle(title).setMessage(message).setView(box).setCancelable(false)
        .setPositiveButton(action, null).setNegativeButton("Batal", null).show()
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

/** Alamat vest dan izin HP ini. Dipakai kedua peran; `done` dipanggil setelah disimpan. */
fun Activity.appSettings(done: () -> Unit) {
    val prefs = Prefs(this)
    fun title(t: String) = TextView(this).apply { text = t; setPadding(0, dp(12), 0, 0) }
    val host = field("nama.tailnet.ts.net", prefs.host, InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
    val ip = field("kosong = otomatis", prefs.manualIp, InputType.TYPE_CLASS_PHONE)
    val http = CheckBox(this).apply {
        text = "Izinkan HTTP tanpa enkripsi (hanya uji coba). Password bisa terbaca orang lain di Wi-Fi yang sama, dan bicara langsung tidak jalan."
        isChecked = prefs.allowHttp
    }
    val bg = CheckBox(this).apply { text = "Terima alarm saat aplikasi ditutup"; isChecked = prefs.background }
    val battery = Button(this).apply {
        text = if (batteryFree()) "Izin baterai: sudah" else "Izinkan latar belakang (baterai)"
        isEnabled = !batteryFree()
        setOnClickListener { openBattery() }
    }
    val views = mutableListOf(title("Nama vest"), host, title("IP vest di jaringan lokal"), ip, http)
    if (!prefs.isChild) views += bg
    views += battery
    if (!prefs.isChild) {
        if (Build.VERSION.SDK_INT >= 34 && !getSystemService(NotificationManager::class.java).canUseFullScreenIntent()) views += Button(this).apply {
            text = "Izinkan panggilan darurat di layar kunci"
            setOnClickListener { startActivity(Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:$packageName"))) }
        }
        views += Button(this).apply { text = "Coba sirene di HP ini (3 detik)"; setOnClickListener { Siren(context).test() } }
    }
    views += title("Versi ${BuildConfig.VERSION_NAME}")
    val box = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(24), dp(8), dp(24), 0)
        views.forEach(::addView)
    }
    val dialog = AlertDialog.Builder(this).setTitle("Pengaturan aplikasi").setView(ScrollView(this).apply { addView(box) })
        .setPositiveButton("Simpan", null).setNegativeButton("Batal", null).show()
    dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
        val h = host.text.toString().trim().lowercase().removePrefix("https://").trimEnd('/')
        val a = ip.text.toString().trim()
        when {
            !Prefs.HOST.matches(h) -> host.error = "Nama tidak benar"
            a.isNotEmpty() && !Prefs.IP.matches(a) -> ip.error = "Contoh: 192.168.60.1"
            else -> {
                prefs.host = h; prefs.manualIp = a; prefs.allowHttp = http.isChecked; prefs.background = bg.isChecked
                dialog.dismiss()
                done()
            }
        }
    }
}
