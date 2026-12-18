package com.harmony.callsync.ui

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.text.format.DateUtils
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.harmony.callsync.AppSettings
import com.harmony.callsync.OwnerNumber
import com.harmony.callsync.Perms
import com.harmony.callsync.R
import com.harmony.callsync.auth.Company
import com.harmony.callsync.auth.HConnectAuth
import com.harmony.callsync.auth.Session
import com.harmony.callsync.update.Updater
import kotlinx.coroutines.launch

private enum class Sub { MAIN, FOLDERS, PASSWORD, SIMS }

/** Profile & settings: opened from the avatar on every page. */
@Composable
internal fun ProfileSettingsScreen(
    page: PageCtx,
    sync: SyncState,
    updateState: Updater.State,
    onBack: () -> Unit,
    onSessionChange: (Session) -> Unit,
    onSignOut: () -> Unit,
) {
    var sub by rememberSaveable { mutableStateOf(Sub.MAIN) }
    when (sub) {
        Sub.MAIN -> { BackHandler(onBack = onBack); Main(page, sync, updateState, onBack, open = { sub = it }, onSessionChange, onSignOut) }
        Sub.FOLDERS -> SubPage("Recording folders", onBack = { sub = Sub.MAIN }) {
            FoldersCard(folders = sync.snapshot.folders, custom = sync.customFolders, onAdd = sync::addFolder, onRemove = sync::removeFolder)
        }
        Sub.SIMS -> SubPage("SIMs to upload", onBack = { sub = Sub.MAIN }) {
            SimOptions { msg -> sync.say(msg); sync.refresh() }
        }
        Sub.PASSWORD -> {
            BackHandler { sub = Sub.MAIN }
            ChangePasswordScreen(session = page.session, onChanged = { sub = Sub.MAIN; page.say("Password changed") },
                onSignOut = { sub = Sub.MAIN }, forced = false)
        }
    }
}

@Composable
private fun Main(
    page: PageCtx, sync: SyncState, updateState: Updater.State, onBack: () -> Unit, open: (Sub) -> Unit,
    onSessionChange: (Session) -> Unit, onSignOut: () -> Unit,
) {
    val h = LocalHc.current
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val settings = remember { AppSettings(ctx) }
    val theme = LocalThemeController.current
    val session = page.session
    var switching by remember { mutableStateOf(false) }
    var confirmSignOut by remember { mutableStateOf(false) }
    var confirmBackfill by remember { mutableStateOf(false) }
    var notifyPo by remember { mutableStateOf(settings.notifyNewPo) }
    var notifyDate by remember { mutableStateOf(settings.notifyDateChange) }
    var notifyDaily by remember { mutableStateOf(settings.notifyDailySummary) }
    val permissionLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { sync.refresh() }
    var owner by remember { mutableStateOf(OwnerNumber.best(ctx)) }
    val findNumber = rememberNumberFinder { msg -> owner = OwnerNumber.best(ctx); sync.refresh(); msg?.let { sync.say(it) } }
    val s = sync.snapshot

    fun grant(key: String) = when (key) {
        "storage" -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) ctx.startActivity(Perms.allFilesAccessIntent(ctx))
        else permissionLauncher.launch(Manifest.permission.READ_EXTERNAL_STORAGE)
        "battery" -> ctx.startActivity(Perms.batteryOptimizationIntent(ctx))
        "numbers" -> findNumber(false)
        else -> permissionLauncher.launch(key)
    }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 32.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        item { HcBackHeader("Profile & settings", onBack) }
        updateCardState(updateState)?.let { st ->
            item {
                Column(Modifier.padding(horizontal = 20.dp)) {
                    UpdateCard(st, onUpdate = { release ->
                        if (Updater.ensureInstallAllowed(ctx)) scope.launch { Updater.downloadAndInstall(ctx, release) }
                        else sync.say("Allow \"Install unknown apps\" for this app, then tap Update again")
                    })
                }
            }
        }
        item {
            HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
                Row(Modifier.padding(20.dp), verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(84.dp).clip(CircleShape).background(h.redTint), contentAlignment = Alignment.Center) {
                        Text(initials(session.label), color = h.redText2, style = MaterialTheme.typography.headlineMedium.copy(fontSize = 30.sp))
                    }
                    Spacer(Modifier.width(16.dp))
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(session.label, color = h.text, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold, fontSize = 22.sp))
                        session.email?.let { Text(it, color = h.muted, style = MaterialTheme.typography.bodyMedium) }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            session.role?.let {
                                Text(it.replaceFirstChar(Char::uppercase), color = if (h.dark) h.text else Color.White,
                                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Bold),
                                    modifier = Modifier.clip(RoundedCornerShape(50)).background(if (h.dark) h.segOn else h.ink).padding(horizontal = 10.dp, vertical = 4.dp))
                            }
                            session.userId?.let { Badge("User ID $it", Tone.GREY) }
                        }
                    }
                }
            }
        }

        item { GroupTitle("Company") }
        item {
            Column(Modifier.padding(horizontal = 20.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Segmented(Company.entries, session.company ?: Company.DEFAULT, { it.label }, onSelect = { target ->
                    if (target == session.company || switching) return@Segmented
                    switching = true
                    scope.launch {
                        when (val r = HConnectAuth.switchCompany(page.base, session, target)) {
                            is HConnectAuth.Result.Success -> { onSessionChange(r.value); settings.hconnectCompany = target; page.say("Switched to ${target.label}") }
                            is HConnectAuth.Result.Failure -> page.say(r.message)
                        }
                        switching = false
                    }
                }, modifier = Modifier.fillMaxWidth(), fill = true, leading = { c ->
                    Box(Modifier.padding(end = 8.dp).size(8.dp).clip(CircleShape)
                        .background(if (c == Company.ENTERPRISE) Color(0xFF2563EB) else Color(0xFFE11D2E)))
                })
                Text(if (switching) "Switching…" else "Switching company changes the POs, commitments and tasks you see.",
                    color = h.muted, style = MaterialTheme.typography.bodyMedium)
            }
        }

        item { GroupTitle("Appearance") }
        item {
            Segmented(ThemeMode.entries, theme.mode, { it.label }, { theme.set(it) }, Modifier.fillMaxWidth().padding(horizontal = 20.dp), fill = true)
        }

        item { GroupTitle("Notify me") }
        item {
            Group {
                HcRow("New PO to approve", "As soon as a buyer raises one") {
                    HcSwitch(notifyPo) { notifyPo = it; settings.notifyNewPo = it }
                }
                HcDivider()
                HcRow("Supplier changes a date", "From calls, email or WhatsApp") {
                    HcSwitch(notifyDate) { notifyDate = it; settings.notifyDateChange = it }
                }
                HcDivider()
                HcRow("Daily task summary", "Every morning at 9:00") {
                    HcSwitch(notifyDaily) { notifyDaily = it; settings.notifyDailySummary = it }
                }
            }
        }

        item { GroupTitle("Call recordings") }
        item {
            Group {
                HcRow("Upload after each call", when (sync.overall) {
                    Overall.ACTIVE -> "Recordings go up as soon as a call ends"
                    Overall.PAUSED -> "Off"
                    Overall.SETUP -> "Needs: " + sync.missing.joinToString(", ")
                }, subtitleColor = if (sync.overall == Overall.SETUP) h.redText else null) {
                    HcSwitch(sync.monitoring, sync::changeMonitoring)
                }
                HcDivider()
                HcRow("Delete from phone after upload", "Only after the server confirms it has an identical copy") {
                    HcSwitch(sync.deleteAfterUpload, sync::changeDeleteAfterUpload)
                }
                HcDivider()
                if (sync.syncFrom == 0L) HcRow("Older recordings", "Included: every recording on the phone is uploaded")
                else HcRow("Upload older recordings", "Now only calls after " +
                    DateUtils.formatDateTime(ctx, sync.syncFrom, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_SHOW_TIME), onClick = { confirmBackfill = true })
                // Dual-SIM phones only (or a chosen SIM that was since removed).
                val sims = remember(s) { OwnerNumber.sims(ctx) }
                if (sims.size > 1 || settings.simFilter != null) {
                    HcDivider()
                    HcRow("SIMs to upload", simSummary(sims, settings), onClick = { open(Sub.SIMS) },
                        subtitleColor = if (simMissing(sims, settings)) h.redText else null)
                }
                HcDivider()
                val found = s.folders.count { it.second }
                HcRow("Recording folders", if (found == 0) "No recording folder found yet" else "$found folder${if (found > 1) "s" else ""} found",
                    onClick = { open(Sub.FOLDERS) }, subtitleColor = if (s.loaded && found == 0) h.redText else null)
            }
        }

        item {
            val perms = buildList {
                add(PermRow("storage", "All files access", "Read recordings saved by your dialer", s.storage))
                add(PermRow(Manifest.permission.READ_PHONE_STATE, "Phone state", "Know when a call ends", s.phoneState))
                add(PermRow(Manifest.permission.READ_CALL_LOG, "Call log", "Optional: attach number and contact", s.callLog))
                add(PermRow("numbers", "Phone numbers", "Your own number, sent with each call",
                    Perms.has(ctx, Manifest.permission.READ_PHONE_NUMBERS)))
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    add(PermRow(Manifest.permission.POST_NOTIFICATIONS, "Notifications", "POs, date changes, sign-in and updates", s.notifications))
                }
                add(PermRow("battery", "Unrestricted battery", "Keep running in the background", s.battery))
            }
            Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
                GroupTitle("Permissions", "${perms.count { it.granted }} of ${perms.size} allowed")
                Group {
                    perms.forEachIndexed { i, p ->
                        if (i > 0) HcDivider()
                        HcRow(p.title, p.desc) {
                            if (p.granted) Icon(painterResource(R.drawable.hc_check_circle), "Allowed", tint = h.green, modifier = Modifier.size(24.dp))
                            else RedButton("Allow", { grant(p.key) }, Modifier.width(88.dp), height = 40.dp)
                        }
                    }
                }
            }
        }

        item { GroupTitle("App") }
        item {
            Group {
                HcRow("Version", remember { "${Updater.currentVersionName(ctx)} (${Updater.currentVersionCode(ctx)})" })
                HcDivider()
                val checking = updateState is Updater.State.Checking
                HcRow("Check for updates", if (updateState is Updater.State.UpToDate) "You're on the latest version" else "Get the newest version of the app",
                    onClick = if (checking) null else ({
                        scope.launch {
                            val release = Updater.check(ctx)
                            when {
                                release != null -> Unit
                                Updater.state.value is Updater.State.UpToDate -> sync.say("You're on the latest version")
                                else -> (Updater.state.value as? Updater.State.Error)?.let { sync.say(it.message) }
                            }
                        }
                    })) { if (checking) CircularProgressIndicator(Modifier.size(20.dp), color = h.red, strokeWidth = 2.dp) }
                HcDivider()
                HcRow("Phone", "${Build.MANUFACTURER.replaceFirstChar(Char::uppercase)} ${Build.MODEL} · Android ${Build.VERSION.RELEASE}")
            }
        }

        item { GroupTitle("Account") }
        item {
            Group {
                HcRow("Mobile number",
                    owner.number?.let { formatNumber(it) + when (owner.source) { "sim" -> " · from SIM" + (owner.slot?.let { " $it" } ?: ""); else -> " · picked by you" } }
                        ?: "Not found yet · tap to pick it",
                    subtitleColor = if (owner.number == null) h.redText else null,
                    // The SIM number can't be changed here; otherwise offer Google's number picker again.
                    onClick = if (owner.source == "sim") null else ({ findNumber(true) }))
                HcDivider()
                HcRow("Change password", "Your H-Connect password", onClick = { open(Sub.PASSWORD) })
                HcDivider()
                HcRow("Open H-Connect", page.base.removePrefix("https://"),
                    onClick = { runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(page.base))) } })
                HcDivider()
                HcRow("Signed in", DateUtils.formatDateTime(ctx, session.signedInAt, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_SHOW_TIME) +
                    (session.expiresAt?.let { " · valid until " + DateUtils.formatDateTime(ctx, it, DateUtils.FORMAT_SHOW_DATE) } ?: ""))
            }
        }
        item { GreyButton("Sign out", { confirmSignOut = true }, Modifier.fillMaxWidth().padding(horizontal = 20.dp), height = 54.dp) }
    }

    if (confirmSignOut) {
        AlertDialog(
            onDismissRequest = { confirmSignOut = false },
            title = { Text("Sign out?") },
            text = { Text("Call recordings stay on this phone and upload again after you sign back in.") },
            confirmButton = { TextButton(onClick = { confirmSignOut = false; onSignOut() }) { Text("Sign out", color = h.red) } },
            dismissButton = { TextButton(onClick = { confirmSignOut = false }) { Text("Cancel", color = h.text2) } },
        )
    }
    if (confirmBackfill) {
        AlertDialog(
            onDismissRequest = { confirmBackfill = false },
            title = { Text("Upload older recordings?") },
            text = {
                Text("Every existing call recording in the folders found on this phone will be uploaded. This can use a lot of data." +
                    if (sync.deleteAfterUpload) "\n\nEach one is then deleted from the phone once the server confirms it stored it." else "")
            },
            confirmButton = { TextButton(onClick = { confirmBackfill = false; sync.uploadOlder() }) { Text("Upload all", color = h.red) } },
            dismissButton = { TextButton(onClick = { confirmBackfill = false }) { Text("Cancel", color = h.text2) } },
        )
    }
}

private data class PermRow(val key: String, val title: String, val desc: String, val granted: Boolean)

@Composable
private fun GroupTitle(text: String, trailing: String? = null) {
    val h = LocalHc.current
    Row(Modifier.fillMaxWidth().padding(start = 20.dp, end = 20.dp, top = 10.dp), verticalAlignment = Alignment.Bottom) {
        Text(text, color = h.text, style = MaterialTheme.typography.headlineSmall, modifier = Modifier.weight(1f))
        if (trailing != null) Text(trailing, color = h.muted, style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
private fun Group(content: @Composable () -> Unit) {
    HcCard(Modifier.fillMaxWidth().padding(horizontal = 20.dp), radius = 20.dp) {
        Column(Modifier.padding(vertical = 4.dp)) { content() }
    }
}

/** A full page with a back arrow, for settings that need more room. */
@Composable
internal fun SubPage(title: String, onBack: () -> Unit, content: @Composable () -> Unit) {
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        HcBackHeader(title, onBack)
        Column(Modifier.padding(horizontal = 20.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            content()
            Spacer(Modifier.height(24.dp))
        }
    }
}

/** "+919876543210" -> "+91 98765 43210". */
internal fun formatNumber(n: String): String =
    if (n.startsWith("+91") && n.length == 13) "+91 ${n.substring(3, 8)} ${n.substring(8)}" else n
