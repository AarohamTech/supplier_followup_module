package com.harmony.callsync.update

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.provider.Settings
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.pm.PackageInfoCompat
import com.harmony.callsync.App
import com.harmony.callsync.AppSettings
import com.harmony.callsync.Perms
import com.harmony.callsync.auth.ServerAuth
import com.harmony.callsync.ui.MainActivity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/**
 * In-app updates from the user's own server:
 *   GET <base>/app/latest   -> {"versionCode", "versionName", "notes", "size", "sha256"}
 *   GET <base>/app/download -> the APK
 * where <base> is the Upload URL without its trailing "/upload".
 * The APK is verified against sha256 and installed with PackageInstaller (the user confirms).
 */
object Updater {

    data class Release(
        val versionCode: Long,
        val versionName: String,
        val notes: String,
        val size: Long,
        val sha256: String,
    )

    sealed interface State {
        data object Idle : State
        data object Checking : State
        data object UpToDate : State
        data class Available(val release: Release) : State
        data class Downloading(val release: Release, val progress: Float) : State
        data class Installing(val release: Release) : State
        data class Error(val message: String, val release: Release? = null) : State
    }

    private val _state = MutableStateFlow<State>(State.Idle)
    val state: StateFlow<State> = _state.asStateFlow()

    private const val TAG = "Updater"
    private const val BACKGROUND_CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000L
    private const val NOTIFICATION_ID = 2001

    private val client = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(2, TimeUnit.MINUTES)
        .build()

    fun currentVersionCode(context: Context): Long =
        PackageInfoCompat.getLongVersionCode(context.packageManager.getPackageInfo(context.packageName, 0))

    fun currentVersionName(context: Context): String =
        context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "?"

    /** Server addresses to try (built-in first), without the /upload path. */
    private fun bases(settings: AppSettings): List<String> =
        settings.uploadUrls.map { it.trim().trimEnd('/').removeSuffix("/upload") }

    /** The address the last successful check used; the download goes to the same one. */
    @Volatile private var goodBase: String? = null

    /** The H-Connect token, or the old shared server token when signed out (see [ServerAuth]). */
    private fun Request.Builder.auth(context: Context) = apply {
        ServerAuth.updateToken(context)?.let { header("Authorization", "Bearer $it") }
    }

    /** GET /app/latest on each address in turn until one answers (network errors try the next). */
    private fun firstReachable(context: Context, bases: List<String>): Pair<String, okhttp3.Response> {
        var error: java.io.IOException? = null
        for (base in bases) {
            try {
                return base to client.newCall(Request.Builder().url("$base/app/latest").get().auth(context).build()).execute()
            } catch (e: java.io.IOException) {
                error = e
            }
        }
        throw error ?: java.io.IOException("No server address")
    }

    /** Asks the server for the newest release. Updates [state] unless [quiet]. */
    suspend fun check(context: Context, quiet: Boolean = false): Release? = withContext(Dispatchers.IO) {
        val settings = AppSettings(context)
        if (!quiet) _state.value = State.Checking
        try {
            val (base, resp) = firstReachable(context, bases(settings))
            goodBase = base
            resp.use { resp ->
                if (resp.code == 404) {
                    if (!quiet) _state.value = State.UpToDate
                    return@withContext null
                }
                if (!resp.isSuccessful) throw IllegalStateException("HTTP ${resp.code}")
                val json = JSONObject(resp.body!!.string())
                val release = Release(
                    versionCode = json.getLong("versionCode"),
                    versionName = json.optString("versionName"),
                    notes = json.optString("notes"),
                    size = json.optLong("size"),
                    sha256 = json.getString("sha256"),
                )
                settings.lastUpdateCheck = System.currentTimeMillis()
                if (release.versionCode > currentVersionCode(context)) {
                    _state.value = State.Available(release)
                    release
                } else {
                    if (!quiet) _state.value = State.UpToDate
                    null
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "Update check failed", e)
            if (!quiet) _state.value = State.Error(if (e is java.io.IOException) "Could not reach the update server. Check the internet connection." else "Could not check for updates (${e.javaClass.simpleName})")
            null
        }
    }

    /** Called from the periodic sync: checks every few hours and notifies once per new version. */
    suspend fun checkInBackground(context: Context) {
        val settings = AppSettings(context)
        if (System.currentTimeMillis() - settings.lastUpdateCheck < BACKGROUND_CHECK_INTERVAL_MS) return
        val release = check(context, quiet = true) ?: return
        if (settings.notifiedVersionCode >= release.versionCode || !Perms.hasNotifications(context)) return
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val notification = NotificationCompat.Builder(context, App.CHANNEL_UPDATES)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setContentTitle("Update available: version ${release.versionName}")
            .setContentText(release.notes.ifBlank { "Tap to install" })
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        context.getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification)
        settings.notifiedVersionCode = release.versionCode
    }

    /** True if Android lets this app install APKs; otherwise opens the settings page to allow it. */
    fun ensureInstallAllowed(context: Context): Boolean {
        if (context.packageManager.canRequestPackageInstalls()) return true
        context.startActivity(
            Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${context.packageName}"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        return false
    }

    suspend fun downloadAndInstall(context: Context, release: Release) = withContext(Dispatchers.IO) {
        val settings = AppSettings(context)
        val base = goodBase ?: bases(settings).first()
        val dir = File(context.cacheDir, "updates").apply { mkdirs() }
        val apk = File(dir, "update.apk")
        try {
            _state.value = State.Downloading(release, 0f)
            val request = Request.Builder().url("$base/app/download").get().auth(context).build()
            val digest = MessageDigest.getInstance("SHA-256")
            client.newCall(request).execute().use { resp ->
                if (!resp.isSuccessful) throw IllegalStateException("Download failed (HTTP ${resp.code})")
                val body = resp.body!!
                val total = body.contentLength().takeIf { it > 0 } ?: release.size
                var done = 0L
                var lastReported = 0f
                body.byteStream().use { input ->
                    apk.outputStream().use { out ->
                        val buffer = ByteArray(64 * 1024)
                        while (true) {
                            val n = input.read(buffer)
                            if (n < 0) break
                            out.write(buffer, 0, n)
                            digest.update(buffer, 0, n)
                            done += n
                            val progress = if (total > 0) (done.toFloat() / total).coerceAtMost(1f) else 0f
                            if (progress - lastReported >= 0.01f) {
                                lastReported = progress
                                _state.value = State.Downloading(release, progress)
                            }
                        }
                    }
                }
            }
            val actual = digest.digest().joinToString("") { "%02x".format(it) }
            if (!actual.equals(release.sha256, ignoreCase = true)) {
                apk.delete()
                throw IllegalStateException("Downloaded file is corrupted (checksum mismatch). Try again.")
            }
            _state.value = State.Installing(release)
            install(context, apk)
        } catch (e: Exception) {
            Log.e(TAG, "Update failed", e)
            _state.value = State.Error(if (e is java.io.IOException) "Download interrupted. Check the internet connection and try again." else (e.message ?: e.javaClass.simpleName), release)
        }
    }

    private fun install(context: Context, apk: File) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            .apply { setAppPackageName(context.packageName) }
        val sessionId = installer.createSession(params)
        installer.openSession(sessionId).use { session ->
            session.openWrite("update.apk", 0, apk.length()).use { out ->
                apk.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            val callback = PendingIntent.getBroadcast(
                context, sessionId,
                Intent(context, InstallResultReceiver::class.java),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,
            )
            session.commit(callback.intentSender)
        }
    }

    internal fun onInstallFailed(message: String) {
        val release = when (val s = _state.value) {
            is State.Installing -> s.release
            else -> null
        }
        _state.value = State.Error(message, release)
    }

    internal fun onInstallCancelled() {
        val release = (state.value as? State.Installing)?.release
        _state.value = if (release != null) State.Available(release) else State.Idle
    }
}
