package com.harmony.callsync.update

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.util.Log
import androidx.core.content.IntentCompat

/** Receives PackageInstaller results: shows the system confirm dialog, or reports failures. */
class InstallResultReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_INTENT, Intent::class.java)
                if (confirm != null) {
                    confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    context.startActivity(confirm)
                }
            }
            PackageInstaller.STATUS_SUCCESS -> Log.i(TAG, "Update installed")
            PackageInstaller.STATUS_FAILURE_ABORTED -> Updater.onInstallCancelled()
            PackageInstaller.STATUS_FAILURE_CONFLICT, PackageInstaller.STATUS_FAILURE_INCOMPATIBLE ->
                Updater.onInstallFailed(
                    "This update is signed with a different key than the installed app. " +
                        "Uninstall the app once and install it from the server link."
                )
            else -> Updater.onInstallFailed("Install failed: ${message ?: "status $status"}")
        }
    }

    private companion object {
        const val TAG = "InstallResultReceiver"
    }
}
