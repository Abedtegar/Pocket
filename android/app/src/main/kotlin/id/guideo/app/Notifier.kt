package id.guideo.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.RingtoneManager
import id.guideo.core.Alarm
import id.guideo.core.PanicState

class Notifier(private val context: Context) {
    private val nm = context.getSystemService(NotificationManager::class.java)

    init {
        val sound = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
        fun channel(id: String, name: String, importance: Int, setup: NotificationChannel.() -> Unit = {}) =
            nm.createNotificationChannel(NotificationChannel(id, name, importance).apply(setup))
        channel(ALARM, "Alarm", NotificationManager.IMPORTANCE_HIGH) {
            description = "Panic, senjata, teriakan, detak jantung, dan perangkat terputus. Memakai volume alarm."
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM), sound)
            enableVibration(true)
            vibrationPattern = longArrayOf(0, 600, 300, 600)
            lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        }
        channel(QUIET, "Alarm saat aplikasi terbuka", NotificationManager.IMPORTANCE_LOW)
        channel(LINK, "Sambungan dan panggilan darurat", NotificationManager.IMPORTANCE_DEFAULT)
        channel(SERVICE, "GUIDEO aktif", NotificationManager.IMPORTANCE_MIN)
    }

    private fun builder(channel: String, title: String, text: String): Notification.Builder {
        val open = Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        return Notification.Builder(context, channel).setSmallIcon(R.drawable.ic_stat).setContentTitle(title)
            .setContentText(text.substringBefore("\n")).setStyle(Notification.BigTextStyle().bigText(text))
            .setColor(context.getColor(R.color.biru))
            .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE))
    }

    /** [quiet]: dashboard sedang terlihat dan sudah menampilkan pop-up, jadi notifikasinya tanpa suara. */
    fun alarm(a: Alarm, quiet: Boolean) {
        val title = if (a.missed) "${a.title} (terlewat)" else a.title
        val n = builder(if (quiet) QUIET else ALARM, title, a.body).setCategory(Notification.CATEGORY_ALARM)
            .setAutoCancel(true).build()
        // panic berbunyi terus sampai dibuka
        if (a.severity >= 3 && !quiet) n.flags = n.flags or Notification.FLAG_INSISTENT
        nm.notify(a.id, ID_ALARM, n)
    }

    fun handled(id: String) {
        if (id != "*") return nm.cancel(id, ID_ALARM)
        nm.activeNotifications.filter { it.id == ID_ALARM }.forEach { nm.cancel(it.tag, ID_ALARM) }
    }

    fun service(text: String): Notification = builder(SERVICE, "GUIDEO aktif", text).setOngoing(true).build()
    fun updateService(text: String) = nm.notify(ID_SERVICE, service(text))

    /** HP anak: hasil panggilan darurat, supaya terlihat walau aplikasi lain sedang dibuka. */
    fun panic(s: PanicState) = when (s) {
        PanicState.Sending -> {}
        PanicState.Delivered -> nm.notify(ID_PANIC, builder(LINK, "Panggilan darurat diterima vest", "Orang tua sedang diberi tahu.").setAutoCancel(true).build())
        is PanicState.Retrying -> nm.notify(ID_PANIC, builder(LINK, "Panggilan darurat BELUM terkirim", "Mencoba lagi… Telepon orang tua atau cari orang dewasa.").setOnlyAlertOnce(true).build())
        is PanicState.Failed -> nm.notify(ID_PANIC, builder(LINK, "Panggilan darurat GAGAL", "Telepon orang tua atau cari orang dewasa.").build())
    }

    fun linkLost(text: String) = nm.notify(ID_LINK, builder(LINK, "Alarm tidak bisa diterima", text).build())
    fun linkOk() = nm.cancel(ID_LINK)

    companion object {
        const val ID_SERVICE = 1
        private const val ID_ALARM = 2
        private const val ID_LINK = 3
        private const val ID_PANIC = 4
        private const val ALARM = "alarm"
        private const val QUIET = "alarm_senyap"
        private const val LINK = "sambungan"
        private const val SERVICE = "layanan"
    }
}
