package nse.research.agent.notify

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import nse.research.agent.MainActivity
import nse.research.agent.R
import nse.research.agent.data.NotificationRow

object AlertNotifier {
    const val CHANNEL_ID = "primary_paper_alerts"

    fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = context.getSystemService(NotificationManager::class.java)
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Primary paper alerts",
            NotificationManager.IMPORTANCE_DEFAULT,
        ).apply {
            description = "Primary S1/S2 paper ideas only. No order will be placed."
        }
        manager.createNotificationChannel(channel)
    }

    fun showIfNew(context: Context, rows: List<NotificationRow>, lastSeenId: Int): Int {
        val fresh = rows.filter { row ->
            val id = row.notificationId ?: return@filter false
            id > lastSeenId && row.status in setOf("logged", "sent", "fcm_sent")
        }
        var newest = lastSeenId
        fresh.forEach { row ->
            val id = row.notificationId ?: return@forEach
            newest = maxOf(newest, id)
            post(context, row)
        }
        return newest
    }

    private fun post(context: Context, row: NotificationRow) {
        val card = row.payload
        val title = "${row.symbol ?: card?.symbol ?: "Signal"} ${card?.side ?: "BUY"} paper"
        val body = buildString {
            append("entry ${card?.plannedEntry ?: "—"}  ")
            append("stop ${card?.stop ?: "—"}  ")
            append("T1 ${card?.t1 ?: "—"}  ")
            append("expiry ${card?.signalExpiry ?: "—"}. ")
            append(card?.lockScreenFooter ?: "No order will be placed.")
        }
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            card?.evaluationId?.let { putExtra("evaluation_id", it) }
        }
        val pending = PendingIntent.getActivity(
            context,
            row.notificationId ?: 0,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_launcher)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        try {
            NotificationManagerCompat.from(context).notify(row.notificationId ?: 1, notification)
        } catch (_: SecurityException) {
            // Permission denied. Dashboard still works.
        }
    }
}
