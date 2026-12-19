package com.harmony.callsync.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsTopHeight
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.clickable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.Alignment
import androidx.compose.ui.unit.dp
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import com.harmony.callsync.AppSettings
import com.harmony.callsync.CallMonitorService
import com.harmony.callsync.Perms
import com.harmony.callsync.RecordingSources
import com.harmony.callsync.SyncScheduler
import com.harmony.callsync.UploadDb
import com.harmony.callsync.Uploader
import com.harmony.callsync.auth.ServerAuth
import com.harmony.callsync.auth.Session
import com.harmony.callsync.update.Updater
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/** The four tabs of the signed-in app (Design_imgs.pdf). Tasks is the home tab. */
internal enum class AppTab(val label: String, @androidx.annotation.DrawableRes val icon: Int) {
    PO("PO Approvals", com.harmony.callsync.R.drawable.hc_doc),
    COMMITMENTS("Commitments", com.harmony.callsync.R.drawable.hc_calendar_check),
    TASKS("Tasks", com.harmony.callsync.R.drawable.hc_check_circle),
    CALLS("Calls", com.harmony.callsync.R.drawable.hc_phone),
}

/** What every page needs: who is signed in, H-Connect's address, and the shell's actions. */
internal class PageCtx(
    val session: Session,
    val base: String,
    /** GET /api/me/summary, for badges and header numbers; null until loaded or if not available. */
    val summary: com.harmony.callsync.auth.HConnectApi.Summary?,
    val onProfile: () -> Unit,
    val onSignInNeeded: () -> Unit,
    val say: (String) -> Unit,
    val refreshCounts: () -> Unit,
    val openTab: (AppTab) -> Unit,
    /** Opens an H-Connect call in the Calls tab. */
    val openCall: (Long) -> Unit,
    /** Detail pages (PO, call) hide the bottom bar, as in the design. */
    val setDetailOpen: (Boolean) -> Unit,
)

/** Call from a detail page: hides the bottom bar while the page is shown. */
@Composable
internal fun HideBottomBar(page: PageCtx) {
    androidx.compose.runtime.DisposableEffect(Unit) {
        page.setDetailOpen(true)
        onDispose { page.setDetailOpen(false) }
    }
}

/**
 * Upload/sync state shared by the Recordings and Settings tabs: permission + database snapshot
 * (re-read every couple of seconds, which also catches returns from system settings pages),
 * the saved settings, and the actions that change them.
 */
internal class SyncState(
    private val ctx: android.content.Context,
    val settings: AppSettings,
    private val scope: CoroutineScope,
    val say: (String) -> Unit,
    /** Re-reads the permission + database snapshot right away. */
    val refresh: () -> Unit,
) {
    var monitoring by mutableStateOf(settings.monitoringEnabled)
    var deleteAfterUpload by mutableStateOf(settings.deleteAfterUpload)
    var customFolders by mutableStateOf(settings.customFolders)
    val syncFrom: Long get() = settings.syncFromMillis
    var snapshot by mutableStateOf(Snapshot())

    /** What still blocks automatic uploads. */
    val missing: List<String>
        get() = buildList {
            if (!snapshot.storage) add("All files access")
            if (!snapshot.phoneState) add("Phone state")
        }

    val overall: Overall
        get() = when {
            missing.isNotEmpty() -> Overall.SETUP
            monitoring -> Overall.ACTIVE
            else -> Overall.PAUSED
        }

    fun changeMonitoring(on: Boolean) {
        when {
            on && !snapshot.storage -> say("Allow All files access first")
            else -> {
                monitoring = on
                settings.monitoringEnabled = on
                if (on) {
                    CallMonitorService.start(ctx)
                    SyncScheduler.schedulePeriodic(ctx)
                    SyncScheduler.syncNow(ctx)
                } else {
                    CallMonitorService.stop(ctx)
                    SyncScheduler.cancelPeriodic(ctx)
                }
            }
        }
    }

    fun changeDeleteAfterUpload(on: Boolean) {
        deleteAfterUpload = on
        settings.deleteAfterUpload = on
        say(if (on) "Recordings will be removed from the phone after a confirmed upload" else "Recordings will be kept on the phone")
    }

    /** Adds a folder (typed or picked); returns the cleaned path, or null if it wasn't usable. */
    fun addFolder(input: String): String? {
        val folder = RecordingSources.normaliseFolder(input) ?: return null
        settings.customFolders = settings.customFolders + folder
        customFolders = settings.customFolders; refresh()
        SyncScheduler.syncNow(ctx)      // new recordings in it go up straight away
        return folder
    }

    fun removeFolder(folder: String) {
        settings.customFolders = settings.customFolders - folder
        customFolders = settings.customFolders; refresh()
    }

    fun syncNow() { SyncScheduler.syncNow(ctx); say("Sync started") }

    fun retryFailed() {
        scope.launch(Dispatchers.IO) { UploadDb.get(ctx).resetFailed() }
        SyncScheduler.syncNow(ctx); say("Retrying failed uploads")
    }
}

@Composable
internal fun rememberSyncState(say: (String) -> Unit): SyncState {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val tick = remember { mutableIntStateOf(0) }
    val state = remember { SyncState(ctx, AppSettings(ctx), scope, say, refresh = { tick.intValue++ }) }
    LaunchedEffect(Unit) { while (true) { delay(2000); tick.intValue++ } }
    val snapshot by produceState(Snapshot(), tick.intValue) {
        value = withContext(Dispatchers.IO) {
            val db = UploadDb.get(ctx)
            Snapshot(
                loaded = true,
                recent = db.recent(50),
                counts = db.countByStatus(),
                folders = RecordingSources.allRelativeFolders(state.settings)
                    .map { it to File(RecordingSources.root, it).isDirectory },
                storage = Perms.hasStorageAccess(ctx),
                phoneState = Perms.hasPhoneState(ctx),
                callLog = Perms.hasCallLog(ctx),
                notifications = Perms.hasNotifications(ctx),
                battery = Perms.isIgnoringBatteryOptimizations(ctx),
            )
        }
    }
    SideEffect { state.snapshot = snapshot }
    return state
}

/**
 * The signed-in app: PO Approvals, Commitments, Tasks (home) and Calls along the bottom; the avatar on
 * every page opens Profile & settings.
 */
@Composable
fun AppShell(session: Session, onSessionChange: (Session) -> Unit, onSignOut: () -> Unit, initialTab: String? = null) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val snackbar = remember { SnackbarHostState() }
    val say: (String) -> Unit = { msg -> scope.launch { snackbar.showSnackbar(msg) } }
    val sync = rememberSyncState(say)
    val updateState by Updater.state.collectAsState()
    val settings = remember { AppSettings(ctx) }
    var tab by rememberSaveable {
        mutableStateOf(when (initialTab) { "po" -> AppTab.PO; "commitments" -> AppTab.COMMITMENTS; else -> AppTab.TASKS })
    }
    var profile by rememberSaveable { mutableStateOf(false) }

    // Once, after the first sign-in: read the user's own number from the SIM, else offer Google's
    // one-tap number picker. Later only from Profile & settings > Mobile number.
    val findNumber = rememberNumberFinder { msg -> msg?.let(say) }
    LaunchedEffect(Unit) {
        if (!settings.numberHintAsked && !com.harmony.callsync.OwnerNumber.simKnows(ctx) && settings.hintNumber.isBlank()) {
            settings.numberHintAsked = true
            delay(1500)          // let the first page appear before any system dialog
            findNumber(true)
        }
    }
    // Dual-SIM phones: ask once which SIM's calls to upload (again if the chosen SIM was removed).
    var askSim by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        delay(4000)              // after the number/permission prompts above
        val sims = com.harmony.callsync.OwnerNumber.sims(ctx)
        if ((sims.size > 1 && !settings.simChoiceAsked) || (sims.isNotEmpty() && simMissing(sims, settings))) {
            settings.simChoiceAsked = true
            askSim = true
        }
    }
    if (askSim) SimChoiceDialog { msg -> askSim = false; msg?.let(say) }
    var openCallId by remember { mutableStateOf<Long?>(null) }
    var summary by remember { mutableStateOf<com.harmony.callsync.auth.HConnectApi.Summary?>(null) }
    var summaryReloads by remember { mutableIntStateOf(0) }
    var detailOpen by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) { Updater.check(ctx, quiet = true) }
    LaunchedEffect(session.accessToken, summaryReloads) {
        (com.harmony.callsync.auth.HConnectApi.summary(settings.hconnectBaseUrl, session) as? com.harmony.callsync.auth.HConnectApi.Result.Ok)
            ?.let { summary = it.value }
    }
    LaunchedEffect(Unit) { while (true) { delay(5 * 60_000L); summaryReloads++ } }

    val signInNeeded = { ServerAuth.notifySignInNeeded(ctx); onSignOut() }
    val page = PageCtx(
        session = session, base = settings.hconnectBaseUrl, summary = summary,
        onProfile = { profile = true }, onSignInNeeded = signInNeeded, say = say,
        refreshCounts = { summaryReloads++ }, openTab = { tab = it; profile = false },
        openCall = { id -> openCallId = id; tab = AppTab.CALLS; profile = false },
        setDetailOpen = { detailOpen = it },
    )
    val h = LocalHc.current

    Scaffold(
        snackbarHost = { SnackbarHost(snackbar) },
        contentWindowInsets = WindowInsets(0),
        containerColor = h.bg,
        bottomBar = { if (!profile && !detailOpen) BottomBar(tab, summary) { tab = it } },
    ) { padding ->
        Box(Modifier.fillMaxSize().padding(padding)) {
            if (profile) {
                ProfileSettingsScreen(page, sync, updateState, onBack = { profile = false }, onSessionChange = onSessionChange, onSignOut = onSignOut)
            } else when (tab) {
                AppTab.PO -> PoApprovalsScreen(page)
                AppTab.COMMITMENTS -> CommitmentsScreen(page)
                AppTab.TASKS -> TasksScreen(
                    page,
                    setupBanner = if (sync.snapshot.loaded && sync.overall != Overall.ACTIVE) {
                        { SetupBanner(sync) { profile = true } }
                    } else null,
                )
                AppTab.CALLS -> CallsScreen(page, sync, openCallId, onOpenCallHandled = { openCallId = null })
            }
            // Keeps the clock readable when content scrolls under the status bar.
            Box(Modifier.fillMaxWidth().windowInsetsTopHeight(WindowInsets.statusBars).background(h.bg.copy(alpha = 0.96f)))
        }
    }
}

/**
 * Bottom bar: icons only, and the selected tab opens into a red-tinted pill with its name, so the
 * full names never have to squeeze in next to each other. Counts sit as red badges on the icons.
 */
@Composable
private fun BottomBar(tab: AppTab, summary: com.harmony.callsync.auth.HConnectApi.Summary?, onSelect: (AppTab) -> Unit) {
    val h = LocalHc.current
    Column(Modifier.fillMaxWidth().background(h.nav)) {
        Box(Modifier.fillMaxWidth().height(1.dp).background(h.border))
        Row(
            Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = 12.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(2.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            AppTab.entries.forEach { t ->
                val on = t == tab
                val weight by androidx.compose.animation.core.animateFloatAsState(if (on) 4.2f else 1f, label = "tab")
                val count = when (t) {
                    AppTab.PO -> summary?.poPending
                    AppTab.COMMITMENTS -> summary?.commitmentsToReview
                    else -> null
                }?.takeIf { it > 0 }
                Row(
                    Modifier.weight(weight).height(48.dp).clip(RoundedCornerShape(24.dp))
                        .background(if (on) h.redTint else Color.Transparent).clickable { onSelect(t) }
                        .padding(horizontal = 10.dp),
                    horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box {
                        Icon(painterResource(t.icon), t.label, tint = if (on) h.redText else h.muted2, modifier = Modifier.size(24.dp))
                        if (count != null) {
                            Box(
                                Modifier.align(Alignment.TopEnd).offset(x = 10.dp, y = (-8).dp).size(20.dp).clip(CircleShape)
                                    .background(h.nav).padding(2.dp).clip(CircleShape).background(h.red),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(if (count > 99) "99" else "$count", color = Color.White, style = MaterialTheme.typography.labelSmall.copy(
                                    fontWeight = androidx.compose.ui.text.font.FontWeight.Bold, fontSize = 10.sp))
                            }
                        }
                    }
                    if (on) {
                        Spacer(Modifier.width(if (count != null) 14.dp else 8.dp))
                        FitText(t.label, color = h.redText, align = androidx.compose.ui.text.style.TextAlign.Start,
                            style = MaterialTheme.typography.titleSmall.copy(fontWeight = androidx.compose.ui.text.font.FontWeight.Bold))
                    }
                }
            }
        }
    }
}

/** Shown above the tasks when uploads are not running; opens Profile & settings. */
@Composable
private fun SetupBanner(sync: SyncState, onOpenSettings: () -> Unit) {
    val h = LocalHc.current
    val paused = sync.overall == Overall.PAUSED
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 20.dp).clip(RoundedCornerShape(16.dp)).background(h.amberTint)
            .clickable(onClick = onOpenSettings).padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(painterResource(com.harmony.callsync.R.drawable.hc_alert), contentDescription = null, tint = h.amberText,
            modifier = Modifier.padding(end = 12.dp).size(20.dp))
        Text(
            if (paused) "Call uploads are paused. Tap to turn them on."
            else "Finish setup to upload calls: " + sync.missing.joinToString(", "),
            style = MaterialTheme.typography.bodyMedium, color = h.amberText, modifier = Modifier.weight(1f),
        )
    }
}

