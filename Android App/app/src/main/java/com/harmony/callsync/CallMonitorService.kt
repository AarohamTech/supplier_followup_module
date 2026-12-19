package com.harmony.callsync

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.telephony.PhoneStateListener
import android.telephony.TelephonyCallback
import android.telephony.TelephonyManager
import android.util.Log
import androidx.annotation.RequiresApi
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.harmony.callsync.ui.MainActivity

/**
 * Foreground service that listens for call-state changes. When a call that was answered or
 * dialled (OFFHOOK) returns to IDLE, it schedules a sync of the dialer's recording folder.
 */
class CallMonitorService : Service() {

    private lateinit var telephony: TelephonyManager
    private var callback: Any? = null // TelephonyCallback (API 31+) or PhoneStateListener
    private var wasInCall = false

    override fun onCreate() {
        super.onCreate()
        telephony = getSystemService(TelephonyManager::class.java)
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
            ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0
        ServiceCompat.startForeground(this, NOTIFICATION_ID, buildNotification(), type)
        registerCallListener()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        unregisterCallListener()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun onCallStateChanged(state: Int) {
        when (state) {
            TelephonyManager.CALL_STATE_OFFHOOK -> wasInCall = true
            TelephonyManager.CALL_STATE_IDLE -> if (wasInCall) {
                wasInCall = false
                Log.i(TAG, "Call ended; scheduling recording sync")
                SyncScheduler.afterCall(this)
            }
        }
    }

    private fun registerCallListener() {
        if (!Perms.hasPhoneState(this)) {
            Log.w(TAG, "READ_PHONE_STATE not granted; relying on periodic sync only")
            return
        }
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) registerModern() else registerLegacy()
        } catch (e: SecurityException) {
            Log.e(TAG, "Could not listen for call state", e)
        }
    }

    @RequiresApi(Build.VERSION_CODES.S)
    private fun registerModern() {
        val cb = object : TelephonyCallback(), TelephonyCallback.CallStateListener {
            override fun onCallStateChanged(state: Int) = this@CallMonitorService.onCallStateChanged(state)
        }
        telephony.registerTelephonyCallback(ContextCompat.getMainExecutor(this), cb)
        callback = cb
    }

    @Suppress("DEPRECATION")
    private fun registerLegacy() {
        val listener = object : PhoneStateListener() {
            @Deprecated("Deprecated in Java")
            override fun onCallStateChanged(state: Int, phoneNumber: String?) =
                this@CallMonitorService.onCallStateChanged(state)
        }
        telephony.listen(listener, PhoneStateListener.LISTEN_CALL_STATE)
        callback = listener
    }

    @Suppress("DEPRECATION")
    private fun unregisterCallListener() {
        val cb = callback ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && cb is TelephonyCallback) {
            telephony.unregisterTelephonyCallback(cb)
        } else if (cb is PhoneStateListener) {
            telephony.listen(cb, PhoneStateListener.LISTEN_NONE)
        }
        callback = null
    }

    private fun buildNotification(): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, App.CHANNEL_MONITOR)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle("Call recording sync is active")
            .setContentText("New recordings are uploaded after each call")
            .setContentIntent(open)
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }

    companion object {
        private const val TAG = "CallMonitorService"
        private const val NOTIFICATION_ID = 1001

        fun start(context: Context) =
            ContextCompat.startForegroundService(context, Intent(context, CallMonitorService::class.java))

        fun stop(context: Context) {
            context.stopService(Intent(context, CallMonitorService::class.java))
        }
    }
}
