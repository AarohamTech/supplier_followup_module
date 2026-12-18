package com.harmony.callsync.auth

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import com.harmony.callsync.App
import com.harmony.callsync.AppSettings
import com.harmony.callsync.Perms
import com.harmony.callsync.ui.MainActivity

/**
 * Which token goes to our upload server.
 *
 * Uploads use the signed-in user's H-Connect token: the server checks it with H-Connect and records
 * who sent each call. No valid sign-in = no uploads (recordings wait on the phone) and a notification
 * asks the user to sign in again; the token lasts 7 days and cannot be refreshed.
 *
 * Update checks also accept the old shared server token, so a phone that is signed out can still
 * receive a fixed app version.
 */
object ServerAuth {
    private const val NOTIFICATION_ID = 3001

    /** The H-Connect token for uploads, or null when the user must sign in (again). */
    fun uploadToken(context: Context): String? =
        SessionStore(context).get()?.takeIf { !it.isExpired() && !it.mustChangePassword }?.accessToken

    fun updateToken(context: Context): String? =
        uploadToken(context) ?: AppSettings(context).authToken.takeIf { it.isNotBlank() }

    /** The upload server says the token is no longer good (expired, deactivated, not allowed). */
    fun signedOutByServer(context: Context) {
        SessionStore(context).clear()
        notifySignInNeeded(context)
    }

    fun notifySignInNeeded(context: Context) {
        if (!Perms.hasNotifications(context)) return
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val notification = NotificationCompat.Builder(context, App.CHANNEL_ACCOUNT)
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setContentTitle("Sign in to H-Connect again")
            .setContentText("Call recordings are waiting on this phone and will upload after you sign in.")
            .setStyle(
                NotificationCompat.BigTextStyle().bigText(
                    "Your H-Connect sign-in has ended. Call recordings are kept on this phone and will " +
                        "upload as soon as you sign in again."
                )
            )
            .setContentIntent(open)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .build()
        context.getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification)
    }

    fun clearSignInNotice(context: Context) {
        context.getSystemService(NotificationManager::class.java).cancel(NOTIFICATION_ID)
    }
}
