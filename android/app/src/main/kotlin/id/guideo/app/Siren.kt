package id.guideo.app

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log

/** Sirene di HP orang tua, diulang sampai dihentikan. Memakai volume alarm, jadi tetap berbunyi saat HP mode hening. */
class Siren(private val context: Context) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val vibrator = context.getSystemService(Vibrator::class.java)
    private val main = Handler(Looper.getMainLooper())
    private var player: MediaPlayer? = null
    private var oldVolume: Int? = null

    fun start() {
        if (player != null) return
        val use = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
        try {
            // volume alarm yang dikecilkan atau nol tidak boleh membuat darurat terlewat
            val now = audio.getStreamVolume(AudioManager.STREAM_ALARM)
            val least = audio.getStreamMaxVolume(AudioManager.STREAM_ALARM) * 2 / 3
            if (now < least) { audio.setStreamVolume(AudioManager.STREAM_ALARM, least, 0); oldVolume = now }
        } catch (e: SecurityException) { Log.w(TAG, "volume alarm", e) }
        player = MediaPlayer.create(context, R.raw.sirene, use, audio.generateAudioSessionId())?.apply { isLooping = true; start() }
        @Suppress("DEPRECATION") // pengganti getar beratribut baru ada di Android 13
        vibrator.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 600, 300), 0), use)
    }

    fun stop() {
        player?.run { stop(); release() }
        player = null
        vibrator.cancel()
        oldVolume?.let { try { audio.setStreamVolume(AudioManager.STREAM_ALARM, it, 0) } catch (_: SecurityException) { } }
        oldVolume = null
    }

    fun test() { start(); main.postDelayed(::stop, 3000) }

    private companion object { const val TAG = "guideo-sirene" }
}
