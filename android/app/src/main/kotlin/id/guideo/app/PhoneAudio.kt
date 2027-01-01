package id.guideo.app

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.os.Build
import android.util.Log
import id.guideo.core.CallAudio
import id.guideo.core.Ulaw
import kotlin.concurrent.thread

/**
 * Mikrofon dan speaker HP anak selama panggilan darurat: 16 kHz mono, speaker keras, peredam gema bawaan HP.
 * [onMuted]: Android membisukan mikrofon, misalnya karena aplikasi hidup lagi dari latar belakang dan belum dibuka.
 */
class PhoneAudio(private val context: Context, private val onMuted: (Boolean) -> Unit) : CallAudio {
    private val am = context.getSystemService(AudioManager::class.java)
    private var listening = false
    private var muted = false               // hanya disentuh thread mikrofon
    private var track: AudioTrack? = null
    private var inCall = false
    @Volatile private var send: ((ByteArray) -> Unit)? = null

    @Synchronized
    override fun mic(send: ((ByteArray) -> Unit)?) {
        this.send = send
        if (send == null || listening) return           // thread-nya berhenti sendiri paling lama satu potongan lagi
        listening = true
        thread(name = "mikrofon") { listen() }
    }

    private fun listen() {
        android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_URGENT_AUDIO)
        while (true) {
            openMic()?.let(::read)
            synchronized(this) {
                if (send == null) { listening = false; mute(false); return }
            }
            Thread.sleep(500)           // dibisukan, sedang dipakai aplikasi lain, atau izinnya belum ada: coba lagi
        }
    }

    private fun mute(on: Boolean) {
        if (on != muted) { muted = on; onMuted(on) }
    }

    /** Sampai panggilan selesai, atau mikrofonnya dibisukan: rekaman yang dimulai bisu tetap bisu, jadi harus dibuka ulang. */
    private fun read(r: AudioRecord) {
        val echo = if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(r.audioSessionId)?.apply { enabled = true } else null
        try {
            r.startRecording()
            val buf = ShortArray(FRAME)
            var frames = 0
            while (true) {
                val n = r.read(buf, 0, FRAME)
                val send = send
                if (n <= 0 || send == null) return
                if (Build.VERSION.SDK_INT >= 29 && ++frames % CHECK == 0) r.activeRecordingConfiguration?.let { mute(it.isClientSilenced) }
                if (!muted) send(Ulaw.encode(buf, n))       // hening tidak dikirim, supaya vest memakai mikrofonnya sendiri
                else if (frames >= REOPEN) return
            }
        } finally {
            echo?.release()
            r.release()
        }
    }

    @SuppressLint("MissingPermission")
    private fun openMic(): AudioRecord? {
        synchronized(this) {
            if (send == null || !context.has(Manifest.permission.RECORD_AUDIO)) return null
            enterCall()
        }
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val r = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(min, FRAME * 2 * 10))
        if (r.state == AudioRecord.STATE_INITIALIZED) return r
        r.release()
        Log.w(TAG, "mikrofon tidak bisa dibuka")
        return null
    }

    @Synchronized
    override fun play(ulaw: ByteArray) {
        val t = track ?: newTrack().also { track = it }
        val pcm = Ulaw.decode(ulaw)
        t.write(pcm, 0, pcm.size, AudioTrack.WRITE_NON_BLOCKING)   // penuh = suara menumpuk: sisanya dibuang supaya tetap langsung
    }

    private fun newTrack(): AudioTrack {
        enterCall()
        return AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
            .setBufferSizeInBytes(RATE * 2 / 2).build().apply { play() }        // 0,5 s
    }

    /** Suara keluar dari speaker, bukan dari lubang telinga, dengan volume penuh. */
    private fun enterCall() {
        if (inCall) return
        inCall = true
        am.mode = AudioManager.MODE_IN_COMMUNICATION
        if (Build.VERSION.SDK_INT >= 31) {
            am.availableCommunicationDevices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }?.let(am::setCommunicationDevice)
        } else @Suppress("DEPRECATION") { am.isSpeakerphoneOn = true }
        try {
            am.setStreamVolume(AudioManager.STREAM_VOICE_CALL, am.getStreamMaxVolume(AudioManager.STREAM_VOICE_CALL), 0)
        } catch (e: SecurityException) { Log.w(TAG, "volume", e) }
    }

    @Synchronized
    override fun stop() {
        mic(null)
        track?.run { pause(); flush(); release() }
        track = null
        if (!inCall) return
        inCall = false
        if (Build.VERSION.SDK_INT >= 31) am.clearCommunicationDevice() else @Suppress("DEPRECATION") { am.isSpeakerphoneOn = false }
        am.mode = AudioManager.MODE_NORMAL
    }

    private companion object { const val TAG = "guideo-suara"; const val RATE = 16_000
        const val FRAME = 320       // 20 ms
        const val CHECK = 25        // tiap 0,5 detik
        const val REOPEN = 150      // 3 detik
    }
}
