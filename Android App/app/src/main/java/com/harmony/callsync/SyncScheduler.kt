package com.harmony.callsync

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

object SyncScheduler {
    private const val WORK_ONCE = "sync-once"
    private const val WORK_LATE = "sync-late"
    private const val WORK_PERIODIC = "sync-periodic"

    private val constraints = Constraints.Builder()
        .setRequiredNetworkType(NetworkType.CONNECTED)
        .build()

    /**
     * Called when a call ends: a quick pass, plus a later sweep that also catches slow dialers
     * (e.g. MIUI) and files that appeared while an earlier pass was already running.
     * KEEP avoids stacking duplicate runs: a pass that is still queued will scan anyway.
     */
    fun afterCall(context: Context) {
        enqueue(context, WORK_ONCE, ExistingWorkPolicy.KEEP, delaySec = 8)
        enqueue(context, WORK_LATE, ExistingWorkPolicy.REPLACE, delaySec = 90)
    }

    /** Manual "Sync now": replaces any queued/backed-off pass so it runs immediately. */
    fun syncNow(context: Context) =
        enqueue(context, WORK_ONCE, ExistingWorkPolicy.REPLACE, delaySec = 0)

    /** Safety net: catches anything missed while the service was not running. */
    fun schedulePeriodic(context: Context) {
        val request = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES)
            .setConstraints(constraints)
            .build()
        WorkManager.getInstance(context)
            .enqueueUniquePeriodicWork(WORK_PERIODIC, ExistingPeriodicWorkPolicy.KEEP, request)
    }

    fun cancelPeriodic(context: Context) {
        WorkManager.getInstance(context).cancelUniqueWork(WORK_PERIODIC)
    }

    private fun enqueue(context: Context, name: String, policy: ExistingWorkPolicy, delaySec: Long) {
        val request = OneTimeWorkRequestBuilder<SyncWorker>()
            .setInitialDelay(delaySec, TimeUnit.SECONDS)
            .setConstraints(constraints)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(name, policy, request)
    }
}
