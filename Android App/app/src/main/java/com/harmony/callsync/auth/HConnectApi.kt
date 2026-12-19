package com.harmony.callsync.auth

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.concurrent.TimeUnit

/**
 * H-Connect's mobile API for the app's pages, with the user's sign-in token. One resource per page
 * (PO approvals, commitments, tasks, calls) plus one small summary for the badges.
 * The contract is docs/HCONNECT_MOBILE_PAGES_API.md. Endpoints H-Connect has not built yet answer
 * 404 / 405 / 501: that is [Result.NotAvailable], and the page says so instead of showing an error.
 */
object HConnectApi {

    sealed interface Result<out T> {
        data class Ok<T>(val value: T) : Result<T>
        data object SignInNeeded : Result<Nothing>
        data object NotAvailable : Result<Nothing>
        /** Refused for a reason the user should read (409 already decided, 403 not allowed, 422 invalid). */
        data class Refused(val message: String) : Result<Nothing>
        data class Failure(val message: String) : Result<Nothing>
    }

    // ------------------------------------------------------------------------------ models

    data class Summary(
        val poPending: Int, val poUrgent: Int, val poOverBudget: Int, val poPendingValue: Double?, val poOldestWaitDays: Int?,
        val poNewestId: Long?,
        val commitmentsToReview: Int, val commitmentsSlipped: Int, val commitmentsOnTimePct: Int?, val commitmentsNewestId: Long?,
        val tasksOpen: Int?, val tasksOverdue: Int?, val tasksDueToday: Int?,
    )

    data class PoItem(val description: String, val qty: Double?, val unit: String?, val rate: Double?, val lastRate: Double?, val amount: Double?)
    data class TrailStep(val step: String?, val approver: String?, val status: String, val at: Instant?, val comment: String?)

    data class Po(
        val id: Long,
        val number: String,
        val supplier: String,
        val raisedBy: String?,
        val raisedAt: Instant?,
        val value: Double?,
        val itemCount: Int?,
        val needBy: LocalDate?,
        val waitingSince: Instant?,
        val flags: Set<String>,
        /** pending, approved, rejected */
        val status: String,
        val canAct: Boolean,
        // detail only
        val basic: Double? = null, val gst: Double? = null, val gstRate: Double? = null, val budgetLeft: Double? = null,
        val paymentTerms: String? = null, val deliverTo: String? = null,
        val supplierPhone: String? = null, val buyerName: String? = null, val buyerPhone: String? = null,
        val supplierOnTimePct: Int? = null, val supplierOnTimeBasis: String? = null,
        val items: List<PoItem> = emptyList(), val trail: List<TrailStep> = emptyList(),
    ) {
        val urgent get() = "urgent" in flags
        val overBudget get() = "over_budget" in flags
        val pending get() = status.equals("pending", true)
    }

    data class Commitment(
        val id: Long,
        val supplier: String,
        val poNumber: String?,
        val item: String?,
        val originalDate: LocalDate?,
        val newDate: LocalDate?,
        val daysChange: Int,
        /** call, email, whatsapp, manual */
        val source: String?,
        val saidBy: String?,
        val saidAt: Instant?,
        val quote: String?,
        val callId: Long?,
        val impact: String?,
        /** to_review, accepted, rejected, countered */
        val status: String,
    ) {
        val toReview get() = status.equals("to_review", true)
    }

    data class DateChange(val commitmentId: Long?, val from: LocalDate?, val to: LocalDate?, val days: Int?, val status: String?)

    data class Call(
        val id: Long,
        /** CALL-<upload id> on our server: how the phone matches its own recordings. */
        val externalRef: String?,
        val contactName: String?,
        val phoneNumber: String?,
        val supplier: String?,
        val direction: String?,
        val startedAt: Instant?,
        val durationSec: Int?,
        val poNumber: String?,
        val summary: String?,
        val taskCount: Int,
        val dateChange: DateChange?,
        // detail only
        val summaryPoints: List<String> = emptyList(),
        val contactMood: String? = null,
        val complaint: Boolean = false,
        val escalationRisk: String? = null,
        val transcriptText: String? = null,
        val turns: List<Turn> = emptyList(),
        val tasks: List<HConnectTasks.Task> = emptyList(),
        /** "callsync" = from our upload server (H-Connect's calls API not on yet): ids are upload ids,
         *  tasks are AI suggestions that can't be ticked or linked here. */
        val source: String? = null,
        /** Our server: the call is still being transcribed / analysed. */
        val processing: Boolean = false,
        /** H-Connect user the call belongs to (whose phone recorded it). */
        val ownerUserId: String? = null,
    ) {
        val fromServer: Boolean get() = source == "callsync"
        /** Our server's upload id, from external_ref "CALL-12". */
        val uploadId: Long? get() = externalRef?.removePrefix("CALL-")?.toLongOrNull()
    }

    data class Turn(val speaker: String, val role: String?, val start: Double, val text: String)

    // ------------------------------------------------------------------------------ calls

    suspend fun summary(base: String, s: Session) = get(base, s, "/api/me/summary") { parseSummary(it as JSONObject) }

    suspend fun poApprovals(base: String, s: Session, filter: String) =
        get(base, s, "/api/me/po-approvals", mapOf("status" to filter, "limit" to "100")) { a -> (a as JSONArray).objects().mapNotNull(::parsePo) }

    suspend fun poDetail(base: String, s: Session, id: Long) = get(base, s, "/api/me/po-approvals/$id") { parsePo(it as JSONObject)!! }

    suspend fun approvePo(base: String, s: Session, id: Long, comment: String?) =
        post(base, s, "/api/me/po-approvals/$id/approve", JSONObject().apply { comment?.let { put("comment", it) } })

    suspend fun rejectPo(base: String, s: Session, id: Long, reason: String) =
        post(base, s, "/api/me/po-approvals/$id/reject", JSONObject().put("reason", reason))

    suspend fun commitments(base: String, s: Session, filter: String) =
        get(base, s, "/api/me/commitments", mapOf("status" to filter, "limit" to "100")) { a -> (a as JSONArray).objects().mapNotNull(::parseCommitment) }

    suspend fun acceptCommitment(base: String, s: Session, id: Long) = post(base, s, "/api/me/commitments/$id/accept", JSONObject())

    suspend fun rejectCommitment(base: String, s: Session, id: Long, reason: String) =
        post(base, s, "/api/me/commitments/$id/reject", JSONObject().put("reason", reason))

    suspend fun counterCommitment(base: String, s: Session, id: Long, date: LocalDate, note: String?) =
        post(base, s, "/api/me/commitments/$id/counter", JSONObject().put("new_date", date.toString()).apply { note?.let { put("note", it) } })

    /**
     * The signed-in person's own calls. H-Connect gives managers and admins every call in the
     * company (like its Calls page); the app shows only calls recorded on this user's phone(s).
     */
    suspend fun calls(base: String, s: Session) =
        get(base, s, "/api/me/calls", mapOf("limit" to "200")) { a ->
            (a as JSONArray).objects().mapNotNull(::parseCall).filter { it.ownerUserId != null && it.ownerUserId == s.userId }
        }

    suspend fun callDetail(base: String, s: Session, id: Long) = get(base, s, "/api/me/calls/$id") { parseCall(it as JSONObject)!! }

    /** Delete one of the user's calls and the tasks it created (owner or admin). */
    suspend fun deleteCall(base: String, s: Session, id: Long): Result<Unit> =
        withContext(Dispatchers.IO) {
            val url = (base.trim().trimEnd('/') + "/api/me/calls/$id").toHttpUrlOrNull()
                ?: return@withContext Result.Failure("The H-Connect server address is not valid")
            call(Request.Builder().url(url).header("Authorization", "Bearer ${s.accessToken}").header("Accept", "application/json").delete().build()) { }
        }

    suspend fun linkCallToPo(base: String, s: Session, id: Long, poNumber: String) =
        post(base, s, "/api/me/calls/$id/link-po", JSONObject().put("po_number", poNumber))

    /** Tick a task done (or open again). */
    suspend fun setTaskStatus(base: String, s: Session, id: Long, status: String) =
        send(base, s, "PATCH", "/api/me/tasks/$id", JSONObject().put("status", status))

    suspend fun createTask(base: String, s: Session, title: String, due: LocalDate?, poNumber: String?, sourceCallId: Long?) =
        post(base, s, "/api/me/tasks", JSONObject().put("title", title).apply {
            due?.let { put("due_date", it.toString()) }
            poNumber?.let { put("po_number", it) }
            sourceCallId?.let { put("source_call_id", it) }
        })

    /** "Team" and "Done" task lists (scope=team / done); "mine" is the existing /api/me/tasks. */
    suspend fun tasks(base: String, s: Session, scope: String) =
        get(base, s, "/api/me/tasks", mapOf("scope" to scope, "limit" to "1000")) { a -> HConnectTasks.parseArray(a as JSONArray) }

    // ------------------------------------------------------------------------------ http

    private val client = OkHttpClient.Builder().connectTimeout(20, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).build()

    private suspend fun <T> get(base: String, s: Session, path: String, query: Map<String, String> = emptyMap(), parse: (Any) -> T): Result<T> =
        withContext(Dispatchers.IO) {
            val url = (base.trim().trimEnd('/') + path).toHttpUrlOrNull()?.newBuilder()
                ?.apply { query.forEach { (k, v) -> addQueryParameter(k, v) } }?.build()
                ?: return@withContext Result.Failure("The H-Connect server address is not valid")
            call(Request.Builder().url(url).header("Authorization", "Bearer ${s.accessToken}").header("Accept", "application/json").build()) { body ->
                val json = body.trim().let { if (it.startsWith("[")) JSONArray(it) else JSONObject(it) }
                parse(json)
            }
        }

    private suspend fun post(base: String, s: Session, path: String, body: JSONObject) = send(base, s, "POST", path, body)

    private suspend fun send(base: String, s: Session, method: String, path: String, body: JSONObject): Result<Unit> =
        withContext(Dispatchers.IO) {
            val url = (base.trim().trimEnd('/') + path).toHttpUrlOrNull() ?: return@withContext Result.Failure("The H-Connect server address is not valid")
            val req = Request.Builder().url(url).header("Authorization", "Bearer ${s.accessToken}").header("Accept", "application/json")
                .method(method, body.toString().toRequestBody("application/json".toMediaType())).build()
            call(req) { }
        }

    private fun <T> call(request: Request, parse: (String) -> T): Result<T> = try {
        client.newCall(request).execute().use { resp ->
            val text = resp.body?.string().orEmpty()
            when (resp.code) {
                in 200..299 -> runCatching { Result.Ok(parse(text)) }.getOrElse { Result.Failure("Unexpected reply from H-Connect") }
                401 -> Result.SignInNeeded
                // An unknown route is FastAPI's plain "Not Found": the endpoint isn't built yet.
                404 -> detail(text).let { d -> if (d == null || d.equals("Not Found", true)) Result.NotAvailable else Result.Refused(d) }
                405, 501 -> Result.NotAvailable
                403, 409, 422 -> Result.Refused(detail(text) ?: "H-Connect refused this (HTTP ${resp.code})")
                else -> Result.Failure("H-Connect answered HTTP ${resp.code}")
            }
        }
    } catch (e: IOException) {
        Result.Failure("Can't reach H-Connect. Check your internet connection.")
    }

    private fun detail(body: String): String? = runCatching {
        when (val d = JSONObject(body).opt("detail")) {
            is String -> d
            is JSONArray -> (0 until d.length()).mapNotNull { d.optJSONObject(it)?.optString("msg") }.joinToString("; ")
            else -> null
        }
    }.getOrNull()?.ifBlank { null }

    // ------------------------------------------------------------------------------ parsing

    private fun parseSummary(o: JSONObject): Summary {
        val po = o.optJSONObject("po_approvals") ?: JSONObject()
        val c = o.optJSONObject("commitments") ?: JSONObject()
        val t = o.optJSONObject("tasks")
        return Summary(
            poPending = po.optInt("pending"), poUrgent = po.optInt("urgent"), poOverBudget = po.optInt("over_budget"),
            poPendingValue = po.dbl("pending_value"), poOldestWaitDays = po.int("oldest_wait_days"), poNewestId = po.lng("newest_id"),
            commitmentsToReview = c.optInt("to_review"), commitmentsSlipped = c.optInt("slipped"),
            commitmentsOnTimePct = c.int("on_time_pct"), commitmentsNewestId = c.lng("newest_id"),
            tasksOpen = t?.int("open"), tasksOverdue = t?.int("overdue"), tasksDueToday = t?.int("due_today"),
        )
    }

    private fun parsePo(o: JSONObject): Po? {
        val id = o.lng("id") ?: return null
        return Po(
            id = id, number = o.str("po_number") ?: "PO $id", supplier = o.str("supplier_name") ?: "Supplier",
            raisedBy = o.str("raised_by"), raisedAt = o.time("raised_at"), value = o.dbl("value_incl_gst"),
            itemCount = o.int("item_count"), needBy = o.date("need_by"), waitingSince = o.time("waiting_since"),
            flags = o.optJSONArray("flags")?.let { a -> (0 until a.length()).map { a.optString(it).lowercase() }.toSet() }.orEmpty(),
            status = o.str("status") ?: "pending", canAct = o.optBoolean("can_act", true),
            basic = o.dbl("basic_value"), gst = o.dbl("gst_value"), gstRate = o.dbl("gst_rate"), budgetLeft = o.dbl("budget_left"),
            paymentTerms = o.str("payment_terms"), deliverTo = o.str("deliver_to"),
            supplierPhone = o.str("supplier_phone"), buyerName = o.str("buyer_name"), buyerPhone = o.str("buyer_phone"),
            supplierOnTimePct = o.int("supplier_on_time_pct"), supplierOnTimeBasis = o.str("supplier_on_time_basis"),
            items = o.optJSONArray("items")?.objects()?.map { i ->
                PoItem(i.str("description") ?: "Item", i.dbl("qty"), i.str("unit"), i.dbl("rate"), i.dbl("last_rate"), i.dbl("amount"))
            }.orEmpty(),
            trail = o.optJSONArray("approval_trail")?.objects()?.map { t ->
                TrailStep(t.str("step"), t.str("approver"), t.str("status") ?: "pending", t.time("at"), t.str("comment"))
            }.orEmpty(),
        )
    }

    private fun parseCommitment(o: JSONObject): Commitment? {
        val id = o.lng("id") ?: return null
        val from = o.date("original_date"); val to = o.date("new_date")
        return Commitment(
            id = id, supplier = o.str("supplier_name") ?: "Supplier", poNumber = o.str("po_number"), item = o.str("item"),
            originalDate = from, newDate = to,
            daysChange = o.int("days_change") ?: if (from != null && to != null) java.time.temporal.ChronoUnit.DAYS.between(from, to).toInt() else 0,
            source = o.str("source"), saidBy = o.str("said_by"), saidAt = o.time("said_at"), quote = o.str("quote"),
            callId = o.lng("call_id"), impact = o.str("impact"), status = o.str("status") ?: "to_review",
        )
    }

    internal fun parseCall(o: JSONObject): Call? {
        val id = o.lng("call_id") ?: o.lng("id") ?: return null
        val tr = o.optJSONObject("transcript")
        return Call(
            id = id, externalRef = o.str("external_ref"), contactName = o.str("contact_name"), phoneNumber = o.str("phone_number"),
            supplier = o.str("supplier_name"), direction = o.str("direction"), startedAt = o.time("started_at"),
            durationSec = o.int("duration_sec"), poNumber = o.str("po_number"), summary = o.str("summary"),
            taskCount = o.optInt("task_count", o.optJSONArray("tasks")?.length() ?: 0),
            dateChange = o.optJSONObject("date_change")?.let { d ->
                DateChange(d.lng("commitment_id"), d.date("from"), d.date("to"), d.int("days"), d.str("status"))
            },
            summaryPoints = o.optJSONArray("summary_points")?.let { a -> (0 until a.length()).mapNotNull { a.optString(it).ifBlank { null } } }.orEmpty(),
            contactMood = o.str("contact_mood"), complaint = o.optBoolean("complaint", false), escalationRisk = o.str("escalation_risk"),
            transcriptText = tr?.str("text"),
            turns = tr?.optJSONArray("turns")?.objects()?.map { t ->
                Turn(t.str("speaker") ?: "?", t.str("role"), t.optDouble("start", 0.0), t.str("text") ?: "")
            }.orEmpty(),
            tasks = o.optJSONArray("tasks")?.let(HConnectTasks::parseArray).orEmpty(),
            source = o.str("source"),
            processing = o.str("status") == "processing",
            ownerUserId = o.str("owner_user_id") ?: o.optJSONObject("owner")?.str("user_id"),
        )
    }

    private fun JSONArray.objects(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }
    private fun JSONObject.str(k: String): String? = if (!has(k) || isNull(k)) null else opt(k).toString().trim().ifBlank { null }
    private fun JSONObject.dbl(k: String): Double? = if (!has(k) || isNull(k)) null else optDouble(k).takeIf { !it.isNaN() }
    private fun JSONObject.int(k: String): Int? = if (!has(k) || isNull(k)) null else optInt(k)
    private fun JSONObject.lng(k: String): Long? = if (!has(k) || isNull(k)) null else optLong(k)
    private fun JSONObject.date(k: String): LocalDate? = str(k)?.let { runCatching { LocalDate.parse(it.take(10)) }.getOrNull() }
    private fun JSONObject.time(k: String): Instant? = str(k)?.let { t ->
        runCatching { LocalDateTime.parse(t).toInstant(ZoneOffset.UTC) }.getOrNull() ?: runCatching { OffsetDateTime.parse(t).toInstant() }.getOrNull()
    }
}
