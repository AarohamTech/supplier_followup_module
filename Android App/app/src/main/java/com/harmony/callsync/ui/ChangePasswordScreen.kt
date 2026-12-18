package com.harmony.callsync.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.harmony.callsync.AppSettings
import com.harmony.callsync.auth.HConnectAuth
import com.harmony.callsync.auth.Session
import kotlinx.coroutines.launch

/**
 * Shown after sign-in when H-Connect says the account has a temporary password
 * (user.must_change_password). Nothing uploads until it is changed.
 */
@Composable
fun ChangePasswordScreen(
    session: Session,
    onChanged: () -> Unit,
    onSignOut: () -> Unit,
    /** true: H-Connect requires it (temporary password); false: the user chose to, from Profile. */
    forced: Boolean = true,
) {
    if (!forced) androidx.activity.compose.BackHandler(onBack = onSignOut)
    val ctx = LocalContext.current
    val settings = remember { AppSettings(ctx) }
    val scope = rememberCoroutineScope()
    var current by remember { mutableStateOf("") }
    var new by remember { mutableStateOf("") }
    var repeat by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    val mismatch = repeat.isNotEmpty() && new != repeat
    val canSubmit = current.isNotEmpty() && new.length in 8..128 && new == repeat && !busy

    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surface) {
        Column(
            Modifier.fillMaxSize().safeDrawingPadding().imePadding().verticalScroll(rememberScrollState()).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Column(Modifier.widthIn(max = 480.dp).fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Spacer(Modifier.height(24.dp))
                Text(if (forced) "Choose a new password" else "Change password", style = MaterialTheme.typography.headlineSmall)
                Text(
                    if (forced) "Hi ${session.label}. Your H-Connect account has a temporary password. " +
                        "Set your own password to continue. It also becomes your H-Connect web password."
                    else "This changes your H-Connect password, for the website too.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                PasswordField(if (forced) "Temporary (current) password" else "Current password", current, !busy) { current = it; error = null }
                PasswordField("New password (8 or more characters)", new, !busy) { new = it; error = null }
                PasswordField("Repeat new password", repeat, !busy, isError = mismatch) { repeat = it; error = null }
                if (mismatch) Text("The passwords don't match", color = MaterialTheme.colorScheme.error,
                    style = MaterialTheme.typography.bodySmall)
                error?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium) }
                Button(
                    onClick = {
                        busy = true; error = null
                        scope.launch {
                            when (val r = HConnectAuth.changePassword(settings.hconnectBaseUrl, session, current, new)) {
                                is HConnectAuth.Result.Success -> onChanged()
                                is HConnectAuth.Result.Failure -> error = r.message
                            }
                            busy = false
                        }
                    },
                    enabled = canSubmit,
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.fillMaxWidth().height(52.dp),
                ) {
                    if (busy) {
                        CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = Color.White)
                        Spacer(Modifier.width(10.dp))
                    }
                    Text(if (busy) "Saving…" else "Save new password")
                }
                TextButton(onClick = onSignOut, enabled = !busy, modifier = Modifier.align(Alignment.CenterHorizontally)) {
                    Text(if (forced) "Sign out" else "Cancel")
                }
            }
        }
    }
}

@Composable
private fun PasswordField(label: String, value: String, enabled: Boolean, isError: Boolean = false, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value, onValueChange = onChange,
        label = { Text(label) },
        singleLine = true,
        enabled = enabled,
        isError = isError,
        visualTransformation = PasswordVisualTransformation(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
        shape = RoundedCornerShape(12.dp),
        modifier = Modifier.fillMaxWidth(),
    )
}
