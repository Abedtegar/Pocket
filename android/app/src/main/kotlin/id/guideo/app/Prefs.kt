package id.guideo.app

import android.annotation.SuppressLint
import android.content.Context
import id.guideo.core.AlarmStore
import id.guideo.core.AssistStore
import id.guideo.core.Mode
import id.guideo.core.Vest

class Prefs(context: Context) : AlarmStore, AssistStore {
    private val p = context.getSharedPreferences("guideo", Context.MODE_PRIVATE)

    var host: String
        get() = p.getString("host", null) ?: DEFAULT_HOST
        set(v) = p.edit().putString("host", v).apply()

    /** IP vest bila bukan gateway Wi-Fi (mis. vest simulasi di laptop); kosong = otomatis. */
    var manualIp: String
        get() = p.getString("ip", "")!!
        set(v) = p.edit().putString("ip", v).apply()

    var allowHttp: Boolean
        get() = p.getBoolean("http", false)
        set(v) = p.edit().putBoolean("http", v).apply()

    var mode: Mode
        get() = runCatching { Mode.valueOf(p.getString("mode", "")!!) }.getOrDefault(Mode.AUTO)
        set(v) = p.edit().putString("mode", v.name).apply()

    var background: Boolean
        get() = p.getBoolean("background", true)
        set(v) = p.edit().putBoolean("background", v).apply()

    /** "" = belum dipilih, lalu [PARENT] atau [CHILD]. Versi lama tidak menyimpannya: token anak berarti HP anak. */
    var role: String
        get() = p.getString("role", null) ?: if (childToken.isNotEmpty()) CHILD else ""
        set(v) = p.edit().putString("role", v).apply()
    val isChild get() = role == CHILD

    /** Nomor orang tua untuk tombol telepon di HP anak; diisi dari balasan vest. */
    var parentPhone: String
        get() = p.getString("parent_phone", "")!!
        set(v) = p.edit().putString("parent_phone", v).apply()

    /** Token HP anak dari vest; kosong = belum dipasangkan. */
    var childToken: String
        get() = p.getString("child_token", "")!!
        set(v) = p.edit().putString("child_token", v).apply()

    var askedBattery: Boolean
        get() = p.getBoolean("asked_battery", false)
        set(v) = p.edit().putBoolean("asked_battery", v).apply()

    override var yoloSettings: String
        get() = p.getString("yolo", "")!!
        set(v) = p.edit().putString("yolo", v).apply()

    /** Panggilan darurat HP anak yang sedang berjalan: null = tidak ada, "" = belum diterima vest. Ditulis saat itu juga. */
    var panicId: String?
        get() = p.getString("panic_id", null)
        @SuppressLint("ApplySharedPref") set(v) { p.edit().putString("panic_id", v).putLong("panic_at", System.currentTimeMillis()).commit() }
    val panicAgeMs get() = System.currentTimeMillis() - p.getLong("panic_at", 0)

    /** Ikut di notifikasi GUIDEO, supaya aplikasi lain tidak bisa menjawab atau mendiamkan panggilan darurat. */
    val notifyKey: String
        get() = p.getString("notify_key", null) ?: java.util.UUID.randomUUID().toString().also { p.edit().putString("notify_key", it).apply() }

    override var lastSeq: Long
        get() = p.getLong("last_seq", -1)
        set(v) = p.edit().putLong("last_seq", v).apply()
    override var seenIds: List<String>
        get() = p.getString("seen", "")!!.split(",").filter { it.isNotEmpty() }
        set(v) = p.edit().putString("seen", v.joinToString(",")).apply()

    val vest get() = Vest(host)

    companion object {
        const val PARENT = "parent"
        const val CHILD = "child"
        const val DEFAULT_HOST = "guardian.tail872fdf.ts.net"
        val HOST = Regex("[a-z0-9-]+(\\.[a-z0-9-]+)+")
        val IP = Regex("(25[0-5]|2[0-4]\\d|1?\\d?\\d)(\\.(25[0-5]|2[0-4]\\d|1?\\d?\\d)){3}")
    }
}
