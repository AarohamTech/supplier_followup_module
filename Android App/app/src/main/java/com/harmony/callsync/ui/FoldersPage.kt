package com.harmony.callsync.ui

import android.net.Uri
import android.provider.DocumentsContract
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import com.harmony.callsync.RecordingSources

/**
 * Profile & settings > Recording folders. The user's own folders first (always listed, with whether
 * the phone has them and how many recordings they hold), then the dialer folders found
 * automatically. A folder is added with the system folder picker or by typing a path.
 */
@Composable
internal fun FoldersPage(sync: SyncState) {
    val h = LocalHc.current
    val s = sync.snapshot
    var typed by remember { mutableStateOf("") }
    var showChecked by remember { mutableStateOf(false) }

    fun add(input: String) {
        val folder = sync.addFolder(input)
        when {
            folder == null -> sync.say("That isn't a folder path. Example: Recordings/Call")
            else -> {
                typed = ""
                if (!java.io.File(RecordingSources.root, folder).isDirectory) sync.say("Added, but this phone has no folder \"$folder\" yet")
                else sync.say("Added $folder: new call recordings in it will be uploaded")
            }
        }
    }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri: Uri? ->
        if (uri == null) return@rememberLauncherForActivityResult
        val id = runCatching { DocumentsContract.getTreeDocumentId(uri) }.getOrNull().orEmpty()
        // "primary:Recordings/Call" = internal storage. Other volumes (SD cards) aren't scanned.
        if (id.startsWith("primary:")) add(id.removePrefix("primary:"))
        else sync.say("Pick a folder in the phone's internal storage, not on an SD card")
    }

    val custom = sync.customFolders
    val auto = s.folders.filter { (path, _) -> custom.none { it.equals(path, ignoreCase = true) } }
    val found = auto.filter { it.second }
    val notFound = auto.filterNot { it.second }

    Text("The app uploads call recordings from these folders, made after the app was installed or updated. Add your dialer's folder if it isn't found automatically.",
        color = h.text2, style = MaterialTheme.typography.bodyLarge)

    // ---- add
    RedButton("Choose folder", { picker.launch(null) }, Modifier.fillMaxWidth())
    Row(verticalAlignment = Alignment.CenterVertically) {
        OutlinedTextField(
            value = typed, onValueChange = { typed = it },
            label = { Text("Or type a path") }, placeholder = { Text("e.g. Recordings/Call") },
            singleLine = true, shape = RoundedCornerShape(14.dp), modifier = Modifier.weight(1f),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { if (typed.isNotBlank()) add(typed) }),
        )
        Spacer(Modifier.width(8.dp))
        GreyButton("Add", { if (typed.isNotBlank()) add(typed) }, Modifier.width(88.dp), enabled = typed.isNotBlank())
    }

    // ---- the user's folders
    if (custom.isNotEmpty()) {
        Text("Your folders", color = h.text, style = MaterialTheme.typography.titleLarge)
        HcCard(Modifier.fillMaxWidth(), radius = 20.dp) {
            Column(Modifier.padding(vertical = 4.dp)) {
                custom.forEachIndexed { i, folder ->
                    if (i > 0) HcDivider()
                    val exists = s.folders.firstOrNull { it.first.equals(folder, ignoreCase = true) }?.second ?: false
                    val count = remember(folder, s.recent) { RecordingSources.recordingsIn(folder).size }
                    FolderLine(folder, if (!exists) "Not found on this phone" else "$count recording${if (count == 1) "" else "s"} here",
                        ok = exists, onRemove = { sync.removeFolder(folder); sync.say("Removed $folder") })
                }
            }
        }
    }

    // ---- found automatically
    Text("Found automatically", color = h.text, style = MaterialTheme.typography.titleLarge)
    HcCard(Modifier.fillMaxWidth(), radius = 20.dp) {
        Column(Modifier.padding(vertical = 4.dp)) {
            if (found.isEmpty()) FolderLine("None yet", "Turn on call recording in your dialer, or add its folder above", ok = false)
            found.forEachIndexed { i, (folder, _) ->
                if (i > 0) HcDivider()
                FolderLine(folder, "Dialer folder", ok = true)
            }
        }
    }
    TextButton(onClick = { showChecked = !showChecked }) {
        Text(if (showChecked) "Hide other checked locations" else "Show ${notFound.size} other checked locations", color = h.redText)
    }
    if (showChecked) {
        notFound.forEach { (folder, _) -> Text(folder, color = h.muted, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall) }
    }

}

@Composable
private fun FolderLine(path: String, note: String, ok: Boolean, onRemove: (() -> Unit)? = null) {
    val h = LocalHc.current
    Row(Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(10.dp).clip(CircleShape).background(if (ok) h.green else h.faint))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(path, color = h.text, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodyMedium)
            Text(note, color = if (ok) h.muted else h.redText, style = MaterialTheme.typography.bodySmall)
        }
        if (onRemove != null) TextButton(onClick = onRemove) { Text("Remove", color = h.text2) }
    }
}
