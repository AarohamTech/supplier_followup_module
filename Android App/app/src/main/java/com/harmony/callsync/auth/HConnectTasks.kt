package com.harmony.callsync.auth

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.concurrent.TimeUnit

/**
 * H-Connect "My Tasks" API (read-only): GET /api/me/tasks with the user's sign-in token.
 * H-Connect decides whose tasks from the token alone: assigned to, created/assigned by, or watched
 * by this user; open tasks only (admins also get DONE), sorted by due date.
 */
object HConnectTasks {

    data class Task(
        val id: Long,
        val title: String,
        val description: String?,
        val status: String,
        val priority: String?,
        /** GREEN, YELLOW, RED, BLACK (critical). */
        val signal: String?,
        val source: String?,
        val supplierName: String?,
        val poNumber: String?,
        val material: String?,
        val assignedTo: String?,
        val assignedBy: String?,
        val progress: Int?,
        val due: Instant?,
        val assignedToUserId: String? = null,
        val watchers: List<String> = emptyList(),
        val escalationLevel: Int = 0,
        val created: Instant? = null,
        val commentsCount: Int = 0,
        val attachmentCount: Int = 0,
        val aiSummary: String? = null,
        val hasMail: Boolean = false,
        /** Tasks made from a recorded call (task_source CALL): the call they came from, else null. */
        val sourceCall: SourceCall? = null,
        val aiConfidence: Double? = null,
        val aiEvidence: String? = null,
        /** AI was unsure: show as "Check before acting". */
        val aiReviewSuggested: Boolean = false,
    ) {
        val fromCall: Boolean get() = sourceCall != null || source.equals("CALL", ignoreCase = true)
        val isDone: Boolean get() = status.equals("DONE", ignoreCase = true)
        /** A date-only due date (midnight UTC) is overdue once that day is over, not from midnight. */
        fun isOverdue(now: Instant = Instant.now()): Boolean = !isDone && due != null && (
            if (due.atOffset(ZoneOffset.UTC).toLocalTime() == java.time.LocalTime.MIDNIGHT)
                dueDate(due).isBefore(now.atZone(java.time.ZoneId.systemDefault()).toLocalDate())
            else due.isBefore(now)
            )
        /** Due today in the phone's time zone (a date-only due date counts by its own date). */
        fun isDueToday(today: java.time.LocalDate = java.time.LocalDate.now()): Boolean =
            !isDone && due != null && dueDate(due) == today
    }

    /** The call a task came from (H-Connect's source_call). */
    data class SourceCall(
        val callId: Long,
        val externalRef: String?,
        val contactName: String?,
        val phoneNumber: String?,
        val startedAt: Instant?,
        val summary: String?,
        val contactMood: String?,
        val complaint: Boolean,
        val escalationRisk: String?,
    )

    /** The call on the H-Connect website: staff and employees have different pages. */
    fun callWebUrl(baseUrl: String, callId: Long, role: String?): String =
        baseUrl.trim().trimEnd('/') + (if (role == "employee") "/eportal/calls?call=" else "/calls?call=") + callId

    /** Date-only due dates are stored at midnight UTC: use that date as-is, otherwise the local date. */
    fun dueDate(due: Instant): java.time.LocalDate {
        val utc = due.atOffset(ZoneOffset.UTC)
        return if (utc.toLocalTime() == java.time.LocalTime.MIDNIGHT) utc.toLocalDate()
        else due.atZone(java.time.ZoneId.systemDefault()).toLocalDate()
    }

    sealed interface Result {
        data class Success(val tasks: List<Task>) : Result
        /** 401/403: the sign-in is no longer accepted. */
        data object SignInNeeded : Result
        data class Failure(val message: String) : Result
    }

    /** The task on the H-Connect website (the Tasks page opens it from ?task=ID), for editing there. */
    fun webUrl(baseUrl: String, taskId: Long): String = baseUrl.trim().trimEnd('/') + "/tasks?task=" + taskId

    private val client = OkHttpClient.Builder()
        .connectTimeout(20, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    suspend fun myTasks(baseUrl: String, session: Session, overdueOnly: Boolean = false, limit: Int = 200): Result =
        withContext(Dispatchers.IO) {
            val url = (baseUrl.trim().trimEnd('/') + "/api/me/tasks").toHttpUrlOrNull()?.newBuilder()
                ?.addQueryParameter("limit", limit.coerceIn(1, 1000).toString())
                ?.apply { if (overdueOnly) addQueryParameter("overdue", "true") }
                ?.build()
                ?: return@withContext Result.Failure("The H-Connect server address is not valid")
            try {
                val request = Request.Builder().url(url)
                    .header("Authorization", "Bearer ${session.accessToken}")
                    .header("Accept", "application/json").build()
                client.newCall(request).execute().use { resp ->
                    when {
                        resp.code == 401 || resp.code == 403 -> Result.SignInNeeded
                        !resp.isSuccessful -> Result.Failure("H-Connect could not load your tasks (HTTP ${resp.code})")
                        else -> {
                            val array = runCatching { JSONArray(resp.body?.string().orEmpty()) }.getOrNull()
                                ?: return@use Result.Failure("Unexpected reply from H-Connect")
                            Result.Success((0 until array.length()).mapNotNull { i -> array.optJSONObject(i)?.let(::parse) })
                        }
                    }
                }
            } catch (e: IOException) {
                Result.Failure("Can't reach H-Connect. Check your internet connection.")
            }
        }

    /** A JSON array of task objects, as /api/me/tasks and the calls API return them. */
    fun parseArray(a: JSONArray): List<Task> = (0 until a.length()).mapNotNull { i -> a.optJSONObject(i)?.let(::parse) }

    private fun parse(o: JSONObject): Task? {
        val id = o.optLong("id", -1L).takeIf { it >= 0 } ?: return null
        return Task(
            id = id,
            title = o.str("title") ?: "(untitled task)",
            description = o.str("description"),
            status = o.str("status") ?: "TODO",
            priority = o.str("priority"),
            signal = o.str("signal"),
            source = o.str("task_source"),
            supplierName = o.str("supplier_name"),
            poNumber = o.str("supplier_po_no"),
            material = o.str("material_name"),
            assignedTo = o.str("assigned_to"),
            assignedBy = o.str("assigned_by"),
            progress = if (o.has("progress_percent") && !o.isNull("progress_percent")) o.optInt("progress_percent") else null,
            due = o.str("due_date")?.let(::parseUtc),
            assignedToUserId = o.str("assigned_to_user_id"),
            watchers = o.optJSONArray("watchers")?.let { a -> (0 until a.length()).mapNotNull { a.opt(it)?.toString() } }
                .orEmpty(),
            escalationLevel = o.optInt("escalation_level", 0),
            created = o.str("created_at")?.let(::parseUtc),
            commentsCount = o.optInt("comments_count", 0),
            attachmentCount = o.optInt("attachment_count", 0),
            aiSummary = o.str("ai_summary"),
            hasMail = o.str("linked_mail_id") != null || o.str("customer_mail_id") != null,
            sourceCall = o.optJSONObject("source_call")?.let { c ->
                SourceCall(
                    callId = c.optLong("call_id", -1L),
                    externalRef = c.str("external_ref"),
                    contactName = c.str("contact_name"),
                    phoneNumber = c.str("phone_number"),
                    startedAt = c.str("started_at")?.let(::parseUtc),
                    summary = c.str("summary"),
                    contactMood = c.str("contact_mood"),
                    complaint = c.optBoolean("complaint", false),
                    escalationRisk = c.str("escalation_risk"),
                )
            },
            aiConfidence = if (o.has("ai_confidence") && !o.isNull("ai_confidence")) o.optDouble("ai_confidence") else null,
            aiEvidence = o.str("ai_evidence"),
            aiReviewSuggested = o.optBoolean("ai_review_suggested", false),
        )
    }

    /** H-Connect dates are UTC without a zone suffix ("2026-12-15T00:00:00"); accept a suffix too. */
    private fun parseUtc(text: String): Instant? =
        runCatching { LocalDateTime.parse(text).toInstant(ZoneOffset.UTC) }.getOrNull()
            ?: runCatching { OffsetDateTime.parse(text).toInstant() }.getOrNull()

    private fun JSONObject.str(key: String): String? =
        if (!has(key) || isNull(key)) null else opt(key).toString().trim().ifBlank { null }
}
