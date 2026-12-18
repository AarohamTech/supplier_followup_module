package com.harmony.callsync

import android.content.Context
import android.media.MediaScannerConnection
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.harmony.callsync.auth.ServerAuth
import com.harmony.callsync.update.Updater
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/** Scans for new recordings, then uploads everything still pending. */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val ctx = applicationContext
        if (!Perms.hasStorageAccess(ctx)) {
            Log.w(TAG, "No storage access; skipping sync")
            return@withContext Result.failure()
        }

        val scan = RecordingScanner(ctx).scan()
        val db = UploadDb.get(ctx)
        val uploader = Uploader(ctx)
        val settings = AppSettings(ctx)
        val hasServer = settings.serverUrl.isNotBlank()
        val deleteAfterUpload = settings.deleteAfterUpload
        var failures = 0

        // Uploads go out under the user's H-Connect sign-in. Without one, recordings wait on the phone.
        val token = ServerAuth.uploadToken(ctx)
        if (hasServer && token == null && db.pendingUploads(MAX_ATTEMPTS).isNotEmpty()) {
            Log.w(TAG, "Not signed in (or sign-in expired); uploads wait")
            ServerAuth.notifySignInNeeded(ctx)
        }
        if (hasServer && token != null) {
            for (entry in db.pendingUploads(MAX_ATTEMPTS)) {
                if (isStopped) break
                if (!File(entry.path).exists()) {
                    db.markMissing(entry.key)
                    continue
                }
                // Recorded before this app version was installed: never uploaded, left on the phone.
                if (entry.modified < settings.syncFromMillis) {
                    db.markSkipped(entry.key, "Not uploaded: recorded before the app was installed or updated")
                    continue
                }
                val call = CallLogLookup.find(ctx, entry.modified)
                // Folders the user added can hold other audio (voice notes, music, videos): from those,
                // only files that match a call in the call log go up.
                if (call == null && Perms.hasCallLog(ctx) && RecordingSources.onlyInCustomFolder(entry.path, settings)) {
                    db.markSkipped(entry.key, "Not uploaded: no matching call in the call log")
                    Log.i(TAG, "Skipped ${entry.name}: not a call recording")
                    continue
                }
                // Dual-SIM phones: only the SIM(s) the user picked (Profile & settings > SIMs to upload).
                val sim = SimChoice.decide(ctx, call)
                if (sim is SimChoice.Decision.Skip) {
                    db.markSkipped(entry.key, sim.reason)
                    Log.i(TAG, "Skipped ${entry.name}: ${sim.reason}")
                    continue
                }
                when (val outcome = uploader.upload(entry, call, token)) {
                    is Uploader.Outcome.Success -> {
                        if (outcome.verified && deleteAfterUpload) {
                            val deleted = deleteLocalCopy(entry.path)
                            db.markUploaded(
                                entry.key,
                                deletedLocal = deleted,
                                note = if (deleted) null else "Uploaded, but the phone copy could not be deleted",
                                serverId = outcome.serverId,
                            )
                            Log.i(TAG, "Uploaded ${entry.name} (receipt verified, phone copy deleted=$deleted)")
                        } else {
                            db.markUploaded(entry.key, serverId = outcome.serverId)
                            Log.i(TAG, "Uploaded ${entry.name} (kept on phone)")
                        }
                    }
                    is Uploader.Outcome.Failure -> {
                        if (outcome.signInNeeded) {
                            db.markWaiting(entry.key, "Waiting for you to sign in to H-Connect again")
                            ServerAuth.signedOutByServer(ctx)
                            Log.w(TAG, "Server rejected the H-Connect sign-in; signed out, uploads wait")
                            break
                        }
                        if (outcome.temporary) db.markWaiting(entry.key, outcome.message)
                        else db.markFailed(entry.key, outcome.message)
                        failures++
                        Log.w(TAG, "Upload failed for ${entry.name}: ${outcome.message}")
                        // Server unreachable: the rest would fail the same way, so stop and retry later.
                        if (outcome.temporary) break
                    }
                }
            }
        }

        Log.i(TAG, "Sync done: queued=${scan.queued} stillWriting=${scan.stillWriting} failures=$failures")
        if (hasServer) Updater.checkInBackground(ctx) // rate-limited to every few hours
        // Signed out: nothing to retry until the user signs in (the periodic sync picks up from there).
        val needsAnotherPass = (failures > 0 && ServerAuth.uploadToken(ctx) != null) || scan.stillWriting > 0
        // Past MAX_RUN_RETRIES the 15-minute periodic sync takes over, so nothing is lost.
        if (needsAnotherPass && runAttemptCount < MAX_RUN_RETRIES) Result.retry() else Result.success()
    }

    /**
     * Deletes the dialer's recording. Only called after a verified server receipt.
     * Needs "All files access". The media index is refreshed so the file also disappears from
     * the dialer/recorder app (Android 10 does not do this automatically).
     */
    private fun deleteLocalCopy(path: String): Boolean {
        val file = File(path)
        val deleted = try {
            file.delete() || !file.exists()
        } catch (e: SecurityException) {
            Log.w(TAG, "Not allowed to delete $path", e)
            false
        }
        if (deleted) MediaScannerConnection.scanFile(applicationContext, arrayOf(path), null, null)
        return deleted
    }

    companion object {
        private const val TAG = "SyncWorker"
        const val MAX_ATTEMPTS = 10
        private const val MAX_RUN_RETRIES = 8
    }
}
