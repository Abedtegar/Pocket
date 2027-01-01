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

/** Mikrofon dan speaker HP anak selama panggilan darurat: 16 kHz mono, speaker keras, peredam gema bawaan HP. */
class PhoneAudio(private val context: Context) : CallAudio {
    private val am = context.getSystemService(AudioManager::class.java)
    private var record: AudioRecord? = null
    private var track: AudioTrack? = null
    private var inCall = false
    @Volatile private var send: ((ByteArray) -> Unit)? = null

    @Synchronized
    override fun mic(send: ((ByteArray) -> Unit)?) {
        this.send = send
        if (send == null) {
            record?.let { it.stop() }          // thread pembacanya melepaskannya
            record = null
        } else if (record == null && context.has(Manifest.permission.RECORD_AUDIO)) startMic()
    }

    @SuppressLint("MissingPermission")
    private fun startMic() {
        enterCall()
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val r = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(min, FRAME * 2 * 10))
        if (r.state != AudioRecord.STATE_INITIALIZED) { r.release(); Log.w(TAG, "mikrofon tidak bisa dibuka"); return }
        val echo = if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(r.audioSessionId)?.apply { enabled = true } else null
        r.startRecording()
        record = r
        thread(name = "mikrofon") {
            android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_URGENT_AUDIO)
            val buf = ShortArray(FRAME)
            while (r.recordingState == AudioRecord.RECORDSTATE_RECORDING) {
                val n = r.read(buf, 0, FRAME)
                if (n <= 0) break
                send?.invoke(Ulaw.encode(buf, n))
            }
            echo?.release()
            r.release()
        }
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

    private companion object { const val TAG = "guideo-suara"; const val RATE = 16_000; const val FRAME = 320 }
}
