package id.guideo.app

import android.content.Context
import android.util.Log
import android.webkit.WebResourceResponse
import id.guideo.core.Recording
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.IOException

/** Rekaman darurat yang tidak dijawab, disimpan di penyimpanan pribadi aplikasi. Vest menghapus miliknya setelah 7 hari. */
class Recordings(context: Context) {
    private val dir = File(context.filesDir, "rekaman")

    private fun file(id: String): File? = File(dir, "$id.ogg").takeIf { ID.matches(id) }

    /** true = baru saja tersimpan. Gagal = dicoba lagi saat vest mengirim daftarnya lagi. */
    fun save(r: Recording, http: OkHttpClient, baseUrl: String, cookie: String): Boolean {
        val out = file(r.id) ?: return false
        if (out.exists() || !r.url.startsWith("/audio/")) return false
        return try {
            dir.mkdirs()
            val part = File(dir, "${r.id}.part")
            http.newCall(Request.Builder().url(baseUrl + r.url).header("Cookie", cookie).build()).execute().use { a ->
                if (!a.isSuccessful) throw IOException("HTTP ${a.code}")
                part.outputStream().use { a.body!!.byteStream().copyTo(it) }
            }
            part.renameTo(out).also {
                dir.listFiles { f -> f.extension == "ogg" }!!.sortedByDescending { it.lastModified() }.drop(KEEP).forEach { it.delete() }
            }
        } catch (e: IOException) {
            Log.w("guideo-rekaman", "belum bisa disimpan: ${e.message}")
            false
        }
    }

    /** Untuk `/audio/TANGGAL/JAM_ID.ogg` di dashboard: dari HP bila ada, jadi bisa diputar saat vest mati. */
    fun serve(path: String, range: String?): WebResourceResponse? {
        val f = file(path.substringAfterLast('/').removeSuffix(".ogg").substringAfter('_'))?.takeIf { it.exists() } ?: return null
        val size = f.length()
        val from = range?.let { RANGE.find(it)?.groupValues?.get(1)?.toLongOrNull() }?.takeIf { it < size }
        val headers = mutableMapOf("Accept-Ranges" to "bytes", "Content-Length" to "${size - (from ?: 0)}")
        if (from != null) headers["Content-Range"] = "bytes $from-${size - 1}/$size"
        val input = f.inputStream().apply { if (from != null) channel.position(from) }
        return if (from == null) WebResourceResponse("audio/ogg", null, 200, "OK", headers, input)
            else WebResourceResponse("audio/ogg", null, 206, "Partial Content", headers, input)
    }

    fun clear() { dir.deleteRecursively() }

    private companion object {
        const val KEEP = 100
        val ID = Regex("[A-Za-z0-9-]{1,40}")
        val RANGE = Regex("bytes=(\\d+)-")
    }
}
