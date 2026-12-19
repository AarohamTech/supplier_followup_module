package com.harmony.callsync.ui

import android.content.Intent
import android.media.MediaPlayer
import android.media.PlaybackParams
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.harmony.callsync.AppSettings
import com.harmony.callsync.R
import com.harmony.callsync.RecordingEntry
import com.harmony.callsync.UploadDb
import com.harmony.callsync.auth.HConnectApi
import com.harmony.callsync.auth.ServerCalls
import com.harmony.callsync.auth.HConnectApi.Call
import com.harmony.callsync.auth.HConnectTasks
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.io.File
import java.time.Instant
import kotlin.math.abs

private enum class CallFilter(val label: String) { ALL("All calls"), LINKED("Linked to a PO"), NOT_LINKED("Not linked") }

/** One row of the Calls page: this phone's recording and/or H-Connect's call (summary, tasks, PO). */
private data class CallItem(val local: RecordingEntry?, val call: Call?) {
    val key: String get() = local?.key ?: "hc-${call!!.id}"
    val time: Long get() = local?.modified ?: call?.startedAt?.toEpochMilli() ?: 0L
}

/**
 * Calls: recordings from this phone (upload status from the phone's own database) joined to the
 * calls H-Connect holds for this user (GET /api/me/calls). Joined by the server's upload id
 * (H-Connect's external_ref CALL-<id>), or for older uploads by time.
 */
@Composable
internal fun CallsScreen(page: PageCtx, sync: SyncState, openCallId: Long?, onOpenCallHandled: () -> Unit) {
    val h = LocalHc.current
    val s = sync.snapshot
    val scope = rememberCoroutineScope()
    var calls by remember { mutableStateOf<List<Call>>(emptyList()) }
    var hcState by remember { mutableStateOf<LoadState>(LoadState.Loading) }
    var reloads by remember { mutableIntStateOf(0) }
    var filter by rememberSaveable { mutableStateOf(CallFilter.ALL) }
    var open by remember { mutableStateOf<CallItem?>(null) }
    var linking by remember { mutableStateOf<Call?>(null) }

    val ctx = LocalContext.current
    val settings = remember { AppSettings(ctx) }
    // Recordings on this phone whose call was deleted: hidden from the list.
    var deletedKeys by remember { mutableStateOf(settings.deletedCallKeys) }
    var fromServer by remember { mutableStateOf(false) }
    LaunchedEffect(reloads, page.session.accessToken) {
        when (val r = HConnectApi.calls(page.base, page.session)) {
            is HConnectApi.Result.Ok -> { calls = r.value; hcState = LoadState.Ready; fromServer = false }
            // H-Connect has no calls API yet: transcripts and AI summaries from our own server.
            HConnectApi.Result.NotAvailable -> when (val o = ServerCalls.list(ctx, page.session)) {
                is HConnectApi.Result.Ok -> { calls = o.value; hcState = LoadState.Ready; fromServer = true }
                HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
                else -> hcState = LoadState.NotAvailable
            }
            HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
            is HConnectApi.Result.Refused -> hcState = LoadState.Error(r.message)
            is HConnectApi.Result.Failure -> hcState = LoadState.Error(r.message)
        }
    }

    val items = remember(s.recent, calls, deletedKeys) { join(s.recent.filter { it.key !in deletedKeys }, calls) }
    // Opened from a task ("Open call") or a notification.
    LaunchedEffect(openCallId, items) {
        if (openCallId != null) {
            open = items.firstOrNull { it.call?.id == openCallId } ?: CallItem(null, Call(openCallId, null, null, null, null, null, null, null, null, null, 0, null))
            onOpenCallHandled()
        }
    }

    open?.let { item ->
        CallDetailPage(page, sync, item, onBack = { open = null; reloads++ }, onLinkPo = { linking = it },
            onDeleted = {
                val gone = item.call?.id
                calls = calls.filter { it.id != gone }
                deletedKeys = settings.deletedCallKeys
                open = null; reloads++
            })
    } ?: run {
        val shown = items.filter {
            when (filter) {
                CallFilter.ALL -> true
                CallFilter.LINKED -> it.call?.poNumber != null
                CallFilter.NOT_LINKED -> it.call?.poNumber == null
            }
        }
        val failed = (s.counts[UploadDb.STATUS_FAILED] ?: 0) + (s.counts[UploadDb.STATUS_MISSING] ?: 0)
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            item {
                HcHeader("Calls", eyebrow = "Calls from this phone") {
                    CircleButton(R.drawable.hc_refresh, "Sync now", { sync.syncNow(); reloads++ }, style = CircleStyle.INK)
                    ProfileAvatar(page.session.label, page.onProfile)
                }
            }
            item { UploadStatus(sync, page.onProfile) }
            item {
                Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    StatCard("${s.counts[UploadDb.STATUS_UPLOADED] ?: 0}", "Uploaded", Modifier.weight(1f), dot = h.green)
                    StatCard("${s.counts[UploadDb.STATUS_PENDING] ?: 0}", "Pending", Modifier.weight(1f), dot = androidx.compose.ui.graphics.Color(0xFFF59E0B))
                    StatCard("$failed", "Failed", Modifier.weight(1f), dot = h.red)
                }
            }
            if ((s.counts[UploadDb.STATUS_FAILED] ?: 0) > 0) {
                item { OutlineButton("Retry failed uploads", sync::retryFailed, Modifier.fillMaxWidth().padding(horizontal = 20.dp), icon = R.drawable.hc_refresh) }
            }
            item { FilterChips(CallFilter.entries, filter, { it.label }) { filter = it } }
            item { SectionTitle("Recent") }
            if (hcState == LoadState.NotAvailable || fromServer) {
                item {
                    Text(if (fromServer) "Transcripts and AI summaries of your calls. PO links appear once H-Connect turns on calls for the app."
                        else "Summaries, tasks and PO links appear here once H-Connect turns on calls for the app.",
                        color = h.muted, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(horizontal = 20.dp))
                }
            }
            if (s.loaded && shown.isEmpty()) {
                item { PageState(LoadState.Empty, "Calls") { reloads++ } }
            }
            items(shown, key = { it.key }) { item ->
                CallCard(item, onOpen = { open = item }, onLink = { item.call?.let { linking = it } })
            }
        }
    }

    linking?.let { call ->
        LinkPoDialog(call, onDismiss = { linking = null }) { po ->
            linking = null
            scope.launch {
                when (val r = HConnectApi.linkCallToPo(page.base, page.session, call.id, po)) {
                    is HConnectApi.Result.Ok -> { page.say("Linked to $po"); reloads++ }
                    else -> page.say(actionError(r, "link calls to POs"))
                }
            }
        }
    }
}

private fun join(recent: List<RecordingEntry>, calls: List<Call>): List<CallItem> {
    val left = calls.toMutableList()
    val out = recent.map { e ->
        val match = left.firstOrNull { c -> e.serverId != null && c.uploadId == e.serverId }
            // Older uploads have no server id: a recording is saved as the call ends.
            ?: left.firstOrNull { c ->
                val end = c.startedAt?.plusSeconds((c.durationSec ?: 0).toLong())?.toEpochMilli() ?: return@firstOrNull false
                abs(end - e.modified) < 3 * 60_000
            }
        match?.let { left.remove(it) }
        CallItem(e, match)
    }
    return (out + left.map { CallItem(null, it) }).sortedByDescending { it.time }
}

@Composable
private fun UploadStatus(sync: SyncState, onOpenSettings: () -> Unit) {
    val h = LocalHc.current
    val last = sync.snapshot.recent.mapNotNull { it.uploadedAt }.maxOrNull()
    val (bg, border, fg, title, text) = when (sync.overall) {
        Overall.ACTIVE -> Look(h.greenTint2, h.greenBorder, h.greenText, "Uploading automatically",
            last?.let { "Last upload ${ago(Instant.ofEpochMilli(it))}" } ?: "Recordings upload after every call")
        Overall.SETUP -> Look(h.amberTint, h.amberTint, h.amberText, "Finish setup", "Still needed: " + sync.missing.joinToString(", "))
        Overall.PAUSED -> Look(h.subtle, h.border, h.text2, "Uploads paused", "Turn them on in Profile & settings")
    }
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 20.dp).clip(RoundedCornerShape(20.dp)).background(bg)
            .border(1.dp, border, RoundedCornerShape(20.dp))
            .then(if (sync.overall != Overall.ACTIVE) Modifier.clickable(onClick = onOpenSettings) else Modifier)
            .padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(46.dp).clip(CircleShape).background(if (sync.overall == Overall.ACTIVE) h.green else fg), contentAlignment = Alignment.Center) {
            Icon(painterResource(if (sync.overall == Overall.ACTIVE) R.drawable.hc_check else R.drawable.hc_alert), null,
                tint = androidx.compose.ui.graphics.Color.White, modifier = Modifier.size(24.dp))
        }
        Spacer(Modifier.width(14.dp))
        Column {
            Text(title, color = fg, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold, fontSize = 19.sp))
            Text(text, color = fg, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

private data class Look(val bg: androidx.compose.ui.graphics.Color, val border: androidx.compose.ui.graphics.Color,
                        val fg: androidx.compose.ui.graphics.Color, val title: String, val text: String)

@Composable
private fun CallCard(item: CallItem, onOpen: () -> Unit, onLink: () -> Unit) {
    val h = LocalHc.current
    val c = item.call
    val e = item.local
    val rich = c?.summary != null
    HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp), onClick = onOpen) {
        Row(Modifier.padding(18.dp), verticalAlignment = Alignment.Top) {
            Box(Modifier.size(50.dp).clip(CircleShape).background(if (rich) h.redTint else h.subtle), contentAlignment = Alignment.Center) {
                Icon(painterResource(R.drawable.hc_play), "Play", tint = if (rich) h.red else h.text, modifier = Modifier.size(20.dp))
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(callTitle(item), color = h.text, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                listOfNotNull(c?.supplier, c?.direction).joinToString(" · ").takeIf { it.isNotBlank() }?.let {
                    Text(it, color = h.muted, style = MaterialTheme.typography.bodyMedium)
                }
                Text(listOfNotNull(ago(Instant.ofEpochMilli(item.time)), e?.let { fileSize(it.size) }, e?.let { statusText(it) })
                    .joinToString(" · "), color = h.muted, style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(4.dp))
                when {
                    c?.poNumber != null -> RefChip(c.poNumber)
                    c != null && !c.fromServer -> LinkChip(onLink)
                }
                if (rich) Badge("Summary" + if (c!!.taskCount > 0) " · ${c.taskCount} task${if (c.taskCount == 1) "" else "s"}" else "", Tone.RED, big = true)
            }
            Icon(painterResource(R.drawable.hc_chevron_right), null, tint = h.muted, modifier = Modifier.padding(top = 12.dp).size(22.dp))
        }
    }
}

@Composable
private fun LinkChip(onClick: () -> Unit) {
    val h = LocalHc.current
    Row(
        Modifier.clip(RoundedCornerShape(10.dp))
            .drawBehind {
                drawRoundRect(h.redBorder, style = Stroke(1.5.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 8f))),
                    cornerRadius = CornerRadius(10.dp.toPx()))
            }
            .clickable(onClick = onClick).padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(painterResource(R.drawable.hc_link), null, tint = h.redText, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(6.dp))
        Text("Link to a PO", color = h.redText, style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold))
    }
}

private fun callTitle(i: CallItem) = i.call?.contactName ?: i.call?.phoneNumber ?: i.local?.let { displayName(it.name) } ?: "Call"

private fun statusText(e: RecordingEntry) = when (e.status) {
    UploadDb.STATUS_UPLOADED -> if (e.deletedLocal) "uploaded, removed from phone" else "uploaded"
    UploadDb.STATUS_FAILED -> "failed, attempt ${e.attempts}"
    UploadDb.STATUS_MISSING -> "file deleted"
    UploadDb.STATUS_SKIPPED -> (e.lastError ?: "not uploaded").replaceFirstChar(Char::lowercase)
    else -> "waiting to upload"
}

// ---------------------------------------------------------------------------- call details

@Composable
private fun CallDetailPage(page: PageCtx, sync: SyncState, item: CallItem, onBack: () -> Unit, onLinkPo: (Call) -> Unit,
                           onDeleted: () -> Unit) {
    BackHandler(onBack = onBack)
    HideBottomBar(page)
    val h = LocalHc.current
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var call by remember { mutableStateOf(item.call) }
    var confirmDelete by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    var state by remember { mutableStateOf<LoadState>(if (item.call != null) LoadState.Loading else LoadState.Ready) }
    var transcript by remember { mutableStateOf(false) }
    var adding by remember { mutableStateOf(false) }
    var reloads by remember { mutableIntStateOf(0) }
    val ticked = remember { androidx.compose.runtime.mutableStateMapOf<Long, Boolean>() }

    LaunchedEffect(item.call?.id, reloads) {
        val id = item.call?.id ?: return@LaunchedEffect
        val uploadId = item.call.uploadId ?: item.local?.serverId
        val r = if (item.call.fromServer) ServerCalls.detail(ctx, page.session, id)
            else HConnectApi.callDetail(page.base, page.session, id).let { hc ->
                if (hc == HConnectApi.Result.NotAvailable && uploadId != null) ServerCalls.detail(ctx, page.session, uploadId) else hc
            }
        when (r) {
            is HConnectApi.Result.Ok -> {
                call = r.value; state = LoadState.Ready
                // H-Connect doesn't keep the speaker turns yet: take them from our server (own calls only).
                val ref = r.value.uploadId ?: uploadId
                if (!r.value.fromServer && r.value.turns.isEmpty() && ref != null) {
                    (ServerCalls.detail(ctx, page.session, ref) as? HConnectApi.Result.Ok)?.value?.turns
                        ?.takeIf { it.isNotEmpty() }?.let { turns -> call = r.value.copy(turns = turns) }
                }
            }
            HConnectApi.Result.NotAvailable -> state = LoadState.NotAvailable
            HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
            is HConnectApi.Result.Refused -> state = LoadState.Error(r.message)
            is HConnectApi.Result.Failure -> state = LoadState.Error(r.message)
        }
    }

    val c = call
    val e = item.local
    val phone = c?.phoneNumber
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 28.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        item {
            HcBackHeader("Call details", onBack) {
                if (phone != null) CircleButton(R.drawable.hc_phone, "Call back", {
                    runCatching { ctx.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$phone"))) }
                })
                // Only calls that reached a server: a recording still waiting to upload has nothing to delete.
                if (c != null || e?.serverId != null) CircleButton(R.drawable.hc_trash, "Delete call", { if (!deleting) confirmDelete = true })
            }
        }
        item {
            HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(52.dp).clip(CircleShape).background(h.subtle), contentAlignment = Alignment.Center) {
                            Text(initials(callTitle(item.copy(call = c))), color = h.text, style = MaterialTheme.typography.titleMedium)
                        }
                        Spacer(Modifier.width(14.dp))
                        Column {
                            Text(callTitle(item.copy(call = c)), color = h.text, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold))
                            Text(listOfNotNull(c?.supplier, c?.direction, c?.startedAt?.let { dayMonth(it) } ?: e?.let { dayMonth(Instant.ofEpochMilli(it.modified)) })
                                .joinToString(" · "), color = h.muted, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                    Player(localPath = e?.path?.takeIf { File(it).exists() }, uploadId = c?.uploadId ?: e?.serverId, token = page.session.accessToken,
                        durationHint = c?.durationSec)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            when {
                                c?.poNumber != null -> RefChip(c.poNumber)
                                c != null && !c.fromServer -> LinkChip { onLinkPo(c) }
                            }
                            e?.let {
                                Badge(if (it.status == UploadDb.STATUS_UPLOADED) "Uploaded · ${fileSize(it.size)}" else statusText(it).replaceFirstChar(Char::uppercase),
                                    when (it.status) { UploadDb.STATUS_UPLOADED -> Tone.GREEN; UploadDb.STATUS_SKIPPED -> Tone.GREY; else -> Tone.AMBER }, big = true)
                            }
                        }
                        if (c?.turns?.isNotEmpty() == true || c?.transcriptText != null) {
                            OutlineButton("Transcript", { transcript = true }, icon = R.drawable.hc_lines, height = 50.dp)
                        }
                    }
                }
            }
        }
        if (c == null) {
            item {
                Text("This recording isn't on H-Connect yet. Its summary and tasks appear here once it's uploaded and processed.",
                    color = h.muted, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(horizontal = 20.dp))
            }
            return@LazyColumn
        }
        if (state != LoadState.Ready && c.summary == null) { item { PageState(state, "This call's summary and tasks") { reloads++ } }; return@LazyColumn }

        item { SectionTitle("Summary") }
        item {
            HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    val points = c.summaryPoints.ifEmpty { sentences(c.summary) }
                    if (points.isEmpty()) Text(if (c.processing) "Still being transcribed and analysed. Check again in a few minutes." else "No summary for this call.", color = h.muted, style = MaterialTheme.typography.bodyLarge)
                    points.forEach { pt ->
                        Row {
                            Text("•", color = h.text, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.width(18.dp))
                            Text(pt, color = h.text, style = MaterialTheme.typography.bodyLarge)
                        }
                    }
                    val moodBad = c.contactMood in setOf("frustrated", "angry", "worried")
                    if (moodBad || c.complaint) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            c.contactMood?.takeIf { moodBad }?.let { Badge("Mood: $it", Tone.RED) }
                            if (c.complaint) Badge("Complaint", Tone.RED)
                        }
                    }
                    c.dateChange?.let { d ->
                        Row(
                            Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(h.redTint2)
                                .clickable { page.openTab(AppTab.COMMITMENTS) }.padding(14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(painterResource(R.drawable.hc_calendar_check), null, tint = h.redText2, modifier = Modifier.size(24.dp))
                            Spacer(Modifier.width(12.dp))
                            Column(Modifier.weight(1f)) {
                                Text(if (d.status == "accepted") "Date change accepted" else "Date change sent for approval", color = h.redText2,
                                    style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold))
                                Text("${dayMonth(d.from)} → ${dayMonth(d.to)}" + (d.days?.let { " · ${dayShift(it)}" } ?: ""), color = h.redText2,
                                    style = MaterialTheme.typography.bodyMedium)
                            }
                            Icon(painterResource(R.drawable.hc_chevron_right), null, tint = h.redText2, modifier = Modifier.size(22.dp))
                        }
                    }
                }
            }
        }
        item {
            SectionTitle(if (c.fromServer) "Suggested tasks" else "Tasks from this call") {
                if (!c.fromServer) Text("+ Add", color = h.redText, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold),
                    modifier = Modifier.clickableNoRipple { adding = true })
            }
        }
        item {
            HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp), radius = 20.dp) {
                if (c.tasks.isEmpty()) Text("No tasks came from this call.", color = h.muted, style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(18.dp))
                c.tasks.forEachIndexed { i, t ->
                    if (i > 0) HcDivider(0.dp)
                    val done = ticked[t.id] ?: t.isDone
                    Row(Modifier.fillMaxWidth().padding(start = 6.dp, end = 16.dp, top = 6.dp, bottom = 10.dp)) {
                        if (c.fromServer) Box(Modifier.size(44.dp), contentAlignment = Alignment.Center) {
                            Box(Modifier.size(8.dp).clip(CircleShape).background(h.muted))   // AI suggestion: ticked in H-Connect
                        } else Box(Modifier.size(44.dp).clip(CircleShape).clickable {
                            ticked[t.id] = !done
                            scope.launch {
                                val r = HConnectApi.setTaskStatus(page.base, page.session, t.id, if (!done) "DONE" else "TODO")
                                if (r !is HConnectApi.Result.Ok) { ticked.remove(t.id); page.say(actionError(r, "change tasks")) }
                            }
                        }, contentAlignment = Alignment.Center) {
                            Box(Modifier.size(22.dp).clip(CircleShape).background(if (done) h.green else h.card)
                                .then(if (done) Modifier else Modifier.border(2.dp, h.faint, CircleShape)), contentAlignment = Alignment.Center) {
                                if (done) Icon(painterResource(R.drawable.hc_check), null, tint = androidx.compose.ui.graphics.Color.White, modifier = Modifier.size(14.dp))
                            }
                        }
                        Column(Modifier.weight(1f).padding(top = 10.dp)) {
                            Text(t.title, color = if (done) h.muted else h.text, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold))
                            Text(listOfNotNull(t.due?.let { "Due " + dayMonth(HConnectTasks.dueDate(it)) }, t.assignedTo?.let {
                                if (it.equals(page.session.label, true)) "you" else it
                            }).joinToString(" · "), color = h.muted, style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
            }
        }
    }

    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("Delete this call?") },
            text = {
                Text(if (c != null && !c.fromServer && c.taskCount + c.tasks.size > 0)
                    "The recording, transcript, summary and the tasks created from this call will be deleted. This can't be undone."
                    else "The recording, transcript and summary will be deleted. This can't be undone.")
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmDelete = false
                    deleting = true
                    scope.launch {
                        val uploadId = c?.uploadId ?: e?.serverId
                        // H-Connect first: it holds the call and its tasks. Then our server's recording.
                        val r = if (c != null && !c.fromServer) {
                            HConnectApi.deleteCall(page.base, page.session, c.id).also { hc ->
                                if (hc is HConnectApi.Result.Ok && uploadId != null) ServerCalls.delete(ctx, page.session, uploadId)
                            }
                        } else if (uploadId != null) ServerCalls.delete(ctx, page.session, uploadId)
                        else HConnectApi.Result.Ok(Unit)
                        deleting = false
                        when (r) {
                            is HConnectApi.Result.Ok -> {
                                e?.let { AppSettings(ctx).markCallDeleted(it.key) }
                                page.say("Call deleted")
                                onDeleted()
                            }
                            HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
                            else -> page.say(actionError(r, "delete calls"))
                        }
                    }
                }) { Text("Delete", color = h.red) }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Cancel", color = h.text2) } },
        )
    }
    if (transcript && c != null) TranscriptSheet(c, page.session.label) { transcript = false }
    if (adding && c != null) {
        AddCallTaskDialog(onDismiss = { adding = false }) { title ->
            adding = false
            scope.launch {
                when (val r = HConnectApi.createTask(page.base, page.session, title, null, c.poNumber, c.id)) {
                    is HConnectApi.Result.Ok -> { page.say("Task added"); reloads++ }
                    else -> page.say(actionError(r, "add tasks"))
                }
            }
        }
    }
}

private fun sentences(text: String?): List<String> =
    text?.split(Regex("(?<=[.!?])\\s+"))?.map { it.trim() }?.filter { it.isNotBlank() }.orEmpty()

/**
 * Plays the recording: the phone's own file if it's still there, otherwise the copy on the upload
 * server (GET /me/recordings/{id}, only for the user who uploaded it).
 */
@Composable
private fun Player(localPath: String?, uploadId: Long?, token: String, durationHint: Int?) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    val settings = remember { AppSettings(ctx) }
    val player = remember { MediaPlayer() }
    var prepared by remember { mutableStateOf(false) }
    var preparing by remember { mutableStateOf(false) }
    var playing by remember { mutableStateOf(false) }
    var pos by remember { mutableFloatStateOf(0f) }
    var duration by remember { mutableIntStateOf((durationHint ?: 0) * 1000) }
    var speed by remember { mutableFloatStateOf(1f) }
    var error by remember { mutableStateOf<String?>(null) }
    val source = localPath ?: uploadId?.let { settings.serverUrl.trim().trimEnd('/').removeSuffix("/upload") + "/me/recordings/$it" }

    DisposableEffect(Unit) { onDispose { runCatching { player.release() } } }
    LaunchedEffect(playing) {
        while (playing) {
            runCatching { pos = player.currentPosition.toFloat() }
            delay(250)
        }
    }

    fun start() {
        if (source == null) { error = "The recording isn't available on this phone or the server"; return }
        if (prepared) { player.start(); playing = true; return }
        preparing = true
        runCatching {
            if (localPath != null) player.setDataSource(localPath)
            else player.setDataSource(ctx, Uri.parse(source), mapOf("Authorization" to "Bearer $token"))
            player.setOnPreparedListener {
                prepared = true; preparing = false; duration = it.duration
                it.playbackParams = PlaybackParams().setSpeed(speed); it.start(); playing = true
            }
            player.setOnCompletionListener { playing = false; pos = 0f; it.seekTo(0) }
            player.setOnErrorListener { _, _, _ -> preparing = false; playing = false; error = "Couldn't play the recording"; true }
            player.prepareAsync()
        }.onFailure { preparing = false; error = "Couldn't play the recording" }
    }

    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(60.dp).clip(CircleShape).background(h.red).clickable {
                if (playing) { player.pause(); playing = false } else start()
            }, contentAlignment = Alignment.Center) {
                if (preparing) androidx.compose.material3.CircularProgressIndicator(color = h.onRed, strokeWidth = 2.dp, modifier = Modifier.size(24.dp))
                else Icon(painterResource(if (playing) R.drawable.hc_pause else R.drawable.hc_play), if (playing) "Pause" else "Play",
                    tint = h.onRed, modifier = Modifier.size(26.dp))
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                // The design's plain bar: tap anywhere on it to jump there.
                val frac = if (duration > 0) (pos / duration).coerceIn(0f, 1f) else 0f
                Box(
                    Modifier.fillMaxWidth().height(28.dp).pointerInput(prepared, duration) {
                        detectTapGestures { o -> if (prepared && duration > 0) { pos = o.x / size.width * duration; player.seekTo(pos.toInt()) } }
                    },
                    contentAlignment = Alignment.CenterStart,
                ) {
                    Box(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)).background(h.border))
                    Box(Modifier.fillMaxWidth(frac).height(6.dp).clip(RoundedCornerShape(3.dp)).background(h.red))
                }
                Row {
                    Text(clock((pos / 1000).toInt()), color = h.muted, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                    Text(clock(duration / 1000), color = h.muted, style = MaterialTheme.typography.bodySmall)
                }
            }
            Spacer(Modifier.width(10.dp))
            Box(Modifier.clip(RoundedCornerShape(12.dp)).border(1.dp, h.border, RoundedCornerShape(12.dp)).clickable {
                speed = when (speed) { 1f -> 1.5f; 1.5f -> 2f; else -> 1f }
                if (prepared) runCatching { val was = player.isPlaying; player.playbackParams = PlaybackParams().setSpeed(speed); if (!was) player.pause() }
            }.padding(horizontal = 12.dp, vertical = 10.dp)) {
                Text("${if (speed % 1f == 0f) speed.toInt() else speed}×", color = h.text, style = MaterialTheme.typography.titleSmall)
            }
        }
        error?.let { Text(it, color = h.redText, style = MaterialTheme.typography.bodySmall) }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TranscriptSheet(c: Call, ownerName: String, onClose: () -> Unit) {
    val h = LocalHc.current
    ModalBottomSheet(onDismissRequest = onClose, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = h.bg,
        shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp)) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(start = 20.dp, end = 20.dp, bottom = 36.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Transcript", color = h.text, style = MaterialTheme.typography.headlineSmall)
            Text(if (c.turns.isNotEmpty()) "Marathi, speakers separated automatically. May contain mistakes." else "Marathi, as recognised automatically.",
                color = h.muted, style = MaterialTheme.typography.bodySmall)
            if (c.turns.isEmpty()) {
                Text(c.transcriptText.orEmpty(), color = h.text, style = MaterialTheme.typography.bodyLarge)
            } else c.turns.forEach { t ->
                val mine = t.role == "owner"
                Column(Modifier.fillMaxWidth(), horizontalAlignment = if (mine) Alignment.End else Alignment.Start) {
                    Text(
                        (if (mine) ownerName else when (t.role) { "contact" -> c.contactName ?: "Contact"; else -> "Speaker ${t.speaker}" }) +
                            " · " + clock(t.start.toInt()),
                        color = h.muted, style = MaterialTheme.typography.labelMedium,
                    )
                    Text(t.text, color = if (mine) h.onRed else h.text, style = MaterialTheme.typography.bodyLarge,
                        modifier = Modifier.fillMaxWidth(0.85f).clip(RoundedCornerShape(16.dp)).background(if (mine) h.red else h.card)
                            .border(1.dp, if (mine) h.red else h.border, RoundedCornerShape(16.dp)).padding(12.dp))
                }
            }
        }
    }
}

@Composable
private fun LinkPoDialog(call: Call, onDismiss: () -> Unit, onLink: (String) -> Unit) {
    val h = LocalHc.current
    var po by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Link to a PO") },
        text = { OutlinedTextField(po, { po = it.uppercase() }, placeholder = { Text("PO-2412-0164") }, singleLine = true) },
        confirmButton = { TextButton(onClick = { onLink(po.trim()) }, enabled = po.isNotBlank()) { Text("Link", color = h.red) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = h.text2) } },
    )
}

@Composable
private fun AddCallTaskDialog(onDismiss: () -> Unit, onAdd: (String) -> Unit) {
    val h = LocalHc.current
    var title by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Add a task from this call") },
        text = { OutlinedTextField(title, { title = it }, placeholder = { Text("What needs doing?") }, minLines = 2) },
        confirmButton = { TextButton(onClick = { onAdd(title.trim()) }, enabled = title.isNotBlank()) { Text("Add", color = h.red) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = h.text2) } },
    )
}
