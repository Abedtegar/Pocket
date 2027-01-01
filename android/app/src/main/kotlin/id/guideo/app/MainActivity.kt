package id.guideo.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.CookieManager
import android.webkit.ServiceWorkerClient
import android.webkit.ServiceWorkerController
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.ProxyConfig
import androidx.webkit.ProxyController
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import id.guideo.core.Login
import id.guideo.core.Mode
import id.guideo.core.Route
import id.guideo.core.RouteKeeper
import id.guideo.core.RouteState
import id.guideo.core.TunnelProxy
import id.guideo.core.VestHttp
import id.guideo.core.VestPath
import okhttp3.Request
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

/** Dashboard di WebView. Berkasnya dari dalam APK ([WebFiles]), datanya dari vest lewat [TunnelProxy]. */
class MainActivity : Activity() {
    private lateinit var prefs: Prefs
    private lateinit var networks: PhoneNetworks
    private lateinit var keeper: RouteKeeper
    private lateinit var tunnel: TunnelProxy
    private lateinit var web: WebView
    private lateinit var files: WebFiles
    private lateinit var http: VestHttp
    private lateinit var panel: View
    private lateinit var panelText: TextView

    private val ui = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadScheduledExecutor()
    private var next: ScheduledFuture<*>? = null
    private var generation = 0
    @Volatile private var started = false
    private var loadedBase: String? = null
    private var loadFailed = false
    private var page: JavaScriptReplyProxy? = null      // dashboard yang sedang terbuka
    private var versionChecked = false
    @Volatile private var inCall = false                // panggilan darurat sedang tersambung di dashboard
    private var answer: String? = null                  // Jawab ditekan di notifikasi: id panggilannya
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
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.PROXY_OVERRIDE) || !WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            showPanel("Android System WebView di HP ini terlalu lama. Perbarui lewat Play Store, lalu buka lagi GUIDEO.")
            return
        }
        http = VestHttp(prefs.vest)
        networks = PhoneNetworks(this, prefs) { checkSoon() }
        keeper = RouteKeeper(networks, http::probe, ::isTalking)
        tunnel = TunnelProxy(prefs.vest)
        ServiceWorkerController.getInstance().setServiceWorkerClient(object : ServiceWorkerClient() {  // sisa versi 1.0.2
            override fun shouldInterceptRequest(request: WebResourceRequest) = files.intercept(request)
        })
        fromNotification(intent)
        open("https://${prefs.host}")
        if (prefs.role.isEmpty()) chooseRole() else firstRun()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        fromNotification(intent)
        pushState()
    }

    /** Dibuka dari notifikasi panggilan darurat, mungkin di atas layar kunci. */
    private fun fromNotification(intent: Intent) {
        val id = intent.getStringExtra(CALL) ?: return
        if (intent.getStringExtra(KEY) != prefs.notifyKey) return       // layar ini bisa dibuka aplikasi lain
        overLock(true)
        if (intent.getBooleanExtra(ANSWER, false)) { answer = id; AlarmService.silence() }
    }

    private fun overLock(on: Boolean) {
        if (Build.VERSION.SDK_INT >= 27) { setShowWhenLocked(on); setTurnScreenOn(on) }
        else @Suppress("DEPRECATION") {
            val f = WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
            if (on) window.addFlags(f) else window.clearFlags(f)
        }
    }

    // ---------------- jalur ----------------
    override fun onStart() {
        super.onStart()
        if (!::tunnel.isInitialized) return
        started = true
        PhoneYolo.open = true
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
        PhoneYolo.open = false
        PhoneYolo.use(this, PhoneYolo.From.SCREEN, null, null) // dilanjutkan AlarmService bila pengaturannya mengizinkan
        if (!inCall) background() // panggilan darurat tetap terdengar walau aplikasi lain dibuka
    }

    private fun background() {
        overLock(false)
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
        val path = state.path
        tunnel.use(path)
        if (stopWeb) return
        visible = path != null
        pushState()
        val base = path?.baseUrl(prefs.vest)
        val cookie = base?.let(AlarmService::sessionCookie)
        PhoneYolo.use(this, PhoneYolo.From.SCREEN, path, cookie?.let(Login::cookie))
        if (base == null) return
        if (loadedBase != base) open(base) else if (loadFailed) { loadFailed = false; web.loadUrl("$base/") }
        if (!versionChecked) worker.execute { checkVersion(path) }
        // baru masuk: layanan alarm tidak perlu menunggu jedanya
        val session = cookie != null
        if (session && !hadSession) AlarmService.sync(this)
        hadSession = session
    }

    private fun open(base: String) {
        loadedBase = base
        loadFailed = false
        files.origin = base
        page = null
        if (listening) WebViewCompat.removeWebMessageListener(web, "guideoApp")
        listening = true
        WebViewCompat.addWebMessageListener(web, "guideoApp", setOf(base)) { _, message, _, mainFrame, reply ->
            if (mainFrame) { page = reply; message.data?.let { command(JSONObject(it)) } }
        }
        useProxy { web.loadUrl("$base/") }
    }
    private var listening = false

    /** Vest yang lebih baru daripada APK membawa dashboardnya sendiri. */
    private fun checkVersion(path: VestPath) {
        val theirs = try {
            http.client(path).newCall(Request.Builder().url(path.baseUrl(prefs.vest) + "/").build()).execute().use { WebFiles.version(it.body!!.string()) }
        } catch (_: IOException) { return }
        versionChecked = true
        if (theirs > files.version) ui.post { useVestPage() }
    }

    private fun useVestPage() {
        if (files.fromVest || inCall) return
        files.fromVest = true
        web.reload()
    }

    /** Perintah dari dashboard (App.send di sbc/web/app.js). */
    private fun command(m: JSONObject) {
        when (m.getString("cmd")) {
            "hello" -> pushState()
            "mode" -> { prefs.mode = Mode.valueOf(m.getString("mode")); keeperReason = "Menyambung…"; pushState(); checkSoon() }
            "settings" -> appSettings {
                stopService(Intent(this, AlarmService::class.java)) // dinyalakan lagi dengan pengaturan baru di onStart
                recreate()
            }
            "child" -> becomeChild()
            "login" -> AlarmService.sync(this)
            "logout", "revoked" -> signedOut()
            "live_page" -> useVestPage()
            "silence" -> { AlarmService.silence(); overLock(false) }
            "call" -> {
                inCall = m.getBoolean("live")
                if (inCall) { answer = null; AlarmService.silence(); window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
                else { window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); if (!started) background() }
            }
        }
    }

    private var keeperReason: String? = null
    private fun pushState() {
        val s = keeper.state
        val state = JSONObject().put("mode", prefs.mode.name).put("route", s.route?.name ?: JSONObject.NULL).put("plain", s.path?.plain != null)
            .put("reason", keeperReason ?: s.reason).put("version", BuildConfig.VERSION_NAME).put("device", Build.MODEL).put("answer", answer ?: JSONObject.NULL)
            .put("siren", AlarmService.ready)
        keeperReason = null
        page?.postMessage(state.toString())
    }

    /** Keluar atau dicabut: sesi dan rekaman anak tidak boleh tertinggal di HP ini. */
    private fun signedOut() {
        CookieManager.getInstance().removeAllCookies(null)
        CookieManager.getInstance().flush()
        Recordings(this).clear()
        hadSession = false
        AlarmService.sync(this)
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
        if (inCall) return true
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

    // ---------------- tampilan ----------------
    @SuppressLint("SetJavaScriptEnabled")
    private fun buildViews() {
        val blue = getColor(R.color.biru)
        panelText = TextView(this).apply { textSize = 16f; gravity = Gravity.CENTER; setTextColor(blue) }
        panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(32), dp(32), dp(32), dp(32))
            setBackgroundColor(getColor(R.color.latar))
            isClickable = true
            visibility = View.GONE
            addView(panelText)
            addView(Button(context).apply { text = "Pengaturan"; setOnClickListener { appSettings { recreate() } } },
                LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = dp(20) })
        }
        files = WebFiles(this)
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
        val root = FrameLayout(this).apply {
            setBackgroundColor(blue) // di belakang bilah status
            addView(web, MATCH_PARENT, MATCH_PARENT)
            addView(panel, MATCH_PARENT, MATCH_PARENT)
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
        panel.visibility = View.VISIBLE
        visible = false
    }

    private inner class Pages : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? = files.intercept(request)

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
            // hanya terjadi bila halamannya dari vest dan vest hilang: kembali ke yang ada di dalam APK
            loadFailed = true
            files.fromVest = false
            ui.post { loadedBase?.let { web.loadUrl("$it/") } }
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

    /** Pertama kali dibuka. Bisa diganti lagi lewat menu Perangkat, atau di HP anak lewat menunya. */
    private fun chooseRole() {
        if (AlarmService.sessionCookie("https://${prefs.host}") != null) { prefs.role = Prefs.PARENT; return firstRun() }   // dari versi lama
        AlertDialog.Builder(this).setTitle("HP ini dipakai siapa?").setCancelable(false)
            .setMessage("HP orang tua membuka dashboard dan menerima alarm. HP anak mengirim lokasinya saat dekat vest dan punya tombol darurat.")
            .setPositiveButton("Orang tua") { _, _ -> prefs.role = Prefs.PARENT; firstRun() }
            .setNegativeButton("Anak") { _, _ -> prefs.role = Prefs.CHILD; recreate() }.show()
    }

    private fun becomeChild() {
        AlertDialog.Builder(this).setTitle("Jadikan HP anak?")
            .setMessage("Dashboard dan alarm tidak lagi tersedia di HP ini. Setelah dipasangkan ke vest, HP ini hanya mengirim lokasinya saat dekat vest dan punya tombol darurat.")
            .setPositiveButton("Jadikan HP anak") { _, _ ->
                prefs.role = Prefs.CHILD
                signedOut()
                recreate()
            }.setNegativeButton("Batal", null).show()
    }

    companion object {
        private var lastCrash = -60_000L

        /** Dashboard sedang terlihat, jadi pop-up alarmnya sendiri yang muncul. */
        @Volatile var visible = false
            private set
        const val CALL = "call"
        const val ANSWER = "answer"
        const val KEY = "key"
        private const val REQ_MIC = 1
        private const val REQ_FILE = 2
        private const val REQ_NOTIFY = 3
    }
}
