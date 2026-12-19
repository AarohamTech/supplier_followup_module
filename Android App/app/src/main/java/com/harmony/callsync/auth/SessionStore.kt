package com.harmony.callsync.auth

import android.content.Context
import androidx.core.content.edit
import org.json.JSONObject

/** The signed-in H-Connect user (from POST /api/auth/mobile/login, refreshed by GET /api/auth/me). */
data class Session(
    val accessToken: String,
    /** Epoch millis when the token expires (login's expires_in; 7 days by default). No refresh token exists. */
    val expiresAt: Long?,
    val username: String,
    val displayName: String?,
    /** H-Connect's numeric user id, as text. */
    val userId: String?,
    val email: String? = null,
    /** employee, admin, manager, user, viewer (suppliers are refused at sign-in). */
    val role: String? = null,
    /** H-Connect gave a temporary password: the user must change it before anything else. */
    val mustChangePassword: Boolean = false,
    val signedInAt: Long,
    val company: Company? = null,
) {
    val label: String get() = displayName?.takeIf { it.isNotBlank() } ?: username

    /** True a minute before the real expiry, so an upload never starts with a token about to lapse. */
    fun isExpired(now: Long = System.currentTimeMillis()): Boolean = expiresAt != null && now >= expiresAt - 60_000
}

/** Persists the session encrypted (see [SecureStore]) in private app storage. */
class SessionStore(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("session", Context.MODE_PRIVATE)

    fun get(): Session? {
        if (prefs.contains(OLD_KEY)) prefs.edit { remove(OLD_KEY) }
        val encrypted = prefs.getString(KEY, null) ?: return null
        val json = SecureStore.decrypt(encrypted)?.let { runCatching { JSONObject(it) }.getOrNull() }
        if (json == null) {
            clear() // undecryptable: force a fresh sign-in
            return null
        }
        return Session(
            accessToken = json.getString("accessToken"),
            expiresAt = json.optLong("expiresAt", 0L).takeIf { it > 0 },
            username = json.optString("username"),
            displayName = json.optString("displayName").ifBlank { null },
            userId = json.optString("userId").ifBlank { null },
            email = json.optString("email").ifBlank { null },
            role = json.optString("role").ifBlank { null },
            mustChangePassword = json.optBoolean("mustChangePassword", false),
            signedInAt = json.optLong("signedInAt"),
            company = Company.fromId(json.optString("company")),
        )
    }

    fun save(session: Session) {
        val json = JSONObject()
            .put("accessToken", session.accessToken)
            .put("expiresAt", session.expiresAt ?: 0L)
            .put("username", session.username)
            .put("displayName", session.displayName ?: "")
            .put("userId", session.userId ?: "")
            .put("email", session.email ?: "")
            .put("role", session.role ?: "")
            .put("mustChangePassword", session.mustChangePassword)
            .put("signedInAt", session.signedInAt)
            .put("company", session.company?.id ?: "")
        prefs.edit { putString(KEY, SecureStore.encrypt(json.toString())) }
    }

    fun clear() = prefs.edit { remove(KEY) }

    private companion object {
        // Sessions from 1.2.0 (provisional sign-in contract) are dropped: everyone signs in once more.
        const val KEY = "session_v2"
        const val OLD_KEY = "session_v1"
    }
}
