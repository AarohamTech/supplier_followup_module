package com.harmony.callsync

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        val channel = NotificationChannel(CHANNEL_MONITOR, "Call monitoring", NotificationManager.IMPORTANCE_LOW).apply {
            description = "Shown while the app watches for finished calls"
        }
        val updates = NotificationChannel(CHANNEL_UPDATES, "App updates", NotificationManager.IMPORTANCE_DEFAULT).apply {
            description = "Tells you when a new version is available from your server"
        }
        val account = NotificationChannel(CHANNEL_ACCOUNT, "Sign-in", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Tells you when you need to sign in to H-Connect again so uploads can continue"
        }
        val hconnect = NotificationChannel(HConnectWatchWorker.CHANNEL, "POs, dates and tasks", NotificationManager.IMPORTANCE_DEFAULT).apply {
            description = "New POs to approve, supplier date changes and the daily task summary (Profile & settings > Notify me)"
        }
        getSystemService(NotificationManager::class.java).createNotificationChannels(listOf(channel, updates, account, hconnect))
        HConnectWatchWorker.schedule(this)
        // Only recordings made from this install / update on are uploaded.
        AppSettings(this).markInstallOrUpdate(BuildConfig.VERSION_CODE.toLong())
    }

    companion object {
        const val CHANNEL_MONITOR = "monitor"
        const val CHANNEL_UPDATES = "updates"
        const val CHANNEL_ACCOUNT = "account"
    }
}
