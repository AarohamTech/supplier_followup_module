package com.harmony.callsync.ui

import android.app.DatePickerDialog
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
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
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.harmony.callsync.R
import com.harmony.callsync.auth.HConnectApi
import com.harmony.callsync.auth.HConnectTasks
import com.harmony.callsync.auth.HConnectTasks.Task
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

private enum class Scope(val key: String, val label: String) { MINE("mine", "Mine"), TEAM("team", "Team"), DONE("done", "Done") }

/**
 * Tasks (home tab): "Mine" is the live GET /api/me/tasks. "Team" and "Done", ticking a task done and
 * "+" (new task) use the H-Connect additions in docs/HCONNECT_MOBILE_PAGES_API.md; until H-Connect has
 * them the page says so, or opens the task on the website.
 */
@Composable
internal fun TasksScreen(page: PageCtx, setupBanner: (@Composable () -> Unit)? = null) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var which by rememberSaveable { mutableStateOf(Scope.MINE) }
    var mine by remember { mutableStateOf<List<Task>?>(null) }
    var other by remember { mutableStateOf<List<Task>>(emptyList()) }
    var state by remember { mutableStateOf<LoadState>(LoadState.Loading) }
    var reloads by remember { mutableIntStateOf(0) }
    var overdueOnly by rememberSaveable { mutableStateOf(false) }
    var searching by remember { mutableStateOf(false) }
    var search by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf<Task?>(null) }
    var creating by remember { mutableStateOf(false) }
    /** Ticked here, waiting for H-Connect's answer: shown done at once. */
    val ticked = remember { mutableStateMapOf<Long, Boolean>() }
    val openWeb = { url: String -> runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } }

    LaunchedEffect(reloads, page.session.accessToken) {
        when (val r = HConnectTasks.myTasks(page.base, page.session, limit = 1000)) {
            is HConnectTasks.Result.Success -> { mine = r.tasks; if (which == Scope.MINE) state = LoadState.Ready }
            is HConnectTasks.Result.Failure -> if (which == Scope.MINE) state = LoadState.Error(r.message)
            HConnectTasks.Result.SignInNeeded -> page.onSignInNeeded()
        }
    }
    LaunchedEffect(which, reloads) {
        if (which == Scope.MINE) { state = if (mine == null) LoadState.Loading else LoadState.Ready; return@LaunchedEffect }
        state = LoadState.Loading
        when (val r = HConnectApi.tasks(page.base, page.session, which.key)) {
            is HConnectApi.Result.Ok -> { other = r.value; state = if (r.value.isEmpty()) LoadState.Empty else LoadState.Ready }
            HConnectApi.Result.NotAvailable -> state = LoadState.NotAvailable
            HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
            is HConnectApi.Result.Refused -> state = LoadState.Error(r.message)
            is HConnectApi.Result.Failure -> state = LoadState.Error(r.message)
        }
    }
    LaunchedEffect(Unit) { while (true) { delay(Duration.ofMinutes(5).toMillis()); reloads++ } }

    fun toggle(t: Task) {
        val done = !(ticked[t.id] ?: t.isDone)
        ticked[t.id] = done
        scope.launch {
            when (val r = HConnectApi.setTaskStatus(page.base, page.session, t.id, if (done) "DONE" else "TODO")) {
                is HConnectApi.Result.Ok -> { page.say(if (done) "Marked done" else "Opened again"); reloads++; page.refreshCounts() }
                HConnectApi.Result.NotAvailable -> {
                    ticked.remove(t.id)
                    page.say("Mark tasks done on H-Connect for now")
                    openWeb(HConnectTasks.webUrl(page.base, t.id))
                }
                else -> { ticked.remove(t.id); page.say(actionError(r, "change tasks")) }
            }
        }
    }

    val now = Instant.now()
    val today = LocalDate.now()
    val all = mine.orEmpty()
    val open = all.filter { !it.isDone }
    val dueToday = open.filter { it.isDueToday(today) || it.isOverdue(now) }
    val leftToday = dueToday.count { ticked[it.id] != true }
    val overdue = open.count { it.isOverdue(now) }
    val list = (if (which == Scope.MINE) open else other)
        .filter { !overdueOnly || which != Scope.MINE || it.isOverdue(now) }
        .filter { t -> search.isBlank() || listOfNotNull(t.title, t.description, t.supplierName, t.poNumber, t.material).joinToString(" ").contains(search.trim(), true) }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        item {
            HcHeader("Tasks", greeting = "${greeting()}, ${firstName(page.session.label)}") {
                CircleButton(R.drawable.hc_search, "Search tasks", { searching = !searching; if (!searching) search = "" })
                CircleButton(R.drawable.hc_plus, "New task", { creating = true }, style = CircleStyle.RED)
                ProfileAvatar(page.session.label, page.onProfile)
            }
        }
        setupBanner?.let { b -> item { b() } }
        if (searching) item { SearchField(search, { search = it }, "Search title, PO, supplier") }
        item {
            Row(Modifier.fillMaxWidth().height(204.dp).padding(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                InkCard(Modifier.weight(1f).fillMaxHeight(), radius = 24.dp) {
                    Column(Modifier.fillMaxSize().padding(18.dp), verticalArrangement = Arrangement.SpaceBetween) {
                        Column {
                            Text("Today", color = h.onInk, style = MaterialTheme.typography.headlineSmall.copy(fontSize = 24.sp))
                            Text(if (mine == null) "Loading…" else "$leftToday left of ${dueToday.size}", color = h.onInkMuted,
                                style = MaterialTheme.typography.bodyMedium)
                        }
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            val frac = if (dueToday.isEmpty()) 0f else (dueToday.size - leftToday).toFloat() / dueToday.size
                            Box(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)).background(Color(0xFF374151))) {
                                Box(Modifier.fillMaxWidth(frac).height(6.dp).clip(RoundedCornerShape(3.dp)).background(Color(0xFFF87171)))
                            }
                            Text(nextLine(dueToday.filter { ticked[it.id] != true }, now), color = h.onInkMuted,
                                style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                Column(Modifier.weight(1f).fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    CountTile("To do", open.count { it.status.equals("TODO", true) }, R.drawable.hc_check_circle, Modifier.weight(1f))
                    CountTile("In progress", open.count { it.status.equals("IN_PROGRESS", true) }, R.drawable.hc_clock, Modifier.weight(1f))
                }
            }
        }
        if (overdue > 0 && which == Scope.MINE) {
            item {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 20.dp).clip(RoundedCornerShape(16.dp)).background(h.redTint2)
                        .border(1.dp, h.redBorder, RoundedCornerShape(16.dp)).padding(start = 14.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(painterResource(R.drawable.hc_alert), null, tint = h.redText2, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(10.dp))
                    Text("$overdue task${if (overdue == 1) "" else "s"} overdue", color = h.redText2,
                        style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold), modifier = Modifier.weight(1f))
                    Text(if (overdueOnly) "All" else "Show", color = h.redText2, style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold),
                        modifier = Modifier.clip(RoundedCornerShape(10.dp)).background(h.card).clickable { overdueOnly = !overdueOnly }
                            .padding(horizontal = 14.dp, vertical = 9.dp))
                }
            }
        }
        item {
            Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(if (overdueOnly && which == Scope.MINE) "Overdue" else "My tasks", style = MaterialTheme.typography.headlineSmall,
                    color = h.text, modifier = Modifier.weight(1f))
                Segmented(Scope.entries, which, { it.label }, { which = it })
            }
        }
        if (state != LoadState.Ready || list.isEmpty()) {
            item {
                PageState(if (state == LoadState.Ready) LoadState.Empty else state, when (which) {
                    Scope.TEAM -> "Your team's tasks"; Scope.DONE -> "Tasks you've finished"; else -> "Your tasks"
                }) { reloads++ }
            }
        } else {
            item {
                HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp), radius = 20.dp) {
                    Column(Modifier.padding(vertical = 4.dp)) {
                        list.forEachIndexed { i, t ->
                            if (i > 0) HcDivider(0.dp)
                            TaskRow(t, ticked[t.id] ?: t.isDone, now, today, onToggle = { toggle(t) }, onOpen = { selected = t })
                        }
                    }
                }
            }
        }
    }

    selected?.let { task ->
        TaskSheet(
            task, now,
            onOpenWeb = { openWeb(HConnectTasks.webUrl(page.base, task.id)) },
            onOpenCall = { callId -> page.openCall(callId) },
        ) { selected = null }
    }
    if (creating) {
        NewTaskDialog(onDismiss = { creating = false }) { title, due ->
            creating = false
            scope.launch {
                when (val r = HConnectApi.createTask(page.base, page.session, title, due, null, null)) {
                    is HConnectApi.Result.Ok -> { page.say("Task added"); reloads++; page.refreshCounts() }
                    HConnectApi.Result.NotAvailable -> { page.say("Add tasks on H-Connect for now"); openWeb(page.base.trimEnd('/') + "/tasks") }
                    else -> page.say(actionError(r, "add tasks"))
                }
            }
        }
    }
}

@Composable
private fun CountTile(label: String, count: Int, icon: Int, modifier: Modifier) {
    val h = LocalHc.current
    HcCard(modifier.fillMaxWidth(), radius = 20.dp) {
        Row(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(label, color = h.muted, style = MaterialTheme.typography.bodyMedium)
                Text("$count", color = h.text, style = MaterialTheme.typography.headlineSmall.copy(fontSize = 26.sp))
            }
            Box(Modifier.size(36.dp).clip(CircleShape).background(h.subtle), contentAlignment = Alignment.Center) {
                Icon(painterResource(icon), null, tint = h.text, modifier = Modifier.size(18.dp))
            }
        }
    }
}

@Composable
private fun TaskRow(t: Task, done: Boolean, now: Instant, today: LocalDate, onToggle: () -> Unit, onOpen: () -> Unit) {
    val h = LocalHc.current
    val overdue = !done && t.isOverdue(now)
    Row(Modifier.fillMaxWidth().clickable(onClick = onOpen).padding(start = 6.dp, end = 16.dp, top = 6.dp, bottom = 10.dp), verticalAlignment = Alignment.Top) {
        Box(Modifier.size(44.dp).clip(CircleShape).clickable(onClick = onToggle), contentAlignment = Alignment.Center) {
            Box(
                Modifier.size(22.dp).clip(CircleShape).background(if (done) h.green else h.card)
                    .then(if (done) Modifier else Modifier.border(2.dp, h.faint, CircleShape)),
                contentAlignment = Alignment.Center,
            ) { if (done) Icon(painterResource(R.drawable.hc_check), "Done", tint = Color.White, modifier = Modifier.size(14.dp)) }
        }
        Column(Modifier.weight(1f).padding(top = 10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(t.title, color = if (done) h.muted else h.text, maxLines = 2, overflow = TextOverflow.Ellipsis,
                style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold,
                    textDecoration = if (done) TextDecoration.LineThrough else null))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(dueText(t, now, today), color = when { done -> h.muted; overdue -> h.redText; t.isDueToday(today) -> h.text; else -> h.muted },
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold))
                tagFor(t)?.let {
                    Text("  ·  ", color = h.faint, style = MaterialTheme.typography.bodyMedium)
                    RefChip(it)
                }
                if (t.aiReviewSuggested) { Spacer(Modifier.width(6.dp)); Badge("Check", Tone.AMBER) }
            }
        }
    }
}

/** "PO-2412-0164", "Commitment", "From call", or the source. */
private fun tagFor(t: Task): String? = when {
    t.poNumber != null -> t.poNumber
    t.fromCall -> "From call"
    t.source.equals("COMMITMENT", true) -> "Commitment"
    else -> t.source?.lowercase()?.replaceFirstChar(Char::uppercase)
}

private fun dueText(t: Task, now: Instant, today: LocalDate): String {
    val due = t.due ?: return "No due date"
    val date = HConnectTasks.dueDate(due)
    val timed = due.atOffset(ZoneOffset.UTC).toLocalTime() != LocalTime.MIDNIGHT
    val time = if (timed) due.atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("h a", Locale.ENGLISH).let {
        if (due.atZone(ZoneId.systemDefault()).minute != 0) DateTimeFormatter.ofPattern("h:mm a", Locale.ENGLISH) else it
    }) else null
    return when {
        t.isOverdue(now) && date.isBefore(today) -> {
            val days = Duration.between(date.atStartOfDay(), today.atStartOfDay()).toDays()
            "Overdue $days day${if (days == 1L) "" else "s"}"
        }
        date == today -> "Today" + (time?.let { ", $it" } ?: "")
        date == today.plusDays(1) -> "Tomorrow" + (time?.let { ", $it" } ?: "")
        else -> dayMonth(date)
    }
}

private fun nextLine(left: List<Task>, now: Instant): String {
    val next = left.filter { it.due != null && it.due.atOffset(ZoneOffset.UTC).toLocalTime() != LocalTime.MIDNIGHT && it.due.isAfter(now) }
        .minByOrNull { it.due!! }
    return when {
        next != null -> "Next: " + next.due!!.atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("h:mm a", Locale.ENGLISH))
        left.isEmpty() -> "All done for today"
        else -> "Next: " + left.first().title
    }
}

private fun greeting(): String = when (LocalTime.now().hour) {
    in 5..11 -> "Good morning"
    in 12..16 -> "Good afternoon"
    else -> "Good evening"
}

private fun firstName(label: String): String = label.trim().split(' ').firstOrNull()?.takeIf { it.isNotBlank() } ?: label

@Composable
private fun NewTaskDialog(onDismiss: () -> Unit, onCreate: (String, LocalDate?) -> Unit) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    var title by remember { mutableStateOf("") }
    var due by remember { mutableStateOf<LocalDate?>(LocalDate.now()) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("New task") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                OutlinedTextField(title, { title = it }, placeholder = { Text("What needs doing?") }, minLines = 2)
                OutlineButton("Due ${due?.let { dayMonthYear(it) } ?: "—"}", {
                    val d = due ?: LocalDate.now()
                    DatePickerDialog(ctx, { _, y, m, day -> due = LocalDate.of(y, m + 1, day) }, d.year, d.monthValue - 1, d.dayOfMonth).show()
                }, Modifier.fillMaxWidth(), icon = R.drawable.hc_calendar, height = 46.dp)
            }
        },
        confirmButton = { TextButton(onClick = { onCreate(title.trim(), due) }, enabled = title.isNotBlank()) { Text("Add", color = h.red) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = h.text2) } },
    )
}

// ---------------------------------------------------------------------------- details

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun TaskSheet(task: Task, now: Instant, onOpenWeb: () -> Unit, onOpenCall: (Long) -> Unit, onClose: () -> Unit) {
    val h = LocalHc.current
    ModalBottomSheet(
        onDismissRequest = onClose,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = h.bg,
        shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
    ) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(start = 20.dp, end = 20.dp, bottom = 36.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            HcCard(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("TASK-${task.id}", color = h.muted, style = MaterialTheme.typography.labelLarge)
                    Text(task.title, color = h.text, style = MaterialTheme.typography.headlineSmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Badge(pretty(task.status), if (task.isDone) Tone.GREEN else Tone.GREY)
                        task.priority?.let { Badge(pretty(it), if (it.equals("HIGH", true)) Tone.RED else if (it.equals("MEDIUM", true)) Tone.AMBER else Tone.GREY) }
                        if (task.fromCall) Badge("AI · from call", Tone.GREY)
                        if (task.aiReviewSuggested) Badge("Check before acting", Tone.AMBER)
                    }
                    Text(task.due?.let { (if (task.isOverdue(now)) "Overdue · " else "Due ") + dayMonthYear(HConnectTasks.dueDate(it)) } ?: "No due date",
                        color = if (task.isOverdue(now)) h.redText else h.muted, style = MaterialTheme.typography.bodyMedium)
                    task.description?.let { Text(it, color = h.text, style = MaterialTheme.typography.bodyLarge) }
                }
            }
            task.sourceCall?.let { c -> FromCallCard(task, c, onOpenCall) }
            task.aiSummary?.let {
                HcCard(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(18.dp)) {
                        Text("AI summary", color = h.text, style = MaterialTheme.typography.titleMedium)
                        Spacer(Modifier.height(6.dp))
                        Text(it, color = h.text2, style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
            val rows = listOfNotNull(
                "Assignee" to (task.assignedTo ?: "Unassigned"),
                task.assignedBy?.let { "Assigned by" to it },
                task.supplierName?.let { "Supplier" to it },
                task.poNumber?.let { "PO" to it },
                task.material?.let { "Material" to it },
                task.progress?.let { "Progress" to "$it%" },
                task.created?.let { "Created" to "${Duration.between(it, now).toDays().coerceAtLeast(0)} days ago" },
            )
            HcCard(Modifier.fillMaxWidth()) {
                rows.forEachIndexed { i, (k, v) ->
                    if (i > 0) HcDivider()
                    Row(Modifier.padding(horizontal = 18.dp, vertical = 13.dp)) {
                        Text(k, color = h.muted, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.width(110.dp))
                        Text(v, color = h.text, style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                    }
                }
            }
            RedButton("Open in H-Connect", onOpenWeb, Modifier.fillMaxWidth(), height = 54.dp)
        }
    }
}

/** "From call": the recorded call this task came from, as H-Connect stored it. */
@Composable
private fun FromCallCard(task: Task, c: HConnectTasks.SourceCall, onOpenCall: (Long) -> Unit) {
    val h = LocalHc.current
    HcCard(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(painterResource(R.drawable.hc_phone), null, tint = h.redText, modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(8.dp))
                Text("From call", color = h.text, style = MaterialTheme.typography.titleMedium)
            }
            Text(listOfNotNull(c.contactName, c.phoneNumber, c.startedAt?.let { dayMonthTime(it) }).joinToString(" · "),
                color = h.muted, style = MaterialTheme.typography.bodyMedium)
            c.summary?.let { Text(it, color = h.text, style = MaterialTheme.typography.bodyMedium) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                c.contactMood?.takeIf { it != "unclear" }?.let { mood ->
                    Badge("Mood: $mood", if (mood in setOf("frustrated", "angry", "worried")) Tone.RED else Tone.GREEN)
                }
                if (c.complaint) Badge("Complaint", Tone.RED)
                c.escalationRisk?.takeIf { it == "medium" || it == "high" }?.let { Badge("Escalation: $it", Tone.AMBER) }
            }
            task.aiEvidence?.let { Text("Said in the call: “$it”", color = h.text2, style = MaterialTheme.typography.bodySmall) }
            task.aiConfidence?.let { Text("AI confidence ${(it * 100).toInt()}%", color = h.muted, style = MaterialTheme.typography.bodySmall) }
            if (c.callId >= 0) OutlineButton("Open call", { onOpenCall(c.callId) }, Modifier.fillMaxWidth(), icon = R.drawable.hc_phone, height = 46.dp)
        }
    }
}

private fun pretty(key: String): String = when (key.uppercase()) {
    "TODO" -> "To do"
    "IN_PROGRESS" -> "In progress"
    "DONE" -> "Done"
    else -> key.replace('_', ' ').lowercase().replaceFirstChar(Char::uppercase)
}
