package com.harmony.callsync.ui

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.harmony.callsync.R
import com.harmony.callsync.auth.HConnectApi
import com.harmony.callsync.auth.HConnectApi.Po
import kotlinx.coroutines.launch

private enum class PoFilter(val key: String, val label: String) {
    PENDING("pending", "Pending"), URGENT("urgent", "Urgent"), OVER_BUDGET("over_budget", "Over budget"), APPROVED("approved", "Approved")
}

/** PO Approvals: purchase orders waiting on this user, from H-Connect (GET /api/me/po-approvals). */
@Composable
internal fun PoApprovalsScreen(page: PageCtx) {
    val h = LocalHc.current
    val scope = rememberCoroutineScope()
    var filter by rememberSaveable { mutableStateOf(PoFilter.PENDING) }
    var list by remember { mutableStateOf<List<Po>>(emptyList()) }
    var state by remember { mutableStateOf<LoadState>(LoadState.Loading) }
    var reloads by remember { mutableIntStateOf(0) }
    var openId by rememberSaveable { mutableStateOf<Long?>(null) }
    var searching by remember { mutableStateOf(false) }
    var search by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf<Po?>(null) }
    var rejecting by remember { mutableStateOf<Po?>(null) }

    LaunchedEffect(filter, reloads, page.session.accessToken) {
        if (list.isEmpty()) state = LoadState.Loading
        when (val r = HConnectApi.poApprovals(page.base, page.session, filter.key)) {
            is HConnectApi.Result.Ok -> { list = r.value; state = if (r.value.isEmpty()) LoadState.Empty else LoadState.Ready }
            HConnectApi.Result.NotAvailable -> { list = emptyList(); state = LoadState.NotAvailable }
            HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
            is HConnectApi.Result.Refused -> state = LoadState.Error(r.message)
            is HConnectApi.Result.Failure -> state = LoadState.Error(r.message)
        }
    }

    fun approve(po: Po) = scope.launch {
        when (val r = HConnectApi.approvePo(page.base, page.session, po.id, null)) {
            is HConnectApi.Result.Ok -> { page.say("Approved ${po.number}"); openId = null; reloads++; page.refreshCounts() }
            else -> page.say(actionError(r, "approve POs"))
        }
    }

    openId?.let { id ->
        PoDetailPage(page, id, onBack = { openId = null }, onApprove = { confirm = it }, onReject = { rejecting = it })
    } ?: run {
        val s = page.summary
        val shown = list.filter { po ->
            search.isBlank() || listOf(po.number, po.supplier, po.raisedBy.orEmpty()).joinToString(" ").contains(search.trim(), true)
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            item {
                HcHeader("PO Approvals", eyebrow = page.session.company?.label ?: "H-Connect") {
                    CircleButton(R.drawable.hc_search, "Search POs", { searching = !searching; if (!searching) search = "" })
                    ProfileAvatar(page.session.label, page.onProfile)
                }
            }
            if (searching) item { SearchField(search, { search = it }, "Search PO, supplier, buyer") }
            item {
                InkCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                    Column(Modifier.padding(18.dp)) {
                        Text("WAITING ON YOU", color = androidx.compose.ui.graphics.Color(0xFFF87171),
                            style = MaterialTheme.typography.labelLarge.copy(letterSpacing = 1.2.sp))
                        // Unknown (H-Connect not answering yet) is a dash, never a misleading 0.
                        val known = s != null || state == LoadState.Ready || state == LoadState.Empty
                        val value = s?.poPendingValue ?: list.filter { it.pending }.sumOf { it.value ?: 0.0 }.takeIf { list.isNotEmpty() }
                        val count = s?.poPending ?: list.count { it.pending }
                        fun n(x: Int) = if (known) "$x" else "—"
                        Text(inrShort(value), color = h.onInk, style = MaterialTheme.typography.displaySmall.copy(fontWeight = FontWeight.Bold, fontSize = 46.sp))
                        Text(if (known) "across $count purchase order${if (count == 1) "" else "s"}" else "waiting for H-Connect", color = h.onInkMuted, style = MaterialTheme.typography.bodyLarge)
                        Spacer(Modifier.height(16.dp))
                        val labelScale = remember { androidx.compose.runtime.mutableFloatStateOf(1f) }
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            InkStat(n(s?.poUrgent ?: list.count { it.urgent }), "Urgent", androidx.compose.ui.graphics.Color(0xFFF87171), Modifier.weight(1f), labelScale)
                            InkStat(n(s?.poOverBudget ?: list.count { it.overBudget }), "Over budget", androidx.compose.ui.graphics.Color(0xFFFBBF24), Modifier.weight(1f), labelScale)
                            InkStat(s?.poOldestWaitDays?.let { "$it d" } ?: list.mapNotNull { it.waitingSince }.minOrNull()?.let { waitedDays(it) } ?: "—",
                                "Oldest wait", h.onInk, Modifier.weight(1f), labelScale)
                        }
                    }
                }
            }
            item {
                FilterChips(PoFilter.entries, filter, { if (it == PoFilter.PENDING && state == LoadState.Ready && it == filter) "Pending · ${list.size}" else it.label }) {
                    filter = it
                }
            }
            item {
                SectionTitle(if (filter == PoFilter.APPROVED) "Approved by you" else "Needs your approval")
            }
            if (state != LoadState.Ready) item { PageState(state, "Purchase orders waiting for your approval") { reloads++ } }
            items(shown, key = { it.id }) { po ->
                PoCard(po, onOpen = { openId = po.id }, onApprove = { confirm = po }, onReject = { rejecting = po })
            }
        }
    }

    confirm?.let { po ->
        AlertDialog(
            onDismissRequest = { confirm = null },
            title = { Text("Approve ${po.number}?") },
            text = { Text("${po.supplier} · ${inr(po.value)}") },
            confirmButton = { TextButton(onClick = { confirm = null; approve(po) }) { Text("Approve", color = h.red) } },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("Cancel", color = h.text2) } },
        )
    }
    rejecting?.let { po ->
        ReasonDialog(
            title = "Reject ${po.number}?", hint = "Reason (the buyer sees this)", action = "Reject",
            onDismiss = { rejecting = null },
        ) { reason ->
            rejecting = null
            scope.launch {
                when (val r = HConnectApi.rejectPo(page.base, page.session, po.id, reason)) {
                    is HConnectApi.Result.Ok -> { page.say("Rejected ${po.number}"); openId = null; reloads++; page.refreshCounts() }
                    else -> page.say(actionError(r, "reject POs"))
                }
            }
        }
    }
}

private fun waitedDays(t: java.time.Instant) = "${java.time.Duration.between(t, java.time.Instant.now()).toDays()} d"

@Composable
private fun InkStat(value: String, label: String, valueColor: androidx.compose.ui.graphics.Color, modifier: Modifier,
                    labelScale: androidx.compose.runtime.MutableFloatState? = null) {
    val h = LocalHc.current
    Column(modifier.clip(RoundedCornerShape(16.dp)).background(h.ink2).padding(horizontal = 12.dp, vertical = 12.dp)) {
        Text(value, color = valueColor, style = MaterialTheme.typography.headlineSmall.copy(fontSize = 26.sp))
        FitText(label, color = h.onInkMuted, style = MaterialTheme.typography.bodyMedium.copy(fontSize = 14.sp),
            align = androidx.compose.ui.text.style.TextAlign.Start, shared = labelScale)
    }
}

@Composable
private fun PoCard(po: Po, onOpen: () -> Unit, onApprove: () -> Unit, onReject: () -> Unit) {
    val h = LocalHc.current
    HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp), onClick = onOpen) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(verticalAlignment = Alignment.Top) {
                InitialsSquare(po.supplier)
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    Text(po.supplier, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold), color = h.text,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(po.number + (po.raisedBy?.let { " · by $it" } ?: ""), color = h.muted, style = MaterialTheme.typography.bodyMedium)
                }
                when {
                    po.urgent -> Badge("Urgent", Tone.RED)
                    po.overBudget -> Badge("Over budget", Tone.AMBER)
                    po.status.equals("approved", true) -> Badge("Approved", Tone.GREEN)
                    po.status.equals("rejected", true) -> Badge("Rejected", Tone.GREY)
                }
            }
            Row(verticalAlignment = Alignment.Bottom) {
                Text(inr(po.value), color = h.text, style = MaterialTheme.typography.headlineMedium.copy(fontSize = 30.sp))
                Spacer(Modifier.width(12.dp))
                Text(listOfNotNull(po.itemCount?.let { "$it items" }, po.needBy?.let { "need by ${dayMonth(it)}" }).joinToString(" · "),
                    color = h.muted, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(bottom = 4.dp))
            }
            if (po.waitingSince != null && po.pending) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(painterResource(R.drawable.hc_clock), null, tint = h.muted, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Waiting ${waited(po.waitingSince)}", color = h.muted, style = MaterialTheme.typography.bodyMedium)
                }
            }
            if (po.pending && po.canAct) {
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    GreyButton("Reject", onReject, Modifier.weight(1f))
                    RedButton("Approve", onApprove, Modifier.weight(1f), icon = R.drawable.hc_check)
                }
            }
        }
    }
}

/** One purchase order in full (GET /api/me/po-approvals/{id}), with the approve bar at the bottom. */
@Composable
private fun PoDetailPage(page: PageCtx, id: Long, onBack: () -> Unit, onApprove: (Po) -> Unit, onReject: (Po) -> Unit) {
    BackHandler(onBack = onBack)
    HideBottomBar(page)
    val h = LocalHc.current
    val ctx = LocalContext.current
    var po by remember { mutableStateOf<Po?>(null) }
    var state by remember { mutableStateOf<LoadState>(LoadState.Loading) }
    var reloads by remember { mutableIntStateOf(0) }
    var allItems by remember { mutableStateOf(false) }
    LaunchedEffect(id, reloads) {
        when (val r = HConnectApi.poDetail(page.base, page.session, id)) {
            is HConnectApi.Result.Ok -> { po = r.value; state = LoadState.Ready }
            HConnectApi.Result.NotAvailable -> state = LoadState.NotAvailable
            HConnectApi.Result.SignInNeeded -> page.onSignInNeeded()
            is HConnectApi.Result.Refused -> state = LoadState.Error(r.message)
            is HConnectApi.Result.Failure -> state = LoadState.Error(r.message)
        }
    }
    val dial = { phone: String -> runCatching { ctx.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$phone"))) } }

    Box(Modifier.fillMaxSize()) {
        val p = po
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 110.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            item {
                HcBackHeader(p?.number ?: "Purchase order", onBack, eyebrow = "Purchase order") {
                    if (p != null) CircleButton(R.drawable.hc_share, "Share", {
                        ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain")
                            .putExtra(Intent.EXTRA_TEXT, "${p.number} · ${p.supplier} · ${inr(p.value)}"), "Share PO"))
                    }, size = 44.dp)
                }
            }
            if (p == null) { item { PageState(state, "This purchase order") { reloads++ } }; return@LazyColumn }
            item {
                HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                    Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                        Row(verticalAlignment = Alignment.Top) {
                            InitialsSquare(p.supplier)
                            Spacer(Modifier.width(14.dp))
                            Column(Modifier.weight(1f)) {
                                Text(p.supplier, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold), color = h.text)
                                Text(listOfNotNull(p.raisedBy?.let { "Raised by $it" }, p.raisedAt?.let { dayMonthTime(it) }).joinToString(" · "),
                                    color = h.muted, style = MaterialTheme.typography.bodyMedium)
                            }
                            when { p.urgent -> Badge("Urgent", Tone.RED); p.overBudget -> Badge("Over budget", Tone.AMBER) }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            OutlineButton("Call supplier", { p.supplierPhone?.let(dial) ?: page.say("No supplier number on this PO") },
                                Modifier.weight(1f), icon = R.drawable.hc_phone)
                            OutlineButton("Ask buyer", { p.buyerPhone?.let(dial) ?: page.say("No buyer number on this PO") },
                                Modifier.weight(1f), icon = R.drawable.hc_message)
                        }
                    }
                }
            }
            item {
                InkCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp), radius = 24.dp) {
                    Column(Modifier.padding(22.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("PO value incl. GST", color = h.onInkMuted, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
                            Text(inr(p.value), color = h.onInk, style = MaterialTheme.typography.headlineMedium)
                        }
                        Box(Modifier.fillMaxWidth().padding(vertical = 14.dp).height(1.dp).background(androidx.compose.ui.graphics.Color(0xFF374151)))
                        Row {
                            InkFigure("Basic", inr(p.basic), h.onInk, Modifier.weight(1f))
                            InkFigure("GST ${p.gstRate?.let { qty(it) + "%" } ?: ""}".trim(), inr(p.gst), h.onInk, Modifier.weight(1f))
                            InkFigure("Budget left", inrShort(p.budgetLeft),
                                if ((p.budgetLeft ?: 0.0) < 0) androidx.compose.ui.graphics.Color(0xFFF87171) else androidx.compose.ui.graphics.Color(0xFF4ADE80),
                                Modifier.weight(1f))
                        }
                    }
                }
            }
            if (p.items.isNotEmpty()) {
                item { SectionTitle("Items") { Text("${p.itemCount ?: p.items.size} lines", color = h.muted, style = MaterialTheme.typography.bodyMedium) } }
                item {
                    HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                        val shown = if (allItems) p.items else p.items.take(3)
                        shown.forEachIndexed { i, it ->
                            if (i > 0) HcDivider()
                            Row(Modifier.padding(horizontal = 18.dp, vertical = 14.dp)) {
                                Column(Modifier.weight(1f)) {
                                    Text(it.description, color = h.text, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold))
                                    Text(itemLine(it), color = h.muted, style = MaterialTheme.typography.bodyMedium)
                                }
                                Text(inr(it.amount), color = h.text, style = MaterialTheme.typography.titleMedium)
                            }
                        }
                        if (p.items.size > 3) {
                            HcDivider()
                            Text(if (allItems) "Show fewer" else "Show all ${p.items.size} items", color = h.redText,
                                style = MaterialTheme.typography.titleMedium,
                                modifier = Modifier.fillMaxWidth().clickableNoRipple { allItems = !allItems }.padding(16.dp),
                                textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                        }
                    }
                }
            }
            item {
                HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                    Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                        Row {
                            Fact("Need by", dayMonthYear(p.needBy), Modifier.weight(1f))
                            Fact("Payment", p.paymentTerms ?: "—", Modifier.weight(1f))
                        }
                        Row {
                            Fact("Deliver to", p.deliverTo ?: "—", Modifier.weight(1f))
                            Fact("Supplier on-time", p.supplierOnTimePct?.let { "$it%" + (p.supplierOnTimeBasis?.let { b -> " · $b" } ?: "") } ?: "—",
                                Modifier.weight(1f))
                        }
                    }
                }
            }
            if (p.trail.isNotEmpty()) {
                item { SectionTitle("Approval trail") }
                item {
                    HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                        p.trail.forEachIndexed { i, t ->
                            if (i > 0) HcDivider()
                            Row(Modifier.padding(horizontal = 18.dp, vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                                Column(Modifier.weight(1f)) {
                                    Text(listOfNotNull(t.step, t.approver).joinToString(" · "), color = h.text,
                                        style = MaterialTheme.typography.titleSmall)
                                    Text(listOfNotNull(t.at?.let { dayMonthTime(it) }, t.comment).joinToString(" · ").ifBlank { "Waiting" },
                                        color = h.muted, style = MaterialTheme.typography.bodySmall)
                                }
                                Badge(t.status.replaceFirstChar(Char::uppercase), when (t.status.lowercase()) {
                                    "approved" -> Tone.GREEN; "rejected" -> Tone.RED; else -> Tone.GREY
                                })
                            }
                        }
                    }
                }
            }
        }
        if (p != null && p.pending && p.canAct) {
            Row(
                Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(h.nav).windowInsetsPadding(WindowInsets.navigationBars)
                    .padding(horizontal = 20.dp, vertical = 12.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                GreyButton("Reject", { onReject(p) }, Modifier.weight(0.42f), height = 56.dp)
                RedButton("Approve ${inr(p.value)}", { onApprove(p) }, Modifier.weight(1f), icon = R.drawable.hc_check, height = 56.dp)
            }
        }
    }
}

private fun itemLine(it: HConnectApi.PoItem): String = buildString {
    if (it.qty != null) append(qty(it.qty) + (it.unit?.let { u -> " $u" } ?: ""))
    if (it.rate != null) append(" × " + rate(it.rate))
    when {
        it.lastRate == null || it.rate == null -> Unit
        it.lastRate == it.rate -> append(" · same as last")
        else -> append(" · last " + rate(it.lastRate))
    }
}

@Composable
private fun InkFigure(label: String, value: String, valueColor: androidx.compose.ui.graphics.Color, modifier: Modifier) {
    val h = LocalHc.current
    Column(modifier) {
        Text(label, color = h.onInkMuted, style = MaterialTheme.typography.bodyMedium)
        Text(value, color = valueColor, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold))
    }
}

@Composable
private fun Fact(label: String, value: String, modifier: Modifier) {
    val h = LocalHc.current
    Column(modifier) {
        Text(label, color = h.muted, style = MaterialTheme.typography.bodyMedium)
        Text(value, color = h.text, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold))
    }
}

/** Reason / note entry for Reject actions; the action stays disabled until something is typed. */
@Composable
internal fun ReasonDialog(title: String, hint: String, action: String, onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
    val h = LocalHc.current
    var text by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            OutlinedTextField(text, { text = it }, placeholder = { Text(hint) }, minLines = 2,
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences))
        },
        confirmButton = { TextButton(onClick = { onConfirm(text.trim()) }, enabled = text.isNotBlank()) { Text(action, color = h.red) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", color = h.text2) } },
    )
}

@Composable
internal fun SearchField(value: String, onChange: (String) -> Unit, hint: String) {
    val h = LocalHc.current
    OutlinedTextField(
        value, onChange, placeholder = { Text(hint) }, singleLine = true, shape = RoundedCornerShape(50),
        leadingIcon = { Icon(painterResource(R.drawable.hc_search), null, tint = h.muted) },
        colors = androidx.compose.material3.OutlinedTextFieldDefaults.colors(
            unfocusedContainerColor = h.card, focusedContainerColor = h.card, unfocusedBorderColor = h.border, focusedBorderColor = h.text2,
        ),
        modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp),
    )
}

/** Message for a failed approve / reject / accept. */
internal fun actionError(r: HConnectApi.Result<*>, what: String): String = when (r) {
    HConnectApi.Result.NotAvailable -> "H-Connect can't $what from the app yet"
    HConnectApi.Result.SignInNeeded -> "Your sign-in has ended. Sign in again."
    is HConnectApi.Result.Refused -> r.message
    is HConnectApi.Result.Failure -> r.message
    is HConnectApi.Result.Ok -> ""
}
