package id.guideo.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.bluetooth.BluetoothManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.location.LocationManager
import android.net.Uri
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
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import id.guideo.core.PanicState
import id.guideo.core.Route

/** Layar HP anak: keadaan sambungan dan tombol darurat (tahan untuk menyalakan, tahan lagi untuk mematikan). Dashboard tidak bisa dibuka dari sini. */
class ChildActivity : Activity() {
    private lateinit var prefs: Prefs
    private lateinit var status: TextView
    private lateinit var detail: TextView
    private lateinit var issueBox: View
    private lateinit var issueText: TextView
    private lateinit var issueButton: Button
    private lateinit var panicButton: TextView
    private lateinit var panicText: TextView
    private lateinit var pairButton: Button
    private lateinit var phoneButton: Button
    private lateinit var dot: View
    private lateinit var drawer: View
    private val ui = Handler(Looper.getMainLooper())
    private var asked: String? = null
    private var wasOn = false
    private var answered: String? = null
    private val paired get() = prefs.childToken.isNotEmpty()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        if (!prefs.isChild) return leave()
        buildViews()
    }

    override fun onStart() {
        super.onStart()
        if (!prefs.isChild) return
        PhoneYolo.open = true
        ChildService.sync(this)
        ui.post(tick)
    }

    override fun onStop() {
        super.onStop()
        ui.removeCallbacksAndMessages(null)
        holding = false
        PhoneYolo.open = false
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
        val connected = paired && s != null && !s.revoked && s.reason.isEmpty()
        (dot.background as GradientDrawable).setColor(if (connected) GREEN else RED)
        dot.contentDescription = if (connected) "Tersambung ke vest" else "Belum tersambung ke vest"
        status.text = when {
            !paired -> "Belum dipasangkan"
            s == null -> "Mencari vest…"
            s.revoked -> "HP ini sudah dilepas"
            s.near -> "Di dekat vest"
            s.reason.isNotEmpty() -> "Vest belum terjangkau"
            s.hint -> "Menghubungi vest…"
            else -> "Tidak di dekat vest"
        }
        detail.text = when {
            !paired -> "Tombol darurat berfungsi setelah HP ini dipasangkan ke vest."
            s == null -> ""
            s.revoked -> "Minta orang tua memasangkannya lagi. Sampai itu dilakukan, panggilan darurat dari HP ini tidak berfungsi."
            s.near && !has(Manifest.permission.ACCESS_FINE_LOCATION) -> "Lokasi belum bisa dikirim, izinnya belum ada."
            s.near -> "Lokasi HP ini dikirim ke orang tua" + (if (s.route == Route.LOCAL) " lewat hotspot GUIDEO." else " lewat internet.")
            s.reason.isNotEmpty() -> "Titik merah di atas menjelaskan sebabnya."
            else -> "Lokasi HP tidak dikirim. Tombol darurat tetap berfungsi."
        }
        val usable = paired && s?.revoked != true
        pairButton.visibility = if (usable) View.GONE else View.VISIBLE
        val issue = if (usable) issue() else null
        issueBox.visibility = if (issue == null) View.GONE else View.VISIBLE
        issue?.let { (text, label, fix) -> issueText.text = text; issueButton.text = label; issueButton.setOnClickListener { fix() } }

        val p = if (usable) ChildService.panic else null
        val on = p?.isOn == true
        panicButton.isEnabled = usable
        (panicButton.background as GradientDrawable).run {
            setColor(if (!usable) GREY else if (on) Color.WHITE else RED)
            setStroke(dp(8), if (usable) RED else GREY)
        }
        panicButton.setTextColor(if (on) RED else Color.WHITE)
        if (!holding) panicButton.text = if (on) "MATIKAN" else "DARURAT"
        panicButton.contentDescription = if (on) "Matikan darurat, tahan dua detik" else "Tombol darurat, tahan dua detik"
        panicText.text = when (p) {
            null -> if (usable) "Tahan tombol 2 detik untuk memanggil orang tua." else "Belum dipasangkan"
            PanicState.Sending -> "Mengirim panggilan darurat…"
            is PanicState.Retrying -> "BELUM TERKIRIM, mencoba lagi… Telepon orang tua atau cari orang dewasa di dekatmu."
            is PanicState.Live -> when {
                !p.connected -> "Orang tua sudah diberi tahu. Suara sedang disambungkan…"
                ChildService.muted -> "Orang tua sudah diberi tahu. Mikrofon sedang dinyalakan…"
                p.answeredBy != null -> "${p.answeredBy} mendengarmu. Bicara saja."
                else -> "Orang tua sedang dipanggil. Suaramu direkam."
            } + "\nTahan tombol 2 detik untuk mematikan."
            is PanicState.Failed -> "GAGAL TERKIRIM. Telepon orang tua atau cari orang dewasa di dekatmu."
            PanicState.Off -> "Darurat dimatikan. Orang tua tetap diberi tahu."
            is PanicState.Ended -> if (p.safe) "Orang tua sudah menandai kejadian ini aman."
                else "TIDAK ADA YANG MENJAWAB dan panggilannya sudah berhenti. Telepon orang tua, cari orang dewasa, atau tahan tombol lagi."
        }
        val trouble = p is PanicState.Retrying || p is PanicState.Failed || (p is PanicState.Ended && !p.safe)
        panicText.setTextColor(if (trouble) RED else getColor(R.color.biru))
        phoneButton.visibility = if (paired && prefs.parentPhone.isNotEmpty() && (trouble || !connected)) View.VISIBLE else View.GONE
        if (p is PanicState.Live && (!wasOn || p.answeredBy != answered)) buzz(600)     // diterima vest, lalu dijawab
        wasOn = p is PanicState.Live
        answered = (p as? PanicState.Live)?.answeredBy
        if (on) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    // ---------------- izin: satu masalah ditampilkan pada satu waktu, yang terpenting dulu ----------------
    private fun issue(): Triple<String, String, () -> Unit>? {
        fun ask(text: String, vararg permission: String) = Triple(text, "Izinkan") { request(*permission) }
        val sdk = Build.VERSION.SDK_INT
        return when {
            !has(Manifest.permission.ACCESS_FINE_LOCATION) -> ask(
                "GUIDEO perlu lokasi tepat HP ini untuk ditunjukkan ke orang tua.",
                Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
            !has(Manifest.permission.RECORD_AUDIO) -> ask(
                "GUIDEO perlu mikrofon supaya orang tua bisa mendengarmu saat tombol darurat dinyalakan. Di luar itu mikrofon tidak dipakai.",
                Manifest.permission.RECORD_AUDIO)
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
            buzz(200)
            toggle()
            return
        }
        panicButton.text = "Tahan… $left"
        ui.postDelayed({ countdown(left - 1) }, 1000)
    }

    private fun toggle() {
        if (!panicButton.isEnabled) return
        ChildService.setPanic(this, on = ChildService.panic?.isOn != true)
        render()
    }

    private fun callParent() {
        try { startActivity(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", prefs.parentPhone, null))) }
        catch (_: ActivityNotFoundException) { Toast.makeText(this, "HP ini tidak bisa menelepon", Toast.LENGTH_LONG).show() }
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
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL }
            isClickable = true
            setOnClickListener { Toast.makeText(context, "Tahan tombol selama 2 detik", Toast.LENGTH_SHORT).show() }
            setOnTouchListener { v, e ->
                if (v.isEnabled) when (e.action) {
                    MotionEvent.ACTION_DOWN -> {
                        v.parent.requestDisallowInterceptTouchEvent(true) // jari sedikit bergeser jangan dianggap menggulir
                        ui.removeCallbacksAndMessages(null); ui.post(tick); holding = true; countdown(2)
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (holding) {
                        holding = false
                        render()
                        if (e.action == MotionEvent.ACTION_UP) v.performClick()
                    }
                }
                true
            }
            // TalkBack: tidak bisa menahan lewat sentuhan biasa
            setOnLongClickListener { toggle(); true }
        }
        panicText = text(16f)
        pairButton = Button(this).apply { text = "Pasangkan ke vest"; setOnClickListener { pair() } }
        phoneButton = Button(this).apply {
            text = "Telepon orang tua"
            textSize = 18f
            setTextColor(Color.WHITE)
            backgroundTintList = ColorStateList.valueOf(GREEN)
            setOnClickListener { callParent() }
        }
        dot = View(this).apply { background = GradientDrawable().apply { shape = GradientDrawable.OVAL } }
        fun row(top: Int, w: Int = MATCH_PARENT, h: Int = WRAP_CONTENT) = LinearLayout.LayoutParams(w, h).apply { topMargin = dp(top) }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(24), dp(24), dp(24), dp(24))
            addView(status)
            addView(detail, row(8))
            addView(pairButton, row(16, WRAP_CONTENT))
            addView(issueBox, row(20))
            addView(panicButton, row(32, dp(200), dp(200)))
            addView(panicText, row(16))
            addView(phoneButton, row(20, MATCH_PARENT, dp(64)))
        }
        val bar = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.WHITE)
            addView(text(22f).apply { text = "☰"; contentDescription = "Buka menu"; setOnClickListener { menu(true) } }, LinearLayout.LayoutParams(dp(56), dp(56)))
            addView(text(18f).apply { text = "GUIDEO"; setTypeface(typeface, android.graphics.Typeface.BOLD) }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            addView(FrameLayout(context).apply {
                setOnClickListener { connection() }
                addView(dot, FrameLayout.LayoutParams(dp(12), dp(12), Gravity.CENTER))
            }, LinearLayout.LayoutParams(dp(56), dp(56)))
        }
        drawer = FrameLayout(this).apply {
            visibility = View.GONE
            setBackgroundColor(0x80000000.toInt())
            setOnClickListener { menu(false) }
            addView(LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                setBackgroundColor(Color.WHITE)
                setPadding(0, dp(16), 0, 0)
                isClickable = true
                addView(text(18f).apply { text = "HP anak"; setPadding(0, 0, 0, dp(12)) })
                for ((label, act) in listOf<Pair<String, () -> Unit>>("Pairing ke vest" to ::pair, "Sambungan" to ::connection,
                    "Pengaturan aplikasi" to { appSettings { ChildService.restart(this@ChildActivity); recreate() } }, "Jadikan HP orang tua" to ::leaveRole))
                    addView(text(16f).apply { text = label; gravity = Gravity.CENTER_VERTICAL; setPadding(dp(20), 0, dp(20), 0); setOnClickListener { menu(false); act() } },
                        LinearLayout.LayoutParams(MATCH_PARENT, dp(52)))
            }, FrameLayout.LayoutParams(dp(280), MATCH_PARENT))
        }
        val screen = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(bar)
            addView(ScrollView(context).apply { isFillViewport = true; addView(box) }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        }
        val root = FrameLayout(this).apply { setBackgroundColor(getColor(R.color.latar)); addView(screen); addView(drawer) }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val b = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(root)
    }

    private fun menu(open: Boolean) { drawer.visibility = if (open) View.VISIBLE else View.GONE }

    @Deprecated("Activity biasa, tanpa androidx.activity")
    override fun onBackPressed() { if (drawer.visibility == View.VISIBLE) menu(false) else moveTaskToBack(true) }

    private fun connection() {
        val s = ChildService.state
        val (title, why) = when {
            !paired -> "Belum dipasangkan" to "Pasangkan HP ini ke vest lewat menu Pairing."
            s == null -> "Mencari vest…" to "Sebentar lagi hasilnya terlihat."
            s.revoked -> "HP ini sudah dilepas" to "Orang tua melepas HP ini, atau memasangkan HP anak lain."
            s.reason.isNotEmpty() -> "Belum tersambung ke vest" to s.reason
            else -> "Tersambung ke vest" to (if (s.route == Route.LOCAL) "Lewat hotspot GUIDEO." else "Lewat internet.")
        }
        AlertDialog.Builder(this).setTitle(title).setMessage("$why\n\nJaringan di HP anak selalu otomatis: hotspot bila ada, selain itu internet.")
            .setPositiveButton("Tutup", null).show()
    }

    private fun pair() {
        val name = field("Nama HP, mis. HP Budi", Build.MODEL, InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS)
        val phone = field("Nomor telepon orang tua (boleh kosong)", "", InputType.TYPE_CLASS_PHONE)
        vestDialog("Pasangkan ke vest",
            "Dilakukan oleh orang tua. Kode undangan dibuat di HP orang tua, menu Perangkat. Bila sudah ada HP anak lain, HP itu otomatis dilepas.",
            "Pasangkan", "Kode atau password", listOf(name, phone),
            { api, path, password ->
                val p = api.pair(path, password, name.text.toString().trim(), phone.text.toString().trim())
                prefs.parentPhone = p.phone
                prefs.childToken = p.token
            }) {
            ChildService.panic = null
            ChildService.restart(this)
            render()
        }
    }

    /** Kembali menjadi HP orang tua. Yang sudah dipasangkan butuh password dashboard, diperiksa oleh vest. */
    private fun leaveRole() {
        fun done() {
            prefs.childToken = ""
            prefs.parentPhone = ""
            prefs.role = Prefs.PARENT
            ChildService.panic = null
            ChildService.sync(this)
            leave()
        }
        if (!paired) return done()
        vestDialog("Jadikan HP orang tua",
            "HP ini berhenti mengirim lokasi dan tombol daruratnya hilang. Vest harus menyala dan terjangkau.", "Lepas", "Password dashboard", emptyList(),
            { api, path, password -> api.unpair(path, prefs.childToken, password) }, ::done)
    }

    private companion object {
        const val RED = 0xFFC92D2D.toInt()
        const val GREEN = 0xFF0A7D1C.toInt()
        const val GREY = 0xFFA3A3A3.toInt()
    }
}
