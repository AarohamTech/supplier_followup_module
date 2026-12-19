package com.harmony.callsync.ui

import android.app.DatePickerDialog
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.harmony.callsync.R
import com.harmony.callsync.auth.HConnectApi
import com.harmony.callsync.auth.HConnectApi.Commitment
import kotlinx.coroutines.launch
import java.time.LocalDate

private enum class CFilter(val key: String, val label: String) {
    TO_REVIEW("to_review", "To review"), SLIPPED("slipped", "Slipped"), PULLED_IN("pulled_in", "Pulled in"), ACCEPTED("accepted", "Accepted")
}

/** Commitments: supplier date changes picked up from calls, email or WhatsApp (GET /api/me/commitments). */
@Composable
internal fun CommitmentsScreen(page: PageCtx) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var filter by rememberSaveable { mutableStateOf(CFilter.TO_REVIEW) }
    var list by remember { mutableStateOf<List<Commitment>>(emptyList()) }
    var state by remember { mutableStateOf<LoadState>(LoadState.Loading) }
    var reloads by remember { mutableIntStateOf(0) }
    var rejecting by remember { mutableStateOf<Commitment?>(null) }
    var searching by remember { mutableStateOf(false) }
    var search by remember { mutableStateOf("") }

    LaunchedEffect(filter, reloads, page.session.accessToken) {
        if (list.isEmpty()) state = LoadState.Loading
        when (val r = HConnectApi.commitments(page.base, page.session, filter.key)) {
            is HConnectApi.Result.Ok -> { list = r.value; state = if (r.value.isEmpty()) LoadState.Empty else LoadState.Ready }
            HConnectApi.Result.NotAvailable -> { list = emptyList(); state = LoadState.NotAvailable }
            HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
            is HConnectApi.Result.Refused -> state = LoadState.Error(r.message)
            is HConnectApi.Result.Failure -> state = LoadState.Error(r.message)
        }
    }

    fun done(r: HConnectApi.Result<Unit>, ok: String, what: String) {
        if (r is HConnectApi.Result.Ok) { page.say(ok); reloads++; page.refreshCounts() } else page.say(actionError(r, what))
    }

    fun pickNewDate(c: Commitment) {
        val start = c.newDate ?: LocalDate.now()
        DatePickerDialog(ctx, { _, y, m, d ->
            val date = LocalDate.of(y, m + 1, d)
            scope.launch { done(HConnectApi.counterCommitment(page.base, page.session, c.id, date, null), "Proposed ${dayMonth(date)} to ${c.supplier}", "propose dates") }
        }, start.year, start.monthValue - 1, start.dayOfMonth).show()
    }

    val s = page.summary
    val shown = list.filter { c ->
        search.isBlank() || listOfNotNull(c.supplier, c.poNumber, c.item, c.quote).joinToString(" ").contains(search.trim(), true)
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        item {
            HcHeader("Commitments", eyebrow = "Supplier promises") {
                CircleButton(R.drawable.hc_search, "Search commitments", { searching = !searching; if (!searching) search = "" })
                ProfileAvatar(page.session.label, page.onProfile)
            }
        }
        if (searching) item { SearchField(search, { search = it }, "Search supplier, PO, item") }
        item {
            Row(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                val known = s != null || state == LoadState.Ready || state == LoadState.Empty
                StatCard(if (known) "${s?.commitmentsToReview ?: list.count { it.toReview }}" else "—", "To review", Modifier.weight(1f))
                StatCard(if (known) "${s?.commitmentsSlipped ?: list.count { it.daysChange > 0 }}" else "—", "Slipped", Modifier.weight(1f), tone = Tone.RED)
                StatCard(s?.commitmentsOnTimePct?.let { "$it%" } ?: "—", "On time", Modifier.weight(1f))
            }
        }
        item {
            FilterChips(CFilter.entries, filter, { if (it == filter && state == LoadState.Ready) "${it.label} · ${list.size}" else it.label }) { filter = it }
        }
        if (state != LoadState.Ready) item { PageState(state, "Supplier date changes to review") { reloads++ } }
        items(shown, key = { it.id }) { c ->
            CommitmentCard(
                c,
                onAccept = { scope.launch { done(HConnectApi.acceptCommitment(page.base, page.session, c.id), "Accepted ${dayMonth(c.newDate)} from ${c.supplier}", "accept dates") } },
                onReject = { rejecting = c },
                onNewDate = { pickNewDate(c) },
            )
        }
    }

    rejecting?.let { c ->
        ReasonDialog("Reject the new date?", "Reason (the buyer follows up with ${c.supplier})", "Reject", onDismiss = { rejecting = null }) { reason ->
            rejecting = null
            scope.launch { done(HConnectApi.rejectCommitment(page.base, page.session, c.id, reason), "Rejected the new date", "reject dates") }
        }
    }
}

@Composable
private fun CommitmentCard(c: Commitment, onAccept: () -> Unit, onReject: () -> Unit, onNewDate: () -> Unit) {
    val h = LocalHc.current
    HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                InitialsSquare(c.supplier)
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    Text(c.supplier, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold), color = h.text,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(listOfNotNull(c.poNumber, c.item).joinToString(" · "), color = h.muted, style = MaterialTheme.typography.bodyMedium,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(h.subtle).padding(horizontal = 18.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column {
                    Text("PO date", color = h.muted, style = MaterialTheme.typography.bodyMedium)
                    Text(dayMonth(c.originalDate), color = h.muted,
                        style = MaterialTheme.typography.titleLarge.copy(textDecoration = TextDecoration.LineThrough, fontWeight = FontWeight.Medium))
                }
                Icon(painterResource(R.drawable.hc_arrow_left), null, tint = h.muted,
                    modifier = Modifier.padding(horizontal = 14.dp).size(22.dp).graphicsLayer { scaleX = -1f })  // left arrow mirrored: old → new
                Column(Modifier.weight(1f)) {
                    Text("New date", color = h.muted, style = MaterialTheme.typography.bodyMedium)
                    Text(dayMonth(c.newDate), color = h.text, style = MaterialTheme.typography.headlineSmall.copy(fontSize = 26.sp))
                }
                if (c.daysChange != 0) Badge(dayShift(c.daysChange), if (c.daysChange >= 5) Tone.RED else if (c.daysChange > 0) Tone.AMBER else Tone.GREEN, big = true)
            }
            if (c.quote != null || c.saidAt != null) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(painterResource(R.drawable.hc_message), null, tint = h.muted, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text(sourceLine(c), color = h.muted, style = MaterialTheme.typography.bodyMedium)
                    }
                    c.quote?.let { Text("“$it”", color = h.text, style = MaterialTheme.typography.bodyLarge.copy(fontSize = 18.sp)) }
                }
            }
            c.impact?.let {
                Row(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(h.redTint2).padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(painterResource(R.drawable.hc_alert), null, tint = h.redText, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.width(10.dp))
                    Text(it, color = h.redText, style = MaterialTheme.typography.titleSmall)
                }
            }
            if (c.toReview) {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    GreyButton("Reject", onReject, Modifier.weight(1f))
                    OutlineButton("New date", onNewDate, Modifier.weight(1f))
                    RedButton("Accept", onAccept, Modifier.weight(1f))
                }
            } else {
                Badge(c.status.replace('_', ' ').replaceFirstChar(Char::uppercase),
                    if (c.status.equals("accepted", true)) Tone.GREEN else Tone.GREY)
            }
        }
    }
}

private fun sourceLine(c: Commitment): String {
    val how = when (c.source?.lowercase()) {
        "call" -> "Said on a call"
        "email" -> "Email reply"
        "whatsapp" -> "WhatsApp"
        else -> "Noted"
    }
    return listOfNotNull(how, c.saidBy, c.saidAt?.let { if (c.source == "email") dayMonthTime(it) else dayMonth(it) }).joinToString(" · ")
}
