package id.guideo.app

import android.content.Context
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import java.io.IOException

/**
 * Dashboard dari dalam APK (salinan sbc/web), supaya terbuka walau vest mati. Data (/api, /ws, foto) selalu dari vest.
 * [fromVest]: vest punya dashboard yang lebih baru, atau WebView menolak WebSocket dari halaman yang tidak dimuat dari jaringan.
 */
class WebFiles(private val context: Context) {
    @Volatile var fromVest = false
    @Volatile var origin = ""
    private val recordings = Recordings(context)
    val version = open("index.html")!!.bufferedReader().use { version(it.readText()) }

    private fun open(path: String) = try { context.assets.open("web/$path") } catch (_: IOException) { null }

    fun intercept(r: WebResourceRequest): WebResourceResponse? {
        val url = r.url
        if (r.method != "GET" || "${url.scheme}://${url.encodedAuthority}" != origin) return null
        val path = url.path.orEmpty()
        if (path.startsWith("/audio/")) return recordings.serve(path, r.requestHeaders.entries.firstOrNull { it.key.equals("Range", true) }?.value)
        if (fromVest || LIVE.containsMatchIn(path) || ".." in path) return null
        val name = if (path == "/") "index.html" else path.removePrefix("/")
        val type = TYPES[name.substringAfterLast('.')] ?: "application/octet-stream"
        val body = open(name) ?: return null
        val text = type.startsWith("text/") || type.contains("json") || type.contains("javascript")
        return WebResourceResponse(type, if (text) "utf-8" else null, 200, "OK", mapOf("Cache-Control" to "no-store"), body)
    }

    companion object {
        private val LIVE = Regex("^/(api|ws|snapshots|lama)(/|$)")
        private val TYPES = mapOf("html" to "text/html", "js" to "text/javascript", "css" to "text/css", "json" to "application/json",
            "svg" to "image/svg+xml", "png" to "image/png", "woff2" to "font/woff2", "webmanifest" to "application/manifest+json",
            "mp3" to "audio/mpeg", "ogg" to "audio/ogg", "wav" to "audio/wav", "cur" to "image/x-icon", "gif" to "image/gif")

        fun version(html: String) = Regex("""name="guideo-web" content="(\d+)"""").find(html)?.groupValues?.get(1)?.toInt() ?: 0
    }
}
