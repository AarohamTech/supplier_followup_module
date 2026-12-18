package com.harmony.callsync.ui

import android.Manifest
import android.os.Build
import android.os.Bundle
import android.text.format.DateUtils
import android.text.format.Formatter
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.harmony.callsync.AppSettings
import com.harmony.callsync.CallMonitorService
import com.harmony.callsync.Perms
import com.harmony.callsync.RecordingEntry
import com.harmony.callsync.RecordingSources
import com.harmony.callsync.SyncScheduler
import com.harmony.callsync.UploadDb
import com.harmony.callsync.Uploader
import com.harmony.callsync.auth.HConnectAuth
import com.harmony.callsync.auth.ServerAuth
import com.harmony.callsync.auth.Session
import com.harmony.callsync.auth.SessionStore
import com.harmony.callsync.update.Updater
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val ctx = LocalContext.current
            val settings = remember { AppSettings(ctx) }
            val store = remember { SessionStore(ctx) }
            var session by remember {
                mutableStateOf(store.get()?.let { if (it.isExpired()) { store.clear(); null } else it })
            }
            // Company picked on the sign-in screen; drives the colour theme (red / blue) app-wide.
            var company by remember { mutableStateOf(session?.company ?: settings.hconnectCompany) }

            fun signedIn(s: Session) {
                store.save(s)
                session = s
                s.company?.let { company = it }
                ServerAuth.clearSignInNotice(ctx)
                if (!s.mustChangePassword) SyncScheduler.syncNow(ctx) // upload whatever waited for the sign-in
            }

            // On every start: is the stored H-Connect sign-in still accepted? (expired / deactivated -> sign in)
            LaunchedEffect(session?.accessToken) {
                val s = session ?: return@LaunchedEffect
                val (check, updated) = HConnectAuth.check(settings.hconnectBaseUrl, s)
                when (check) {
                    HConnectAuth.Check.INVALID -> { store.clear(); session = null }
                    HConnectAuth.Check.VALID -> updated?.let { store.save(it); session = it }
                    HConnectAuth.Check.UNREACHABLE -> Unit // offline: keep it; uploads find out on their own
                }
            }

            var themeMode by remember { mutableStateOf(ThemeMode.of(settings.themeMode)) }
            val themeController = remember(themeMode) {
                ThemeController(themeMode) { themeMode = it; settings.themeMode = it.key }
            }
            // Sign-in screens wear H-Connect's company colours; the signed-in app has its own look.
            CallSyncTheme(company, branded = session == null || session?.mustChangePassword == true, mode = themeMode) {
              androidx.compose.runtime.CompositionLocalProvider(LocalThemeController provides themeController) {
                val current = session
                when {
                    current == null -> LoginScreen(
                        company = company,
                        onCompanyChange = { company = it; settings.hconnectCompany = it },
                        onSignedIn = { signedIn(it) },
                    )
                    current.mustChangePassword -> ChangePasswordScreen(
                        session = current,
                        onChanged = { signedIn(current.copy(mustChangePassword = false)) },
                        onSignOut = { store.clear(); session = null },
                    )
                    else -> AppShell(
                        session = current,
                        onSessionChange = { store.save(it); session = it; it.company?.let { c -> company = c } },
                        onSignOut = { store.clear(); session = null },
                        // A notification ("New PO to approve") opens its tab.
                        initialTab = intent?.getStringExtra(com.harmony.callsync.HConnectWatchWorker.EXTRA_TAB),
                    )
                }
              }
            }
        }
    }
}

internal data class Snapshot(
    val loaded: Boolean = false,
    val recent: List<RecordingEntry> = emptyList(),
    val counts: Map<String, Int> = emptyMap(),
    val folders: List<Pair<String, Boolean>> = emptyList(),
    val storage: Boolean = true,
    val phoneState: Boolean = true,
    val callLog: Boolean = true,
    val notifications: Boolean = true,
    val battery: Boolean = true,
)

internal enum class Overall { ACTIVE, SETUP, PAUSED }

@Composable
internal fun StatTile(label: String, value: Int, color: Color, modifier: Modifier = Modifier) {
    Surface(modifier = modifier, shape = RoundedCornerShape(16.dp), color = MaterialTheme.colorScheme.surface.copy(alpha = 0.75f)) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 12.dp)) {
            Text(value.toString(), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, color = color)
            Text(label, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

// ------------------------------------------------------------------ update

/** Only states worth a card; a failed background check stays silent. */
internal fun updateCardState(state: Updater.State): Updater.State? = when (state) {
    is Updater.State.Available, is Updater.State.Downloading, is Updater.State.Installing -> state
    is Updater.State.Error -> if (state.release != null) state else null
    else -> null
}

@Composable
internal fun UpdateCard(state: Updater.State, onUpdate: (Updater.Release) -> Unit) {
    val ctx = LocalContext.current
    val release = when (state) {
        is Updater.State.Available -> state.release
        is Updater.State.Downloading -> state.release
        is Updater.State.Installing -> state.release
        is Updater.State.Error -> state.release
        else -> null
    } ?: return

    Card(
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.primaryContainer,
            contentColor = MaterialTheme.colorScheme.onPrimaryContainer,
        ),
    ) {
        Column(Modifier.padding(18.dp).animateContentSize(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconBadge(Icons.Filled.Star, MaterialTheme.colorScheme.primary)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text("Update available", style = MaterialTheme.typography.titleMedium)
                    Text(
                        "Version ${release.versionName} · ${Formatter.formatShortFileSize(ctx, release.size)}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
            if (release.notes.isNotBlank()) Text(release.notes, style = MaterialTheme.typography.bodyMedium)
            when (state) {
                is Updater.State.Downloading -> {
                    LinearProgressIndicator(progress = { state.progress }, modifier = Modifier.fillMaxWidth())
                    Text("Downloading… ${(state.progress * 100).toInt()}%", style = MaterialTheme.typography.bodySmall)
                }
                is Updater.State.Installing -> {
                    LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                    Text("Installing… confirm on the system prompt", style = MaterialTheme.typography.bodySmall)
                }
                is Updater.State.Error -> {
                    Text(state.message, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                    Button(onClick = { onUpdate(release) }) { Text("Try again") }
                }
                else -> Button(onClick = { onUpdate(release) }, modifier = Modifier.fillMaxWidth()) { Text("Update now") }
            }
        }
    }
}

// ------------------------------------------------------------------ server

@Composable
internal fun FoldersCard(
    folders: List<Pair<String, Boolean>>,
    custom: List<String>,
    onAdd: (String) -> Unit,
    onRemove: (String) -> Unit,
) {
    val found = folders.filter { it.second }.map { it.first }
    val notFound = folders.filterNot { it.second }.map { it.first }
    var showAll by remember { mutableStateOf(false) }
    var newFolder by remember { mutableStateOf("") }
    val status = LocalStatusColors.current

    SectionCard(
        icon = Icons.AutoMirrored.Filled.List,
        title = "Recording folders",
        trailing = { CountPill(if (found.isEmpty()) "none found" else "${found.size} found", ok = found.isNotEmpty()) },
    ) {
        if (found.isEmpty()) {
            Text(
                "No recording folder found yet. Turn on call recording in your phone's dialer, or add its folder below.",
                style = MaterialTheme.typography.bodyMedium,
                color = status.warning,
            )
        }
        found.forEach { FolderRow(it, active = true, removable = it in custom, onRemove = { onRemove(it) }) }

        TextButton(onClick = { showAll = !showAll }, contentPadding = PaddingValues(0.dp)) {
            Text(if (showAll) "Hide other locations" else "Show ${notFound.size} other checked locations")
        }
        AnimatedVisibility(showAll) {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                notFound.forEach { FolderRow(it, active = false, removable = it in custom, onRemove = { onRemove(it) }) }
            }
        }

        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = newFolder, onValueChange = { newFolder = it },
                label = { Text("Add a folder") },
                placeholder = { Text("e.g. Recordings/Call") },
                singleLine = true,
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.weight(1f),
            )
            Spacer(Modifier.width(8.dp))
            FilledTonalIconButton(
                onClick = { if (newFolder.isNotBlank()) { onAdd(newFolder); newFolder = "" } },
                modifier = Modifier.size(52.dp),
            ) { Icon(Icons.Filled.Add, contentDescription = "Add folder") }
        }
    }
}

@Composable
private fun FolderRow(path: String, active: Boolean, removable: Boolean, onRemove: () -> Unit) {
    val status = LocalStatusColors.current
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier.size(8.dp).clip(CircleShape)
                .background(if (active) status.success else MaterialTheme.colorScheme.outlineVariant)
        )
        Spacer(Modifier.width(10.dp))
        Text(
            path,
            fontFamily = FontFamily.Monospace,
            style = MaterialTheme.typography.bodySmall,
            color = if (active) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.weight(1f),
        )
        if (removable) {
            IconButton(onClick = onRemove, modifier = Modifier.size(32.dp)) {
                Icon(Icons.Filled.Close, contentDescription = "Remove", modifier = Modifier.size(18.dp))
            }
        }
    }
}

// ------------------------------------------------------------------ recordings

@Composable
private fun RecentCard(
    recent: List<RecordingEntry>,
    loaded: Boolean,
    failed: Int,
    syncFrom: Long,
    onSyncNow: () -> Unit,
    onRetry: () -> Unit,
    onBackfill: () -> Unit,
) {
    val ctx = LocalContext.current
    SectionCard(
        icon = Icons.Filled.Call,
        title = "Recent recordings",
        trailing = {
            FilledTonalButton(onClick = onSyncNow, contentPadding = PaddingValues(horizontal = 14.dp)) {
                Icon(Icons.Filled.Refresh, contentDescription = null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text("Sync now")
            }
        },
    ) {
        if (failed > 0) {
            OutlinedButton(onClick = onRetry, modifier = Modifier.fillMaxWidth()) { Text("Retry $failed failed upload(s)") }
        }
        if (loaded && recent.isEmpty()) {
            Column(
                Modifier.fillMaxWidth().padding(vertical = 18.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                IconBadge(Icons.Filled.Phone, MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(10.dp))
                Text("No recordings yet", style = MaterialTheme.typography.titleSmall)
                Text(
                    "Make a call. It shows up here a few seconds after you hang up.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    textAlign = TextAlign.Center,
                )
            }
        }
        recent.forEachIndexed { i, entry ->
            if (i > 0) HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            RecordingRow(entry)
        }
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        Text(
            if (syncFrom == 0L) "Including all older recordings"
            else "Only recordings made after ${DateUtils.formatDateTime(ctx, syncFrom, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_SHOW_TIME)} are uploaded",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        if (syncFrom != 0L) {
            TextButton(onClick = onBackfill, contentPadding = PaddingValues(0.dp)) { Text("Also upload older recordings…") }
        }
    }
}

@Composable
internal fun RecordingRow(e: RecordingEntry) {
    val ctx = LocalContext.current
    val status = LocalStatusColors.current
    val scheme = MaterialTheme.colorScheme
    val (icon, color, label) = when (e.status) {
        UploadDb.STATUS_UPLOADED -> Triple(
            Icons.Filled.CheckCircle, status.success,
            if (e.deletedLocal) "Uploaded · removed from phone" else "Uploaded",
        )
        UploadDb.STATUS_FAILED -> Triple(Icons.Filled.Warning, scheme.error, "Failed · attempt ${e.attempts}")
        UploadDb.STATUS_MISSING -> Triple(Icons.Filled.Warning, scheme.error, "File deleted")
        UploadDb.STATUS_SKIPPED -> Triple(Icons.Filled.Info, scheme.onSurfaceVariant, e.lastError ?: "Not uploaded")
        else -> Triple(Icons.Filled.Refresh, scheme.primary, if (e.lastError != null) "Waiting to retry" else "Pending")
    }
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier.size(38.dp).clip(CircleShape).background(color.copy(alpha = 0.12f)),
            contentAlignment = Alignment.Center,
        ) { Icon(icon, contentDescription = label, tint = color, modifier = Modifier.size(20.dp)) }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(displayName(e.name), style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                "${relative(e.modified)} · ${Formatter.formatShortFileSize(ctx, e.size)} · $label",
                style = MaterialTheme.typography.bodySmall,
                color = if (e.status == UploadDb.STATUS_UPLOADED) scheme.onSurfaceVariant else color,
            )
            if (e.lastError != null && e.status != UploadDb.STATUS_UPLOADED) {
                Text(
                    e.lastError,
                    style = MaterialTheme.typography.bodySmall,
                    color = scheme.onSurfaceVariant,
                    maxLines = 2, overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

// ------------------------------------------------------------------ footer & shared pieces

@Composable
internal fun SectionCard(
    icon: ImageVector,
    title: String,
    trailing: @Composable () -> Unit = {},
    onHeaderClick: (() -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    Card(
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp),
    ) {
        Column(Modifier.padding(18.dp).animateContentSize(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(
                Modifier.fillMaxWidth().then(
                    if (onHeaderClick != null) Modifier.clip(RoundedCornerShape(12.dp)).clickable(onClick = onHeaderClick) else Modifier
                ),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconBadge(icon, MaterialTheme.colorScheme.primary)
                Spacer(Modifier.width(12.dp))
                Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) { trailing() }
            }
            content()
        }
    }
}

@Composable
internal fun IconBadge(icon: ImageVector, tint: Color, small: Boolean = false) {
    val size = if (small) 34.dp else 40.dp
    Box(
        Modifier.size(size).clip(RoundedCornerShape(12.dp)).background(tint.copy(alpha = 0.12f)),
        contentAlignment = Alignment.Center,
    ) { Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(if (small) 18.dp else 22.dp)) }
}

@Composable
internal fun CountPill(text: String, ok: Boolean) {
    val status = LocalStatusColors.current
    Surface(
        shape = RoundedCornerShape(50),
        color = if (ok) status.successContainer else status.warningContainer,
        contentColor = if (ok) status.onSuccessContainer else status.onWarningContainer,
    ) {
        Text(text, style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp))
    }
}

/** "Call Prithviraj Shahapure_261208_211038.m4a" -> "Prithviraj Shahapure". */
internal fun displayName(fileName: String): String {
    val name = fileName.substringBeforeLast('.')
        .replace(Regex("""[_\- ]\d{6}[_\- ]\d{6}$"""), "")
        .removePrefix("Call recording ")
        .removePrefix("Call ")
        .trim()
    return name.ifBlank { fileName }
}

internal fun relative(time: Long): String =
    DateUtils.getRelativeTimeSpanString(time, System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS).toString()
