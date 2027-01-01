package id.guideo.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.ProxyConfig
import androidx.webkit.ProxyController
import androidx.webkit.WebViewFeature
import id.guideo.core.Alarm
import id.guideo.core.Mode
import id.guideo.core.Route
import id.guideo.core.RouteKeeper
import id.guideo.core.RouteState
import id.guideo.core.TunnelProxy
import id.guideo.core.VestHttp
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

/** Dashboard vest di WebView + tombol jalur. Halamannya dimuat dari vest; jalurnya diatur TunnelProxy. */
class MainActivity : Activity() {
    private lateinit var prefs: Prefs
    private lateinit var networks: PhoneNetworks
    private lateinit var keeper: RouteKeeper
    private lateinit var tunnel: TunnelProxy
    private lateinit var web: WebView
    private lateinit var routeButton: TextView
    private lateinit var panel: View
    private lateinit var panelText: TextView
    private lateinit var panelAuto: Button

    private val ui = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadScheduledExecutor()
    private var next: ScheduledFuture<*>? = null
    private var generation = 0
    @Volatile private var started = false
    private var loadedBase: String? = null
    private var loadFailed = false
    private var stopWeb = false
    private var hadSession = false
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var micRequest: PermissionRequest? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        if (prefs.isChild) {
            startActivity(Intent(this, ChildActivity::class.java))
            return finish()
        }
        buildViews()
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE)) {
            showPanel("Android System WebView di HP ini terlalu lama. Perbarui lewat Play Store, lalu buka lagi GUIDEO.")
            return
        }
        val http = VestHttp(prefs.vest)
        networks = PhoneNetworks(this, prefs) { checkSoon() }
        keeper = RouteKeeper(networks, http::probe, ::isTalking)
        tunnel = TunnelProxy(prefs.vest)
        firstRun()
    }

    // ---------------- jalur ----------------
    override fun onStart() {
        super.onStart()
        if (!::tunnel.isInitialized) return
        started = true
        web.onResume()
        web.resumeTimers()
        worker.execute(networks::start)
        AlarmService.sync(this)
        checkSoon()
    }

    override fun onStop() {
        super.onStop()
        if (!::tunnel.isInitialized) return
        visible = false
        started = false
        // latar belakang: hentikan video dan status 1 Hz (kuota); alarm tetap lewat AlarmService
        web.onPause()
        web.pauseTimers()
        tunnel.use(null)
        worker.execute(networks::stop) // bisa menunggu pemeriksaan yang sedang berjalan, jadi bukan di thread UI
        CookieManager.getInstance().flush()
    }

    override fun onDestroy() {
        synchronized(this) { worker.shutdown() }
        if (::tunnel.isInitialized) tunnel.close()
        if (::web.isInitialized) {
            (web.parent as? ViewGroup)?.removeView(web)
            web.destroy()
        }
        super.onDestroy()
    }

    private fun checkSoon() = schedule(0)

    @Synchronized
    private fun schedule(delayS: Long) {
        if (!started || worker.isShutdown) return
        next?.cancel(false)
        val mine = ++generation
        next = worker.schedule({
            if (!started) return@schedule
            val mode = prefs.mode
            val state = keeper.check(mode)
            if (state.route == Route.LOCAL) networks.releaseCellular()
            ui.post { if (started) apply(mode, state) }
            synchronized(this) { // jaringan berubah selama pemeriksaan: jadwal yang lebih baru jangan ditimpa
                if (mine == generation) schedule(when (state.route) { Route.LOCAL -> 8L; Route.INTERNET -> 20L; null -> 3L })
            }
        }, delayS, TimeUnit.SECONDS)
    }

    private fun apply(mode: Mode, state: RouteState) {
        val now = when (state.route) { Route.LOCAL -> "Lokal"; Route.INTERNET -> "Internet"; null -> "mencari vest…" }
        val plain = if (state.path?.plain != null) " (tanpa enkripsi)" else ""
        routeButton.text = (if (mode == Mode.AUTO) "Otomatis · $now" else if (state.route == null) "${label(mode)} · terputus" else label(mode)) + plain + "  ▾"
        val path = state.path
        tunnel.use(path)
        if (stopWeb) return
        if (path == null) {
            showPanel(when (mode) {
                Mode.LOCAL -> "Vest tidak ditemukan di jaringan lokal.\n${state.reason}\n\nSambungkan HP ke Wi-Fi GUIDEO."
                Mode.INTERNET -> "Vest tidak terjangkau lewat internet.\n${state.reason}"
                Mode.AUTO -> "Mencari vest…\n${state.reason}"
            })
            return
        }
        val base = path.baseUrl(prefs.vest)
        if (loadedBase != base) {
            loadedBase = base
            useProxy { web.loadUrl("$base/") }
        } else if (loadFailed) {
            loadFailed = false
            web.loadUrl("$base/")
        }
        panel.visibility = View.GONE
        visible = true
        // baru masuk: layanan alarm tidak perlu menunggu jedanya
        val session = AlarmService.sessionCookie(base) != null
        if (session && !hadSession) AlarmService.sync(this)
        hadSession = session
    }

    /** Hanya alamat vest yang lewat terowongan; gambar peta memakai jaringan biasa HP. */
    private fun useProxy(then: () -> Unit) {
        val vestHosts = listOf(prefs.host) + listOfNotNull(keeper.state.path?.plain?.hostAddress)
        val config = ProxyConfig.Builder().addProxyRule("http://127.0.0.1:${tunnel.port}")
        if (WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE_REVERSE_BYPASS)) {
            vestHosts.forEach(config::addBypassRule)
            config.setReverseBypassEnabled(true)
        } else {
            config.addBypassRule("*.openstreetmap.org")
        }
        ProxyController.getInstance().setProxyOverride(config.build(), { ui.post(it) }, then)
    }

    /** Dipanggil dari [worker]. Tombol bicara dan dengar di dashboard (talk.js, listen.js) memakai kelas live/wait. */
    private fun isTalking(): Boolean {
        val done = CountDownLatch(1)
        var talking = false
        ui.post {
            web.evaluateJavascript("!!document.querySelector('#talk-btn.live,#talk-btn.wait,#listen-btn.live,#listen-btn.wait')") {
                talking = it == "true"
                done.countDown()
            }
        }
        done.await(500, TimeUnit.MILLISECONDS)
        return talking
    }

    private fun label(m: Mode) = when (m) { Mode.AUTO -> "Otomatis"; Mode.LOCAL -> "Lokal"; Mode.INTERNET -> "Internet" }

    private fun setMode(m: Mode) {
        prefs.mode = m
        routeButton.text = getString(R.string.pindah, label(m))
        checkSoon()
    }

    private fun chooseMode() {
        val modes = Mode.entries
        val items = arrayOf("Otomatis\nHotspot bila ada, selain itu internet", "Lokal\nHanya lewat Wi-Fi GUIDEO, tanpa internet",
            "Internet\nLewat Tailscale; di hotspot memakai data seluler HP")
        AlertDialog.Builder(this).setTitle("Jalur ke vest")
            .setSingleChoiceItems(items, modes.indexOf(prefs.mode)) { d, i -> d.dismiss(); setMode(modes[i]) }
            .setNeutralButton("Pengaturan") { _, _ -> settings() }
            .setNegativeButton("Tutup", null).show()
    }

    // ---------------- tampilan ----------------
    @SuppressLint("SetJavaScriptEnabled")
    private fun buildViews() {
        val blue = getColor(R.color.biru)
        routeButton = TextView(this).apply {
            setTextColor(Color.WHITE)
            textSize = 14f
            gravity = Gravity.CENTER
            minHeight = dp(44)
            setBackgroundColor(blue)
            contentDescription = "Jalur ke vest"
            text = "Mencari vest…"
            setOnClickListener { chooseMode() }
        }
        panelText = TextView(this).apply { textSize = 16f; gravity = Gravity.CENTER; setTextColor(blue) }
        panelAuto = Button(this).apply { text = "Kembali ke Otomatis"; setOnClickListener { setMode(Mode.AUTO) } }
        panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(32), dp(32), dp(32), dp(32))
            setBackgroundColor(getColor(R.color.latar))
            isClickable = true
            addView(panelText)
            addView(panelAuto, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = dp(20) })
            addView(Button(context).apply { text = "Pengaturan"; setOnClickListener { settings() } },
                LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        web = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            settings.allowFileAccess = false
            settings.allowContentAccess = true // memilih file suara
            settings.userAgentString += " GUIDEO-APK/${BuildConfig.VERSION_NAME}"
            webViewClient = Pages()
            webChromeClient = Chrome()
        }
        showPanel("Mencari vest…")
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(blue) // di belakang bilah status
            addView(routeButton, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(FrameLayout(context).apply {
                addView(web, MATCH_PARENT, MATCH_PARENT)
                addView(panel, MATCH_PARENT, MATCH_PARENT)
            }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val b = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(root)
    }

    private fun showPanel(text: String) {
        panelText.text = text
        panelAuto.visibility = if (prefs.mode == Mode.AUTO) View.GONE else View.VISIBLE
        panel.visibility = View.VISIBLE
        visible = false
    }

    private inner class Pages : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (loadedBase?.let { request.url.toString().startsWith("$it/") } == true) return false
            // tautan luar (Google Maps) dibuka di aplikasinya sendiri
            if (request.url.scheme == "https") {
                try { startActivity(Intent(Intent.ACTION_VIEW, request.url)) } catch (_: ActivityNotFoundException) { }
            }
            return true
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (!request.isForMainFrame) return
            loadFailed = true
            showPanel("Dashboard belum bisa dimuat. Mencoba lagi…")
            schedule(2)
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            // biasanya memori habis: mulai bersih, jangan ikut menutup aplikasi
            val now = SystemClock.elapsedRealtime()
            if (now - lastCrash > 60_000) recreate()
            else {
                stopWeb = true // berulang: jangan berputar terus tanpa pesan
                showPanel("Dashboard berhenti mendadak. Tutup lalu buka lagi GUIDEO, atau perbarui Android System WebView di Play Store.\n\nAlarm latar belakang tetap berjalan.")
            }
            lastCrash = now
            return true
        }
    }

    private inner class Chrome : WebChromeClient() {
        override fun onPermissionRequest(request: PermissionRequest) {
            val mic = PermissionRequest.RESOURCE_AUDIO_CAPTURE
            val ours = loadedBase != null && request.origin.toString().trimEnd('/') == loadedBase
            if (!ours || mic !in request.resources) return request.deny()
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                return request.grant(arrayOf(mic))
            }
            micRequest?.deny()
            micRequest = request
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
        }

        override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
            fileCallback?.onReceiveValue(null)
            fileCallback = callback
            return try {
                startActivityForResult(params.createIntent(), REQ_FILE)
                true
            } catch (_: ActivityNotFoundException) {
                fileCallback = null
                false
            }
        }
    }

    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        val granted = results.firstOrNull() == PackageManager.PERMISSION_GRANTED
        when (code) {
            REQ_MIC -> {
                micRequest?.let { if (granted) it.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) else it.deny() }
                micRequest = null
            }
            REQ_NOTIFY -> {
                if (!granted) Toast.makeText(this, "Tanpa izin notifikasi, alarm tidak akan muncul saat aplikasi ditutup.", Toast.LENGTH_LONG).show()
                askBattery()
            }
        }
    }

    @Deprecated("Activity biasa, tanpa androidx.activity")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        if (code != REQ_FILE) return
        fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data))
        fileCallback = null
    }

    @Deprecated("Tombol kembali mengikuti tombol kembali di dashboard")
    override fun onBackPressed() {
        if (panel.visibility == View.VISIBLE) { moveTaskToBack(true); return }
        val main = loadedBase?.let { "$it/" }
        if (web.canGoBack() && web.url?.substringBefore('?')?.substringBefore('#') != main) { web.goBack(); return } // foto kejadian
        web.evaluateJavascript(
            "(()=>{const t=document.querySelector('#topbar.is-sub #nav-back');if(t){t.click();return true}return false})()") {
            if (it != "true") moveTaskToBack(true)
        }
    }

    // ---------------- izin dan pengaturan ----------------
    private fun firstRun() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIFY)
        } else askBattery()
    }

    private fun askBattery() {
        if (prefs.askedBattery || batteryFree() || !prefs.background) return
        prefs.askedBattery = true
        AlertDialog.Builder(this).setTitle("Alarm saat HP diam")
            .setMessage("Android menghentikan aplikasi yang lama tidak dibuka. Izinkan GUIDEO berjalan di latar belakang supaya alarm tetap sampai. Pemakaian baterai HP bertambah.")
            .setPositiveButton("Lanjut") { _, _ -> openBattery() }.setNegativeButton("Nanti", null).show()
    }

    private fun settings() {
        fun field(hint: String, value: String, type: Int) = EditText(this).apply {
            this.hint = hint; setText(value); inputType = type; isSingleLine = true
        }
        fun title(t: String) = TextView(this).apply { text = t; setPadding(0, dp(12), 0, 0) }
        val host = field("nama.tailnet.ts.net", prefs.host, InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
        val ip = field("kosong = otomatis", prefs.manualIp, InputType.TYPE_CLASS_PHONE)
        val http = CheckBox(this).apply {
            text = "Izinkan HTTP tanpa enkripsi (hanya uji coba). Password bisa terbaca orang lain di Wi-Fi yang sama, dan bicara langsung tidak jalan."
            isChecked = prefs.allowHttp
        }
        val bg = CheckBox(this).apply { text = "Terima alarm saat aplikasi ditutup"; isChecked = prefs.background }
        val role = Spinner(this).apply {
            adapter = ArrayAdapter(context, android.R.layout.simple_spinner_dropdown_item,
                listOf("HP orang tua: dashboard dan alarm", "HP anak: kirim lokasi dan tombol darurat"))
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(8), dp(24), 0)
            listOf(title("Peran HP ini"), role, title("Nama vest"), host, title("IP vest di jaringan lokal"), ip, http, bg,
                Button(context).apply {
                    text = if (batteryFree()) "Izin baterai: sudah" else "Izinkan latar belakang (baterai)"
                    isEnabled = !batteryFree()
                    setOnClickListener { openBattery() }
                },
                Button(context).apply {
                    text = "Coba bunyi alarm di HP ini"
                    setOnClickListener { Notifier(context).alarm(Alarm("uji", "", 2, "GUIDEO: uji alarm", "Beginilah alarm akan berbunyi.", false), quiet = false) }
                },
                title("Versi ${BuildConfig.VERSION_NAME}")).forEach(::addView)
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
                    if (role.selectedItemPosition == 1) return@setOnClickListener becomeChild()
                    stopService(Intent(this, AlarmService::class.java)) // dinyalakan lagi dengan pengaturan baru di onStart
                    recreate()
                }
            }
        }
    }

    /** HP anak dipasangkan dengan password dashboard; sesudahnya dashboard tidak bisa dibuka di HP ini. */
    private fun becomeChild() {
        val name = EditText(this).apply { hint = "Nama HP, mis. HP Budi"; setText(Build.MODEL); isSingleLine = true }
        val pass = EditText(this).apply { hint = "Password dashboard"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(8), dp(24), 0)
            addView(name); addView(pass)
        }
        val dialog = AlertDialog.Builder(this).setTitle("Jadikan HP anak")
            .setMessage("HP ini hanya akan mengirim lokasinya saat dekat vest dan punya tombol darurat. Dashboard dan alarm tidak tersedia. " +
                "Bila sudah ada HP anak lain, HP itu otomatis dilepas.")
            .setView(box).setPositiveButton("Pasangkan", null)
            .setNegativeButton("Batal") { _, _ -> stopService(Intent(this, AlarmService::class.java)); recreate() }
            .setCancelable(false).show()
        val button = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
        button.setOnClickListener {
            button.isEnabled = false
            val (n, p) = name.text.toString().trim() to pass.text.toString()
            ChildActivity.withVest(this) { api, path -> prefs.childToken = api.pair(path, p, n) }
                .then({ error -> button.isEnabled = true; pass.error = error }) {
                    dialog.dismiss()
                    // sesi orang tua tidak boleh tertinggal di HP anak
                    CookieManager.getInstance().removeAllCookies(null)
                    CookieManager.getInstance().flush()
                    AlarmService.sync(this)
                    recreate()
                }
        }
    }

    companion object {
        private var lastCrash = -60_000L

        /** Dashboard sedang terlihat, jadi pop-up alarmnya sendiri yang muncul. */
        @Volatile var visible = false
            private set
        private const val REQ_MIC = 1
        private const val REQ_FILE = 2
        private const val REQ_NOTIFY = 3
    }
}
