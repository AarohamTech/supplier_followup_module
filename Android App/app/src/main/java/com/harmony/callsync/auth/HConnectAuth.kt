package com.harmony.callsync.auth

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * H-Connect's mobile sign-in API (H-Connect doc "Mobile (Android) Auth API"), base URL e.g.
 * https://h-connect.harmonytech.in :
 *
 *   POST /api/auth/mobile/login     {"username" | "email", "password", "company": "101"|"102"}
 *                                   -> {access_token, token_type, expires_in (s, 7 days), user{...}, company{...}}
 *   GET  /api/auth/me               Bearer token -> the user object; 401 = expired or deactivated
 *   POST /api/auth/change-password  {"current_password", "new_password" (8-128 chars)} -> {"ok": true}
 *
 * No refresh token: when the token runs out the user signs in again.
 * Supplier accounts are refused here (the upload server refuses them too).
 */
object HConnectAuth {

    sealed interface Result<out T> {
        data class Success<T>(val value: T) : Result<T>
        data class Failure(val message: String) : Result<Nothing>
    }

    /** Result of checking a stored token. */
    enum class Check { VALID, INVALID, UNREACHABLE }

    /** Roles allowed to use the call-recording app: internal employees and staff. */
    private val ALLOWED_ROLES = setOf("employee", "admin", "manager", "user", "viewer")

    private val JSON = "application/json; charset=utf-8".toMediaType()

    private val client = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    suspend fun login(baseUrl: String, company: Company, login: String, password: String): Result<Session> =
        withContext(Dispatchers.IO) {
            val body = JSONObject()
                // Employees sign in by username, staff and suppliers by email.
                .put(if ("@" in login) "email" else "username", login)
                .put("password", password)
                .put("company", company.id)
            val request = try {
                Request.Builder().url(api(baseUrl, "auth/mobile/login"))
                    .post(body.toString().toRequestBody(JSON)).header("Accept", "application/json").build()
            } catch (e: IllegalArgumentException) {
                return@withContext Result.Failure("The H-Connect server address is not valid")
            }
            try {
                client.newCall(request).execute().use { resp ->
                    val json = runCatching { JSONObject(resp.body?.string().orEmpty()) }.getOrNull()
                    if (!resp.isSuccessful) {
                        return@withContext Result.Failure(
                            when (resp.code) {
                                401 -> "Incorrect username or password, or the account is deactivated"
                                422 -> if ("@" in login) "That email address is not valid" else "Enter your username and password"
                                404 -> "Sign-in address not found (HTTP 404). Check the H-Connect server address."
                                429 -> "Too many attempts. Wait a minute and try again."
                                in 500..599 -> "H-Connect is having trouble (HTTP ${resp.code}). Try again shortly."
                                else -> detail(json) ?: "Sign-in failed (HTTP ${resp.code})"
                            }
                        )
                    }
                    val token = json?.optString("access_token").orEmpty()
                    val user = json?.optJSONObject("user")
                    if (token.isBlank() || user == null) return@withContext Result.Failure("Unexpected reply from H-Connect")

                    val role = user.str("role")
                    if (role !in ALLOWED_ROLES) {
                        return@withContext Result.Failure(
                            if (role == "supplier") "Supplier accounts can't use this app. Sign in with your Harmony staff or employee account."
                            else "This H-Connect account type ($role) can't use this app."
                        )
                    }
                    val expiresIn = json.optLong("expires_in", 0L).takeIf { it > 0 }
                    val companyCode = json.optJSONObject("company")?.optString("code")
                    Result.Success(
                        sessionFrom(
                            user, token,
                            expiresAt = expiresIn?.let { System.currentTimeMillis() + it * 1000 },
                            company = Company.fromId(companyCode) ?: company,
                            fallbackLogin = login,
                        )
                    )
                }
            } catch (e: IOException) {
                Result.Failure("Can't reach H-Connect. Check your internet connection.")
            }
        }

    /**
     * Asks H-Connect whether [session]'s token still works and returns the refreshed session.
     * INVALID = expired, deactivated or no longer allowed: sign the user out. UNREACHABLE = offline:
     * keep the session (uploads find out on their own).
     */
    suspend fun check(baseUrl: String, session: Session): Pair<Check, Session?> = withContext(Dispatchers.IO) {
        if (session.isExpired()) return@withContext Check.INVALID to null
        try {
            val request = Request.Builder().url(api(baseUrl, "auth/me"))
                .header("Authorization", "Bearer ${session.accessToken}").header("Accept", "application/json").build()
            client.newCall(request).execute().use { resp ->
                when {
                    resp.code == 401 || resp.code == 403 -> Check.INVALID to null
                    !resp.isSuccessful -> Check.UNREACHABLE to session
                    else -> {
                        val user = runCatching { JSONObject(resp.body?.string().orEmpty()) }.getOrNull()
                            ?: return@use Check.UNREACHABLE to session
                        if (user.str("role") !in ALLOWED_ROLES || !user.optBoolean("is_active", true)) {
                            return@use Check.INVALID to null
                        }
                        Check.VALID to sessionFrom(user, session.accessToken, session.expiresAt, session.company,
                            session.username).copy(signedInAt = session.signedInAt)
                    }
                }
            }
        } catch (e: IllegalArgumentException) {
            Check.UNREACHABLE to session
        } catch (e: IOException) {
            Check.UNREACHABLE to session
        }
    }

    suspend fun changePassword(baseUrl: String, session: Session, current: String, new: String): Result<Unit> =
        withContext(Dispatchers.IO) {
            if (new.length !in 8..128) return@withContext Result.Failure("The new password must be 8 to 128 characters")
            val body = JSONObject().put("current_password", current).put("new_password", new)
            try {
                val request = Request.Builder().url(api(baseUrl, "auth/change-password"))
                    .header("Authorization", "Bearer ${session.accessToken}")
                    .post(body.toString().toRequestBody(JSON)).build()
                client.newCall(request).execute().use { resp ->
                    val json = runCatching { JSONObject(resp.body?.string().orEmpty()) }.getOrNull()
                    when {
                        resp.isSuccessful -> Result.Success(Unit)
                        resp.code == 400 -> Result.Failure(detail(json) ?: "Current password is incorrect")
                        resp.code == 401 -> Result.Failure("Your sign-in has expired. Sign in again.")
                        resp.code == 422 -> Result.Failure("The new password is not allowed (8 to 128 characters)")
                        else -> Result.Failure(detail(json) ?: "Could not change the password (HTTP ${resp.code})")
                    }
                }
            } catch (e: IllegalArgumentException) {
                Result.Failure("The H-Connect server address is not valid")
            } catch (e: IOException) {
                Result.Failure("Can't reach H-Connect. Check your internet connection.")
            }
        }

    /**
     * POST /api/auth/switch-company: H-Connect returns a new token (same shape as sign-in) for the
     * other company. Staff and employees only; a token from mobile sign-in stays a 7-day token.
     */
    suspend fun switchCompany(baseUrl: String, session: Session, company: Company): Result<Session> =
        withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder().url(api(baseUrl, "auth/switch-company"))
                    .header("Authorization", "Bearer ${session.accessToken}").header("Accept", "application/json")
                    .post(JSONObject().put("company", company.id).toString().toRequestBody(JSON)).build()
                client.newCall(request).execute().use { resp ->
                    val json = runCatching { JSONObject(resp.body?.string().orEmpty()) }.getOrNull()
                    when {
                        resp.code == 401 -> Result.Failure("Your sign-in has expired. Sign in again.")
                        resp.code == 403 -> Result.Failure("Your account can't switch company")
                        resp.code == 400 -> Result.Failure(detail(json) ?: "That company isn't available")
                        !resp.isSuccessful -> Result.Failure(detail(json) ?: "Could not switch company (HTTP ${resp.code})")
                        else -> {
                            val token = json?.optString("access_token").orEmpty()
                            val user = json?.optJSONObject("user")
                            if (token.isBlank() || user == null) return@use Result.Failure("Unexpected reply from H-Connect")
                            val expiresIn = json.optLong("expires_in", 0L).takeIf { it > 0 }
                            val code = json.optJSONObject("company")?.optString("code")
                            Result.Success(
                                sessionFrom(user, token, expiresIn?.let { System.currentTimeMillis() + it * 1000 } ?: session.expiresAt,
                                    Company.fromId(code) ?: company, session.username).copy(signedInAt = session.signedInAt)
                            )
                        }
                    }
                }
            } catch (e: IllegalArgumentException) {
                Result.Failure("The H-Connect server address is not valid")
            } catch (e: IOException) {
                Result.Failure("Can't reach H-Connect. Check your internet connection.")
            }
        }

    private fun sessionFrom(user: JSONObject, token: String, expiresAt: Long?, company: Company?, fallbackLogin: String) =
        Session(
            accessToken = token,
            expiresAt = expiresAt,
            username = user.str("username") ?: user.str("email") ?: fallbackLogin,
            displayName = user.str("full_name"),
            userId = user.str("id"),
            email = user.str("email"),
            role = user.str("role"),
            mustChangePassword = user.optBoolean("must_change_password", false),
            signedInAt = System.currentTimeMillis(),
            company = company,
        )

    /** org.json's optString turns a JSON null into the text "null"; this gives a real null instead. */
    private fun JSONObject.str(key: String): String? =
        if (!has(key) || isNull(key)) null else opt(key).toString().trim().ifBlank { null }

    private fun api(baseUrl: String, path: String) = baseUrl.trim().trimEnd('/') + "/api/" + path

    /** H-Connect errors are {"detail": "..."}; for validation errors detail is a list, so skip those. */
    private fun detail(json: JSONObject?): String? = (json?.opt("detail") as? String)?.takeIf { it.isNotBlank() }
}
