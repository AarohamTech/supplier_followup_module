package com.harmony.callsync

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.harmony.callsync.auth.HConnectApi
import com.harmony.callsync.auth.SessionStore
import com.harmony.callsync.ui.MainActivity
import java.time.LocalDate
import java.time.LocalTime
import java.util.concurrent.TimeUnit

/**
 * "Notify me" (Profile & settings): every 30 minutes, one small request (GET /api/me/summary) and
 * a notification when a new PO waits for approval, a supplier changed a date, or, once a day after
 * 9:00, the task summary. Does nothing while H-Connect has not built the summary endpoint.
 */
class HConnectWatchWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val ctx = applicationContext
        val settings = AppSettings(ctx)
        if (!settings.notifyNewPo && !settings.notifyDateChange && !settings.notifyDailySummary) return Result.success()
        val session = SessionStore(ctx).get()?.takeIf { !it.isExpired() && !it.mustChangePassword } ?: return Result.success()
        val summary = when (val r = HConnectApi.summary(settings.hconnectBaseUrl, session)) {
            is HConnectApi.Result.Ok -> r.value
            else -> return Result.success()
        }

        summary.poNewestId?.let { newest ->
            // The first run only records where we are: no burst of old items.
            if (settings.seenPoId >= 0 && newest > settings.seenPoId && settings.notifyNewPo && summary.poPending > 0) {
                notify(ctx, ID_PO, "New PO to approve",
                    "${summary.poPending} purchase order${if (summary.poPending == 1) "" else "s"} waiting on you", TAB_PO)
            }
            settings.seenPoId = newest
        }
        summary.commitmentsNewestId?.let { newest ->
            if (settings.seenCommitmentId >= 0 && newest > settings.seenCommitmentId && settings.notifyDateChange) {
                notify(ctx, ID_COMMITMENT, "Supplier changed a date",
                    "${summary.commitmentsToReview} date change${if (summary.commitmentsToReview == 1) "" else "s"} to review", TAB_COMMITMENTS)
            }
            settings.seenCommitmentId = newest
        }
        val today = LocalDate.now().toString()
        if (settings.notifyDailySummary && LocalTime.now().hour >= 9 && settings.dailySummaryDate != today) {
            settings.dailySummaryDate = today
            val open = summary.tasksOpen
            if (open != null) {
                notify(ctx, ID_DAILY, "Today's tasks",
                    "$open open · ${summary.tasksDueToday ?: 0} due today · ${summary.tasksOverdue ?: 0} overdue", TAB_TASKS)
            }
        }
        return Result.success()
    }

    companion object {
        const val CHANNEL = "hconnect"
        private const val WORK = "hconnect-watch"
        private const val ID_PO = 3101
        private const val ID_COMMITMENT = 3102
        private const val ID_DAILY = 3103
        const val EXTRA_TAB = "open_tab"
        const val TAB_PO = "po"
        const val TAB_COMMITMENTS = "commitments"
        const val TAB_TASKS = "tasks"

        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<HConnectWatchWorker>(30, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(WORK, ExistingPeriodicWorkPolicy.KEEP, request)
        }

        private fun notify(ctx: Context, id: Int, title: String, text: String, tab: String) {
            if (!Perms.hasNotifications(ctx)) return
            val open = PendingIntent.getActivity(
                ctx, id, Intent(ctx, MainActivity::class.java).putExtra(EXTRA_TAB, tab)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val n = NotificationCompat.Builder(ctx, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_notify_more)
                .setContentTitle(title).setContentText(text)
                .setContentIntent(open).setAutoCancel(true).build()
            ctx.getSystemService(NotificationManager::class.java).notify(id, n)
        }
    }
}
