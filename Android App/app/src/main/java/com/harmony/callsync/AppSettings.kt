package com.harmony.callsync

import android.content.Context
import androidx.core.content.edit
import com.harmony.callsync.auth.Company

/** Small SharedPreferences wrapper for user configuration. */
class AppSettings(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("settings", Context.MODE_PRIVATE)

    /** Upload server: built into the app, never shown or edited (see build.gradle.kts). */
    val serverUrl: String get() = BuildConfig.UPLOAD_URL

    /**
     * Upload addresses to try, in order: the built-in one, then an address saved by an older app
     * version (office network / Tailscale), used only if the built-in one can't be reached.
     */
    val uploadUrls: List<String>
        get() = listOf(BuildConfig.UPLOAD_URL) +
            listOfNotNull(prefs.getString(KEY_URL, null)?.trim()?.takeIf { it.isNotEmpty() && it != BuildConfig.UPLOAD_URL })

    /** The user's own number from Google's Phone Number Hint (when the SIM doesn't report it). */
    var hintNumber: String
        get() = prefs.getString("hint_number", "").orEmpty()
        set(value) = prefs.edit { putString("hint_number", value.trim()) }

    /** The Phone Number Hint was offered once already (shown again only from Profile & settings). */
    var numberHintAsked: Boolean
        get() = prefs.getBoolean("number_hint_asked", false)
        set(value) = prefs.edit { putBoolean("number_hint_asked", value) }

    /**
     * The SIMs whose calls are uploaded (subscription ids, which stay with the SIM card even if it
     * moves slot); null = every SIM. See [SimChoice]. 1.7.3 stored a single id under "sim_filter".
     */
    var simFilterIds: Set<Int>?
        get() {
            prefs.getString(KEY_SIM_FILTER_IDS, null)?.let { s ->
                return s.split(',').mapNotNull { it.trim().toIntOrNull() }.toSet().ifEmpty { null }
            }
            return prefs.getInt(KEY_SIM_FILTER, -1).takeIf { it >= 0 }?.let { setOf(it) }
        }
        set(value) = prefs.edit {
            remove(KEY_SIM_FILTER)
            if (value.isNullOrEmpty()) remove(KEY_SIM_FILTER_IDS) else putString(KEY_SIM_FILTER_IDS, value.sorted().joinToString(","))
        }

    /** What the picked SIMs were called when chosen ("SIM 1 · Jio"), shown if they're later removed. */
    var simFilterLabel: String
        get() = prefs.getString("sim_filter_label", "").orEmpty()
        set(value) = prefs.edit { putString("sim_filter_label", value) }

    /** The one-time "which SIM?" question was shown (dual-SIM phones only). */
    var simChoiceAsked: Boolean
        get() = prefs.getBoolean("sim_choice_asked", false)
        set(value) = prefs.edit { putBoolean("sim_choice_asked", value) }

    var authToken: String
        get() = prefs.getString(KEY_TOKEN, "").orEmpty()
        set(value) = prefs.edit { putString(KEY_TOKEN, value.trim()) }

    var monitoringEnabled: Boolean
        get() = prefs.getBoolean(KEY_ENABLED, false)
        set(value) = prefs.edit { putBoolean(KEY_ENABLED, value) }

    /**
     * Only recordings made at or after this time are uploaded: the moment this app was installed
     * or last updated ([markInstallOrUpdate]). Older recordings on the phone are never uploaded.
     */
    val syncFromMillis: Long
        get() {
            if (!prefs.contains(KEY_SYNC_FROM)) prefs.edit { putLong(KEY_SYNC_FROM, System.currentTimeMillis()) }
            // 1.7.x and earlier could set 0 ("upload older recordings"): no longer allowed.
            return prefs.getLong(KEY_SYNC_FROM, 0L).takeIf { it > 0L } ?: System.currentTimeMillis().also { now ->
                prefs.edit { putLong(KEY_SYNC_FROM, now) }
            }
        }

    /** Called at every app start: a fresh install or a new version moves the cut-off to now. */
    fun markInstallOrUpdate(versionCode: Long) {
        if (prefs.getLong(KEY_CUTOFF_VERSION, -1L) == versionCode && prefs.getLong(KEY_SYNC_FROM, 0L) > 0L) return
        prefs.edit { putLong(KEY_SYNC_FROM, System.currentTimeMillis()); putLong(KEY_CUTOFF_VERSION, versionCode) }
    }

    /** Extra folders (relative to internal storage root), e.g. "MyDialer/Recordings". */
    var customFolders: List<String>
        get() = prefs.getString(KEY_FOLDERS, "").orEmpty()
            .split('\n').map { it.trim() }.filter { it.isNotEmpty() }
        set(value) = prefs.edit {
            putString(KEY_FOLDERS, value.map { it.trim().trim('/') }.filter { it.isNotEmpty() }.distinctBy { it.lowercase() }.joinToString("\n"))
        }

    /**
     * Delete the recording from the phone once the server has confirmed (HTTP 2xx plus a receipt
     * whose size and SHA-256 match the local file) that it stored it. On by default.
     */
    var deleteAfterUpload: Boolean
        get() = prefs.getBoolean(KEY_DELETE_AFTER_UPLOAD, true)
        set(value) = prefs.edit { putBoolean(KEY_DELETE_AFTER_UPLOAD, value) }

    /** Recordings (their UploadDb key) whose call the user deleted: no longer listed on the Calls page. */
    val deletedCallKeys: Set<String>
        get() = prefs.getStringSet("deleted_call_keys", null).orEmpty()

    fun markCallDeleted(key: String) = prefs.edit { putStringSet("deleted_call_keys", deletedCallKeys + key) }

    /** H-Connect server address (no /api path); defaults to the one built into the app. */
    var hconnectBaseUrl: String
        get() = prefs.getString(KEY_HCONNECT_URL, null)?.takeIf { it.isNotBlank() } ?: BuildConfig.HCONNECT_BASE_URL
        set(value) = prefs.edit {
            val v = value.trim().trimEnd('/')
            if (v.isEmpty() || v == BuildConfig.HCONNECT_BASE_URL) remove(KEY_HCONNECT_URL) else putString(KEY_HCONNECT_URL, v)
        }

    /** Company last picked on the sign-in screen, so the next sign-in starts on it. */
    var hconnectCompany: Company
        get() = Company.fromId(prefs.getString(KEY_HCONNECT_COMPANY, null)) ?: Company.DEFAULT
        set(value) = prefs.edit { putString(KEY_HCONNECT_COMPANY, value.id) }

    /** "system" (follow the phone), "light" or "dark". */
    var themeMode: String
        get() = prefs.getString(KEY_THEME, null)?.takeIf { it in listOf("system", "light", "dark") } ?: "system"
        set(value) = prefs.edit { putString(KEY_THEME, value) }

    /** Profile & settings > Notify me. Checked by [com.harmony.callsync.HConnectWatchWorker]. */
    var notifyNewPo: Boolean
        get() = prefs.getBoolean("notify_new_po", true)
        set(value) = prefs.edit { putBoolean("notify_new_po", value) }

    var notifyDateChange: Boolean
        get() = prefs.getBoolean("notify_date_change", true)
        set(value) = prefs.edit { putBoolean("notify_date_change", value) }

    var notifyDailySummary: Boolean
        get() = prefs.getBoolean("notify_daily_summary", false)
        set(value) = prefs.edit { putBoolean("notify_daily_summary", value) }

    /** Newest PO / commitment id already notified (from GET /api/me/summary), so each is announced once. */
    var seenPoId: Long
        get() = prefs.getLong("seen_po_id", -1L)
        set(value) = prefs.edit { putLong("seen_po_id", value) }

    var seenCommitmentId: Long
        get() = prefs.getLong("seen_commitment_id", -1L)
        set(value) = prefs.edit { putLong("seen_commitment_id", value) }

    /** Date (yyyy-MM-dd) the daily task summary was last shown. */
    var dailySummaryDate: String
        get() = prefs.getString("daily_summary_date", "").orEmpty()
        set(value) = prefs.edit { putString("daily_summary_date", value) }

    var lastUpdateCheck: Long
        get() = prefs.getLong(KEY_LAST_UPDATE_CHECK, 0L)
        set(value) = prefs.edit { putLong(KEY_LAST_UPDATE_CHECK, value) }

    /** Highest version we already showed an "update available" notification for. */
    var notifiedVersionCode: Long
        get() = prefs.getLong(KEY_NOTIFIED_VERSION, 0L)
        set(value) = prefs.edit { putLong(KEY_NOTIFIED_VERSION, value) }

    private companion object {
        const val KEY_DELETE_AFTER_UPLOAD = "delete_after_upload"
        // new key: 1.2.0 stored a full placeholder login URL under "hconnect_login_url", now ignored
        const val KEY_HCONNECT_URL = "hconnect_base_url"
        const val KEY_HCONNECT_COMPANY = "hconnect_company"
        const val KEY_LAST_UPDATE_CHECK = "last_update_check"
        const val KEY_NOTIFIED_VERSION = "notified_version_code"
        // Names the values are stored under: changing one makes every phone forget that setting.
        const val KEY_URL = "server_url"
        const val KEY_TOKEN = "auth_token"
        const val KEY_ENABLED = "monitoring_enabled"
        const val KEY_SYNC_FROM = "sync_from_millis"
        const val KEY_CUTOFF_VERSION = "sync_from_version"
        const val KEY_FOLDERS = "custom_folders"
        const val KEY_THEME = "theme_mode"
        const val KEY_SIM_FILTER = "sim_filter"
        const val KEY_SIM_FILTER_IDS = "sim_filter_ids"
    }
}
