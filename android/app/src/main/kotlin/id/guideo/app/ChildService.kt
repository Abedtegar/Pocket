package id.guideo.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Service
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import id.guideo.core.Beacon
import id.guideo.core.ChildApi
import id.guideo.core.ChildClient
import id.guideo.core.ChildListener
import id.guideo.core.ChildSource
import id.guideo.core.ChildState
import id.guideo.core.Fix
import id.guideo.core.Login
import id.guideo.core.PanicState
import id.guideo.core.RouteKeeper
import id.guideo.core.VestHttp
import id.guideo.core.VestPath
import kotlin.concurrent.thread

/** HP anak: mendengarkan kode BLE vest, mengirim lokasi selama dekat, dan meneruskan panggilan darurat. */
class ChildService : Service(), ChildListener, ChildSource {
    private val main = Handler(Looper.getMainLooper())
    private lateinit var notifier: Notifier
    private lateinit var networks: PhoneNetworks
    private lateinit var client: ChildClient
    private lateinit var wakeLock: PowerManager.WakeLock
    private val location by lazy { getSystemService(LocationManager::class.java) }
    private var wantLocation = false
    private val providers = mutableSetOf<String>()
    @Volatile private var best: Location? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        notifier = Notifier(this)
        foreground("Mencari vest…")
        wakeLock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "guideo:anak")
        val prefs = Prefs(this)
        val http = VestHttp(prefs.vest)
        networks = PhoneNetworks(this, prefs) { client.kick() }
        client = ChildClient(ChildApi(prefs.vest, http), RouteKeeper(networks, http::probe), prefs.childToken, this, this, PhoneAudio(this, ::onMuted))
        networks.start()
        thread(name = "anak") { client.run() }
        // sistem mematikan aplikasi di tengah panggilan darurat: lanjutkan. Yang belum sempat terkirim hanya selama masih baru
        val call = prefs.panicId
        if (call != null) {
            if (call.isNotEmpty()) client.panic.resume(call) else if (prefs.panicAgeMs in 0..10 * 60_000) client.panic.on() else prefs.panicId = null
        }
        main.post(upkeep)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // izin lokasi bisa baru diberikan setelah layanan berjalan
        foreground(lastText)
        main.post { restartSensors() }
        when (intent?.action) { PANIC -> client.panic.on(); PANIC_OFF -> client.panic.off(); else -> client.kick() }
        return START_STICKY
    }

    override fun onDestroy() {
        client.stop()
        PhoneYolo.use(this, PhoneYolo.From.SERVICE, null, null)
        thread { networks.stop() } // bisa menunggu pemeriksaan yang sedang berjalan
        main.removeCallbacksAndMessages(null)
        stopScan()
        stopLocation()
        if (wakeLock.isHeld) wakeLock.release()
        state = null
        super.onDestroy()
    }

    private var lastText = "Mencari vest…"

    private fun foreground(text: String) {
        lastText = text
        val n = notifier.service(text)
        if (Build.VERSION.SDK_INT < 29) return startForeground(Notifier.ID_SERVICE, n)
        var types = ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
        if (has(Manifest.permission.ACCESS_FINE_LOCATION)) types = types or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
        // hanya selama panggilan; tanpa jenis ini Android mematikan mikrofon begitu layar mati
        if (Build.VERSION.SDK_INT >= 30 && panic?.isOn == true && has(Manifest.permission.RECORD_AUDIO)) types = types or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
        try {
            startForeground(Notifier.ID_SERVICE, n, types)
        } catch (e: SecurityException) { // dinyalakan dari latar belakang: lokasi tanpa izin "sepanjang waktu", atau mikrofon
            Log.w(TAG, "lokasi atau mikrofon latar belakang tidak diizinkan", e)
            startForeground(Notifier.ID_SERVICE, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        }
    }

    /** Bluetooth atau lokasi bisa dimatikan lalu dinyalakan lagi, dan Android menurunkan pemindaian yang terlalu lama. */
    private val upkeep = object : Runnable {
        override fun run() {
            main.removeCallbacks(this)
            restartSensors()
            main.postDelayed(this, 5 * 60_000)
        }
    }

    private fun restartSensors() {
        stopScan()
        startScan()
        if (wantLocation) startLocation()
    }

    // ---------------- kode BLE vest ----------------
    private val scan = object : ScanCallback() {
        override fun onScanResult(type: Int, result: ScanResult) {
            Beacon.code(result.scanRecord?.getManufacturerSpecificData(Beacon.COMPANY))?.let(client::heard)
        }
        override fun onScanFailed(error: Int) { Log.w(TAG, "pemindaian BLE gagal: $error") }
    }
    private fun scanner() = getSystemService(BluetoothManager::class.java)?.adapter?.takeIf { it.isEnabled }?.bluetoothLeScanner

    @SuppressLint("MissingPermission")
    private fun startScan() {
        if (!canScan(this)) return
        // saringan wajib: tanpa saringan Android menghentikan pemindaian saat layar mati
        val magic = Beacon.MAGIC.toByteArray()
        val filter = ScanFilter.Builder().setManufacturerData(Beacon.COMPANY, magic, ByteArray(magic.size) { -1 }).build()
        val settings = ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_BALANCED).build()
        try { scanner()?.startScan(listOf(filter), settings, scan) } catch (e: RuntimeException) { Log.w(TAG, "pemindaian BLE", e) }
    }

    @SuppressLint("MissingPermission")
    private fun stopScan() {
        if (!canScan(this)) return
        try { scanner()?.stopScan(scan) } catch (e: RuntimeException) { Log.w(TAG, "pemindaian BLE", e) }
    }

    // ---------------- lokasi ----------------
    private val fixes = object : LocationListener {
        override fun onLocationChanged(l: Location) {
            val old = best
            // GPS yang masih baru jangan ditimpa lokasi jaringan yang jauh lebih kasar
            if (old == null || age(old) > 20 || l.accuracy <= old.accuracy * 1.5f) best = l
        }
        override fun onProviderEnabled(provider: String) {}
        override fun onProviderDisabled(provider: String) {}
        @Deprecated("Android 8-9 memanggilnya") override fun onStatusChanged(p: String?, s: Int, e: Bundle?) {}
    }

    private fun age(l: Location) = (SystemClock.elapsedRealtimeNanos() - l.elapsedRealtimeNanos) / 1e9

    @SuppressLint("MissingPermission")
    private fun startLocation() {
        wantLocation = true
        if (!has(Manifest.permission.ACCESS_FINE_LOCATION)) return
        val all = location.allProviders
        val use = if (Build.VERSION.SDK_INT >= 31 && LocationManager.FUSED_PROVIDER in all) listOf(LocationManager.FUSED_PROVIDER)
            else listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER).filter { it in all }
        for (p in use - providers) {
            location.requestLocationUpdates(p, 8_000, 0f, fixes, Looper.getMainLooper())
            providers += p
        }
    }

    private fun stopLocation() {
        wantLocation = false
        location.removeUpdates(fixes)
        providers.clear()
    }

    /** Jauh dari vest pencarian lokasi mati; untuk panggilan darurat dipakai lokasi terakhir yang diketahui HP. */
    @SuppressLint("MissingPermission")
    override fun fix(): Fix? {
        if (!has(Manifest.permission.ACCESS_FINE_LOCATION)) return null
        val known = location.allProviders.mapNotNull { runCatching { location.getLastKnownLocation(it) }.getOrNull() } + listOfNotNull(best)
        val l = known.filter { age(it) < 600 }.minByOrNull { age(it) + it.accuracy / 5 } ?: return null
        return Fix(l.latitude, l.longitude, if (l.hasAccuracy()) l.accuracy.toDouble() else null, age(l).coerceAtLeast(0.0))
    }

    override fun battery(): Int? =
        getSystemService(BatteryManager::class.java).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY).takeIf { it in 0..100 }

    // ---------------- dari ChildClient (thread latar belakang) ----------------
    override fun onNearHint(near: Boolean) {
        main.post {
            // HP boleh tidur selama jauh dari vest; pemindaian BLE membangunkannya lagi
            if (near) { startLocation(); if (!wakeLock.isHeld) @SuppressLint("WakelockTimeout") wakeLock.acquire() }
            else { stopLocation(); if (wakeLock.isHeld) wakeLock.release() }
        }
    }

    override fun onState(state: ChildState) {
        Companion.state = state
        val text = when {
            state.revoked -> "HP ini sudah dilepas oleh orang tua"
            state.near -> "Di dekat vest" + if (has(Manifest.permission.ACCESS_FINE_LOCATION)) ", lokasi HP dikirim" else ", izin lokasi belum ada"
            state.reason.isNotEmpty() -> "Vest belum terjangkau"
            else -> "Tidak di dekat vest, lokasi tidak dikirim"
        }
        main.post { if (text != lastText) { lastText = text; notifier.updateService(text) } }
        if (state.route == id.guideo.core.Route.LOCAL) networks.releaseCellular()
    }

    override fun onPanic(state: PanicState) {
        val wasOn = panic?.isOn == true
        panic = state
        main.post {
            notifier.panic(state, muted)
            if (wasOn != state.isOn) foreground(lastText)       // minta atau lepaskan jenis mikrofon, juga saat panggilan dilanjutkan
        }
    }

    /** Membuka aplikasinya cukup: layanan ini lalu boleh memakai mikrofon, dan PhoneAudio membukanya lagi. */
    private fun onMuted(on: Boolean) {
        muted = on
        main.post { panic?.takeIf { it is PanicState.Live }?.let { notifier.panic(it, on) } }
    }

    override fun onPanicId(id: String?) { Prefs(this).panicId = id }

    override fun onYolo(path: VestPath?, settings: String) {
        if (settings.isNotEmpty()) PhoneYolo.settings(this, settings)
        PhoneYolo.use(this, PhoneYolo.From.SERVICE, path, Login.child(Prefs(this).childToken))
    }

    override fun onPhone(number: String) { Prefs(this).run { if (parentPhone != number) parentPhone = number } }

    companion object {
        private const val TAG = "guideo-anak"
        private const val PANIC = "id.guideo.PANIC"
        private const val PANIC_OFF = "id.guideo.PANIC_OFF"

        /** Dibaca ChildActivity tiap detik; null = layanan belum melapor. */
        @Volatile var state: ChildState? = null
            private set
        @Volatile var panic: PanicState? = null
        @Volatile var muted = false         // mikrofon dibisukan Android
            private set

        fun canScan(c: Context) = c.has(Manifest.permission.ACCESS_FINE_LOCATION) &&
            (Build.VERSION.SDK_INT < 31 || c.has(Manifest.permission.BLUETOOTH_SCAN))

        fun sync(context: Context) {
            val intent = Intent(context, ChildService::class.java)
            if (Prefs(context).run { isChild && childToken.isNotEmpty() }) context.startForegroundService(intent) else context.stopService(intent)
        }

        /** Setelah dipasangkan atau alamat vest diganti: mulai lagi dengan pengaturan baru. */
        fun restart(context: Context) {
            context.stopService(Intent(context, ChildService::class.java))
            sync(context)
        }

        fun setPanic(context: Context, on: Boolean) {
            if (on) panic = PanicState.Sending
            context.startForegroundService(Intent(context, ChildService::class.java).setAction(if (on) PANIC else PANIC_OFF))
        }
    }
}
