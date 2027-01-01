package id.guideo.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.bluetooth.BluetoothManager
import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import id.guideo.core.ChildApi
import id.guideo.core.Mode
import id.guideo.core.PanicState
import id.guideo.core.Route
import id.guideo.core.RouteKeeper
import id.guideo.core.VestHttp
import java.io.IOException
import kotlin.concurrent.thread

/** Layar HP anak: keadaan sambungan dan tombol darurat. Dashboard orang tua tidak bisa dibuka dari sini. */
class ChildActivity : Activity() {
    private lateinit var prefs: Prefs
    private lateinit var status: TextView
    private lateinit var detail: TextView
    private lateinit var issueBox: View
    private lateinit var issueText: TextView
    private lateinit var issueButton: Button
    private lateinit var panicButton: TextView
    private lateinit var panicText: TextView
    private val ui = Handler(Looper.getMainLooper())
    private var asked: String? = null
    private var delivered = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        if (!prefs.isChild) return leave()
        buildViews()
    }

    override fun onStart() {
        super.onStart()
        if (!prefs.isChild) return
        ChildService.sync(this)
        ui.post(tick)
    }

    override fun onStop() {
        super.onStop()
        ui.removeCallbacksAndMessages(null)
        holding = false
    }

    private fun leave() {
        startActivity(Intent(this, MainActivity::class.java))
        finish()
    }

    private val tick = object : Runnable {
        override fun run() { render(); ui.postDelayed(this, 1000) }
    }

    private fun render() {
        val s = ChildService.state
        status.text = when {
            s == null -> "Mencari vest…"
            s.revoked -> "HP ini sudah dilepas"
            s.near -> "Di dekat vest"
            s.reason.isNotEmpty() -> "Vest belum terjangkau"
            s.hint -> "Menghubungi vest…"
            else -> "Tidak di dekat vest"
        }
        detail.text = when {
            s == null -> ""
            s.revoked -> "Minta orang tua memasangkannya lagi lewat Pengaturan. Tombol darurat tidak berfungsi sampai dipasangkan."
            s.near -> "Lokasi HP ini dikirim ke orang tua" + (if (s.route == Route.LOCAL) " lewat hotspot GUIDEO." else " lewat internet.")
            s.reason.isNotEmpty() -> s.reason
            else -> "Lokasi HP tidak dikirim. Tombol darurat tetap berfungsi."
        }
        val issue = issue()
        issueBox.visibility = if (issue == null) View.GONE else View.VISIBLE
        issue?.let { (text, label, fix) -> issueText.text = text; issueButton.text = label; issueButton.setOnClickListener { fix() } }
        val p = ChildService.panic
        panicText.text = when (p) {
            null -> "Tahan tombol 2 detik untuk memanggil orang tua."
            PanicState.Sending -> "Mengirim panggilan darurat…"
            is PanicState.Retrying -> "BELUM TERKIRIM: ${p.reason}. Mencoba lagi… Sambil menunggu, telepon atau cari orang dewasa."
            PanicState.Delivered -> "Sudah diterima vest. Orang tua sedang diberi tahu."
            is PanicState.Failed -> "GAGAL: ${p.reason}. Telepon orang tua atau cari orang dewasa di dekatmu."
        }
        panicText.setTextColor(if (p is PanicState.Retrying || p is PanicState.Failed) RED else getColor(R.color.biru))
        if (p == PanicState.Delivered && !delivered) buzz(600)
        delivered = p == PanicState.Delivered
    }

    // ---------------- izin: satu masalah ditampilkan pada satu waktu, yang terpenting dulu ----------------
    private fun issue(): Triple<String, String, () -> Unit>? {
        fun ask(text: String, vararg permission: String) = Triple(text, "Izinkan") { request(*permission) }
        val sdk = Build.VERSION.SDK_INT
        return when {
            !has(Manifest.permission.ACCESS_FINE_LOCATION) -> ask(
                "GUIDEO perlu lokasi tepat HP ini untuk ditunjukkan ke orang tua.",
                Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
            sdk >= 31 && !has(Manifest.permission.BLUETOOTH_SCAN) -> ask(
                "Izin perangkat di sekitar (Bluetooth) dipakai untuk mengenali vest di dekat HP.", Manifest.permission.BLUETOOTH_SCAN)
            sdk >= 29 && !has(Manifest.permission.ACCESS_BACKGROUND_LOCATION) -> ask(
                "Pilih \"Izinkan sepanjang waktu\" supaya lokasi tetap terkirim setelah HP dinyalakan ulang.",
                Manifest.permission.ACCESS_BACKGROUND_LOCATION)
            sdk >= 33 && !has(Manifest.permission.POST_NOTIFICATIONS) -> ask(
                "Izinkan notifikasi supaya hasil panggilan darurat terlihat saat layar lain terbuka.", Manifest.permission.POST_NOTIFICATIONS)
            getSystemService(BluetoothManager::class.java)?.adapter?.isEnabled == false -> Triple(
                "Bluetooth mati, jadi vest hanya dikenali lewat hotspot GUIDEO.", "Buka Bluetooth") {
                startActivity(Intent(Settings.ACTION_BLUETOOTH_SETTINGS)) }
            sdk >= 28 && !getSystemService(LocationManager::class.java).isLocationEnabled -> Triple(
                "Lokasi HP sedang mati.", "Nyalakan") { startActivity(Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS)) }
            !batteryFree() -> Triple("Android bisa menghentikan GUIDEO saat HP lama diam. Izinkan berjalan di latar belakang.", "Izinkan") { openBattery() }
            else -> null
        }
    }

    private fun request(vararg permission: String) {
        asked = permission[0]
        requestPermissions(permission, 1)
    }

    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        val p = asked ?: return
        asked = null
        if (has(p)) ChildService.sync(this) // layanan memakai izin yang baru
        else if (!shouldShowRequestPermissionRationale(p)) openAppDetails() // ditolak permanen: dialognya tidak muncul lagi
        render()
    }

    // ---------------- tombol darurat ----------------
    private var holding = false

    private fun countdown(left: Int) {
        if (!holding) return
        if (left == 0) {
            holding = false
            panicButton.text = "DARURAT"
            buzz(200)
            ChildService.sendPanic(this)
            render()
            return
        }
        panicButton.text = "Tahan… $left"
        ui.postDelayed({ countdown(left - 1) }, 1000)
    }

    private fun buzz(ms: Long) = getSystemService(Vibrator::class.java)
        .vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE))

    // ---------------- tampilan ----------------
    @SuppressLint("ClickableViewAccessibility") // klik biasa menjelaskan cara memakainya
    private fun buildViews() {
        val blue = getColor(R.color.biru)
        fun text(size: Float, color: Int = blue) = TextView(this).apply { textSize = size; gravity = Gravity.CENTER; setTextColor(color) }
        status = text(24f).apply { setTypeface(typeface, android.graphics.Typeface.BOLD) }
        detail = text(15f, Color.DKGRAY)
        issueText = text(14f, Color.BLACK)
        issueButton = Button(this)
        issueBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(16), dp(12), dp(16), dp(8))
            background = GradientDrawable().apply { setColor(0xFFFFE7B8.toInt()); cornerRadius = dp(12).toFloat() }
            addView(issueText)
            addView(issueButton, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        panicButton = text(26f, Color.WHITE).apply {
            text = "DARURAT"
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(RED) }
            contentDescription = "Tombol darurat, tahan dua detik"
            isClickable = true
            setOnClickListener { Toast.makeText(context, "Tahan tombol selama 2 detik", Toast.LENGTH_SHORT).show() }
            setOnTouchListener { v, e ->
                when (e.action) {
                    MotionEvent.ACTION_DOWN -> {
                        v.parent.requestDisallowInterceptTouchEvent(true) // jari sedikit bergeser jangan dianggap menggulir
                        ui.removeCallbacksAndMessages(null); ui.post(tick); holding = true; countdown(2)
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (holding) {
                        holding = false
                        text = "DARURAT"
                        if (e.action == MotionEvent.ACTION_UP) v.performClick()
                    }
                }
                true
            }
            // TalkBack: tidak bisa menahan lewat sentuhan biasa
            setOnLongClickListener { ChildService.sendPanic(context); render(); true }
        }
        panicText = text(16f)
        fun row(top: Int, w: Int = MATCH_PARENT, h: Int = WRAP_CONTENT) = LinearLayout.LayoutParams(w, h).apply { topMargin = dp(top) }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(24), dp(24), dp(24), dp(24))
            addView(text(15f).apply { text = "GUIDEO · HP anak" })
            addView(status, row(20))
            addView(detail, row(8))
            addView(issueBox, row(20))
            addView(panicButton, row(32, dp(200), dp(200)))
            addView(panicText, row(16))
            addView(Button(context).apply { text = "Pengaturan (orang tua)"; setOnClickListener { leaveRole() } }, row(40, WRAP_CONTENT))
        }
        val root = ScrollView(this).apply { setBackgroundColor(getColor(R.color.latar)); isFillViewport = true; addView(box) }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val b = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(root)
    }

    /** Kembali menjadi HP orang tua: butuh password dashboard, diperiksa oleh vest. */
    private fun leaveRole() {
        val pass = EditText(this).apply { hint = "Password dashboard"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
        val box = LinearLayout(this).apply { setPadding(dp(24), dp(8), dp(24), 0); addView(pass, MATCH_PARENT, WRAP_CONTENT) }
        val dialog = AlertDialog.Builder(this).setTitle("Jadikan HP orang tua")
            .setMessage("HP ini berhenti mengirim lokasi dan tombol daruratnya hilang. Vest harus menyala dan terjangkau.")
            .setView(box).setPositiveButton("Lepas", null).setNegativeButton("Batal", null).show()
        val button = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
        button.setOnClickListener {
            button.isEnabled = false
            val typed = pass.text.toString()
            withVest(this) { api, path ->
                api.unpair(path, prefs.childToken, typed)
                prefs.childToken = ""
            }.then({ error -> button.isEnabled = true; pass.error = error }) {
                dialog.dismiss()
                ChildService.panic = null
                ChildService.sync(this)
                leave()
            }
        }
    }

    companion object {
        private const val RED = 0xFFC92D2D.toInt()

        /** Menjalankan satu permintaan ke vest di latar belakang, dengan jalur otomatis dan pengaturan terbaru. */
        fun withVest(activity: Activity, work: (ChildApi, id.guideo.core.VestPath) -> Unit) = Job(activity, work)
    }

    class Job(private val activity: Activity, private val work: (ChildApi, id.guideo.core.VestPath) -> Unit) {
        fun then(failed: (String) -> Unit, done: () -> Unit) {
            val prefs = Prefs(activity)
            thread(name = "vest") {
                val networks = PhoneNetworks(activity.applicationContext, prefs) {}
                networks.start()
                val error = try {
                    Thread.sleep(300) // daftar Wi-Fi datang lewat callback
                    val http = VestHttp(prefs.vest)
                    val state = RouteKeeper(networks, http::probe).check(Mode.AUTO)
                    work(ChildApi(prefs.vest, http), state.path ?: throw IOException(state.reason))
                    null
                } catch (e: IOException) {
                    e.message ?: "Vest tidak menjawab"
                } finally {
                    networks.stop()
                }
                activity.runOnUiThread { if (!activity.isDestroyed) { if (error == null) done() else failed(error) } }
            }
        }
    }
}
