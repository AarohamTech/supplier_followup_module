package com.harmony.callsync.ui

import android.app.Activity
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.Crossfade
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.windowInsetsTopHeight
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.DeviceFontFamilyName
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat
import com.harmony.callsync.AppSettings
import com.harmony.callsync.R
import com.harmony.callsync.auth.Company
import com.harmony.callsync.auth.HConnectAuth
import com.harmony.callsync.auth.Session
import com.harmony.callsync.auth.SessionStore
import kotlinx.coroutines.launch
import kotlin.math.PI
import kotlin.math.sin
import kotlin.random.Random

/** Condensed bold headings, close to H-Connect's web font. */
private val Condensed = FontFamily(
    Font(DeviceFontFamilyName("sans-serif-condensed"), FontWeight.Bold),
    Font(DeviceFontFamilyName("sans-serif-condensed"), FontWeight.ExtraBold),
)

private val HeroBackground = Color(0xFF07080C)

/** The small Hariom wings mark is orange on H-Connect's page whichever company is picked. */
private val HariomOrange = Color(0xFFE5602E)

/** Blue dot in the "Enterprise" segment, as on the web page. */
private val EnterpriseDot = Color(0xFF2563EB)

/**
 * H-Connect style sign-in: a dark banner with the glowing company logo on top, the sign-in form below.
 * Picking a company switches the colour theme (via [onCompanyChange]) and is sent to H-Connect.
 */
@Composable
fun LoginScreen(
    company: Company,
    onCompanyChange: (Company) -> Unit,
    onSignedIn: (Session) -> Unit,
) {
    val ctx = LocalContext.current
    val settings = remember { AppSettings(ctx) }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current

    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var showPassword by remember { mutableStateOf(false) }
    var loginUrl by remember { mutableStateOf(settings.hconnectBaseUrl) }
    var showServer by remember { mutableStateOf(false) }
    var showForgot by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    val canSubmit = username.isNotBlank() && password.isNotEmpty() && loginUrl.isNotBlank() && !busy

    LightStatusBarIcons()

    fun submit() {
        if (!canSubmit) return
        focus.clearFocus()
        busy = true
        error = null
        settings.hconnectBaseUrl = loginUrl
        scope.launch {
            when (val result = HConnectAuth.login(loginUrl, company, username.trim(), password)) {
                is HConnectAuth.Result.Success -> {
                    SessionStore(ctx).save(result.value)
                    password = ""
                    onSignedIn(result.value)
                }
                is HConnectAuth.Result.Failure -> error = result.message
            }
            busy = false
        }
    }

    Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.surface)) {
        Column(
            Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()),
        ) {
            Hero(company)

            // The form sits on a sheet that overlaps the banner slightly.
            Surface(
                modifier = Modifier.fillMaxWidth().offset(y = (-24).dp),
                shape = RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp),
                color = MaterialTheme.colorScheme.surface,
            ) {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .windowInsetsPadding(WindowInsets.navigationBars)
                        .padding(horizontal = 24.dp)
                        .padding(top = 28.dp, bottom = 40.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Column(Modifier.widthIn(max = 480.dp).fillMaxWidth()) {
                        CompanyLogos()
                        Spacer(Modifier.height(20.dp))
                        Text(
                            "SUPPLIER FOLLOW-UP AGENT",
                            color = MaterialTheme.colorScheme.primary,
                            style = MaterialTheme.typography.labelMedium.copy(
                                fontWeight = FontWeight.Bold, letterSpacing = 2.4.sp,
                            ),
                        )
                        Spacer(Modifier.height(6.dp))
                        Text(
                            "Welcome back",
                            style = TextStyle(fontFamily = Condensed, fontWeight = FontWeight.ExtraBold, fontSize = 34.sp),
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                        Text(
                            "Sign in to your H-Connect account.",
                            style = MaterialTheme.typography.bodyLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )

                        Spacer(Modifier.height(24.dp))
                        FieldLabel("Company")
                        CompanySwitch(company, enabled = !busy, onChange = { onCompanyChange(it); error = null })

                        Spacer(Modifier.height(18.dp))
                        FieldLabel("Email or username")
                        OutlinedTextField(
                            value = username, onValueChange = { username = it; error = null },
                            placeholder = { Text("you@example.com or PRAMOD") },
                            leadingIcon = { Icon(Icons.Filled.Person, contentDescription = null) },
                            singleLine = true,
                            enabled = !busy,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next),
                            shape = RoundedCornerShape(12.dp),
                            colors = fieldColors(),
                            modifier = Modifier.fillMaxWidth(),
                        )

                        Spacer(Modifier.height(14.dp))
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            FieldLabel("Password", Modifier.weight(1f))
                            Text(
                                "Forgot password?",
                                color = MaterialTheme.colorScheme.primary,
                                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                                modifier = Modifier
                                    .clip(RoundedCornerShape(6.dp))
                                    .clickable(role = Role.Button) { showForgot = true }
                                    .padding(horizontal = 4.dp, vertical = 2.dp),
                            )
                        }
                        OutlinedTextField(
                            value = password, onValueChange = { password = it; error = null },
                            placeholder = { Text("Password") },
                            leadingIcon = { Icon(Icons.Filled.Lock, contentDescription = null) },
                            trailingIcon = {
                                IconButton(onClick = { showPassword = !showPassword }) {
                                    EyeIcon(
                                        crossed = showPassword,
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                                        contentDescription = if (showPassword) "Hide password" else "Show password",
                                    )
                                }
                            },
                            singleLine = true,
                            enabled = !busy,
                            visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                            keyboardActions = KeyboardActions(onDone = { submit() }),
                            shape = RoundedCornerShape(12.dp),
                            colors = fieldColors(),
                            modifier = Modifier.fillMaxWidth(),
                        )

                        AnimatedVisibility(error != null) {
                            Surface(
                                shape = RoundedCornerShape(12.dp),
                                color = MaterialTheme.colorScheme.errorContainer,
                                contentColor = MaterialTheme.colorScheme.onErrorContainer,
                                modifier = Modifier.padding(top = 14.dp),
                            ) {
                                Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Icon(Icons.Filled.Warning, contentDescription = null, modifier = Modifier.size(20.dp))
                                    Spacer(Modifier.width(10.dp))
                                    Text(error.orEmpty(), style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }

                        Spacer(Modifier.height(24.dp))
                        val accent = MaterialTheme.colorScheme.primary
                        Button(
                            onClick = { submit() },
                            enabled = canSubmit,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(56.dp)
                                .shadow(
                                    elevation = if (canSubmit) 10.dp else 0.dp,
                                    shape = RoundedCornerShape(12.dp),
                                    ambientColor = accent, spotColor = accent,
                                ),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                disabledContainerColor = accent.copy(alpha = 0.45f),
                                disabledContentColor = Color.White.copy(alpha = 0.9f),
                            ),
                        ) {
                            if (busy) {
                                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp, color = Color.White)
                                Spacer(Modifier.width(10.dp))
                                Text("Signing in…", style = buttonText())
                            } else {
                                Text("Sign in", style = buttonText())
                                Spacer(Modifier.width(10.dp))
                                Icon(Icons.AutoMirrored.Filled.ArrowForward, contentDescription = null, modifier = Modifier.size(20.dp))
                            }
                        }

                        Spacer(Modifier.height(28.dp))
                        BuiltByHarmony(Modifier.align(Alignment.CenterHorizontally))

                        // Server address, tucked away: only for pointing a test build at another H-Connect.
                        Spacer(Modifier.height(8.dp))
                        TextButton(
                            onClick = { showServer = !showServer },
                            modifier = Modifier.align(Alignment.CenterHorizontally),
                        ) {
                            Text("H-Connect server", style = MaterialTheme.typography.labelMedium)
                            Spacer(Modifier.width(4.dp))
                            Icon(
                                if (showServer) Icons.Filled.KeyboardArrowUp else Icons.Filled.KeyboardArrowDown,
                                contentDescription = null, modifier = Modifier.size(16.dp),
                            )
                        }
                        AnimatedVisibility(showServer) {
                            OutlinedTextField(
                                value = loginUrl, onValueChange = { loginUrl = it; error = null },
                                label = { Text("H-Connect server address") },
                                singleLine = true,
                                enabled = !busy,
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                                shape = RoundedCornerShape(12.dp),
                                colors = fieldColors(),
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                    }
                }
            }
        }
        // Keeps the status bar readable when the banner scrolls underneath it.
        Box(
            Modifier
                .fillMaxWidth()
                .windowInsetsTopHeight(WindowInsets.statusBars)
                .background(HeroBackground.copy(alpha = 0.85f))
        )
    }

    if (showForgot) {
        AlertDialog(
            onDismissRequest = { showForgot = false },
            title = { Text("Forgot password?") },
            text = {
                Text(
                    "Reset it with \"Forgot password?\" on the H-Connect website, or ask your H-Connect " +
                        "administrator. Then sign in here with the new password."
                )
            },
            confirmButton = { TextButton(onClick = { showForgot = false }) { Text("OK") } },
        )
    }
}

// ---------------------------------------------------------------------------------------------
// Banner
// ---------------------------------------------------------------------------------------------

@Composable
private fun Hero(company: Company) {
    val brand = LocalBrand.current
    val glow by animateColorAsState(brand.glow, tween(500), label = "glow")
    val accentText by animateColorAsState(brand.onDarkAccent, tween(500), label = "accentText")

    Box(Modifier.fillMaxWidth().background(HeroBackground)) {
        // Soft coloured haze across the banner, like the blurred lights on H-Connect's page.
        Canvas(Modifier.matchParentSize()) {
            drawRect(
                Brush.radialGradient(
                    listOf(glow.copy(alpha = 0.55f), Color.Transparent),
                    center = Offset(size.width * 0.5f, size.height * 0.42f),
                    radius = size.width * 0.75f,
                )
            )
            drawCircle(
                Brush.radialGradient(
                    listOf(glow.copy(alpha = 0.35f), Color.Transparent),
                    center = Offset(0f, size.height * 0.55f), radius = size.width * 0.45f,
                ),
                radius = size.width * 0.45f, center = Offset(0f, size.height * 0.55f),
            )
            drawCircle(
                Brush.radialGradient(
                    listOf(glow.copy(alpha = 0.35f), Color.Transparent),
                    center = Offset(size.width, size.height * 0.5f), radius = size.width * 0.45f,
                ),
                radius = size.width * 0.45f, center = Offset(size.width, size.height * 0.5f),
            )
        }

        Column(
            Modifier
                .fillMaxWidth()
                .windowInsetsPadding(WindowInsets.statusBars)
                .padding(start = 20.dp, end = 20.dp, top = 12.dp, bottom = 48.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier
                        .size(30.dp)
                        .border(1.5.dp, accentText, RoundedCornerShape(8.dp)),
                    contentAlignment = Alignment.Center,
                ) {
                    HarmonyMark(accentText, Modifier.size(18.dp))
                }
                Spacer(Modifier.width(10.dp))
                Text(
                    "H-Connect",
                    color = Color.White,
                    style = TextStyle(fontFamily = Condensed, fontWeight = FontWeight.ExtraBold, fontSize = 21.sp),
                )
            }

            Spacer(Modifier.height(16.dp))
            Box(Modifier.size(width = 230.dp, height = 170.dp), contentAlignment = Alignment.Center) {
                Sparkles(brand.onDarkAccent, Modifier.matchParentSize())
                // Matches H-Connect: Hariom Tech shows the Zanvar "Z", Enterprise shows the Hariom wings.
                Crossfade(company, animationSpec = tween(450), label = "heroLogo") { c ->
                    when (c) {
                        Company.HARIOM_TECH -> Image(
                            painterResource(R.drawable.logo_zanvar),
                            contentDescription = "Zanvar Group",
                            modifier = Modifier.size(width = 136.dp, height = 128.dp),
                        )
                        Company.ENTERPRISE -> Image(
                            painterResource(R.drawable.logo_hariom),
                            contentDescription = "Hariom Tech",
                            colorFilter = ColorFilter.tint(Color(0xFF4F93FF)),
                            modifier = Modifier.size(width = 150.dp, height = 128.dp),
                        )
                    }
                }
            }

            Spacer(Modifier.height(10.dp))
            Text(
                "H-Connect",
                color = Color.White.copy(alpha = 0.92f),
                style = TextStyle(fontFamily = Condensed, fontWeight = FontWeight.Bold, fontSize = 17.sp),
            )
            Spacer(Modifier.height(10.dp))
            Text(
                buildAnnotatedString {
                    append("Every purchase order,\n")
                    withStyle(SpanStyle(color = accentText)) { append("followed through.") }
                },
                color = Color.White,
                textAlign = TextAlign.Center,
                style = TextStyle(fontFamily = Condensed, fontWeight = FontWeight.ExtraBold, fontSize = 28.sp, lineHeight = 32.sp),
            )
            Spacer(Modifier.height(10.dp))
            Text(
                "Supplier replies, follow-ups, risk signals and shipments for Zanvar Group, in one control tower.",
                color = Color.White.copy(alpha = 0.68f),
                textAlign = TextAlign.Center,
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.widthIn(max = 420.dp),
            )
        }
    }
}

/** Twinkling particles around the hero logo, a light take on H-Connect's particle effect. */
@Composable
private fun Sparkles(color: Color, modifier: Modifier) {
    val particles = remember {
        val r = Random(42)
        List(110) {
            // Mostly on a ring around the logo, a few scattered further out.
            val angle = r.nextFloat() * 2 * PI.toFloat()
            val dist = if (r.nextFloat() < 0.8f) 0.62f + r.nextFloat() * 0.3f else 0.3f + r.nextFloat() * 0.75f
            Particle(
                x = 0.5f + kotlin.math.cos(angle) * dist * 0.5f,
                y = 0.5f + sin(angle) * dist * 0.5f,
                radius = 0.6f + r.nextFloat() * 1.6f,
                phase = r.nextFloat() * 2 * PI.toFloat(),
                white = r.nextFloat() < 0.45f,
            )
        }
    }
    val t by rememberInfiniteTransition(label = "sparkle").animateFloat(
        initialValue = 0f, targetValue = 2 * PI.toFloat(),
        animationSpec = infiniteRepeatable(tween(4000, easing = LinearEasing), RepeatMode.Restart),
        label = "sparkleT",
    )
    Canvas(modifier) {
        for (p in particles) {
            val alpha = 0.25f + 0.6f * ((sin(t + p.phase) + 1f) / 2f)
            drawCircle(
                color = (if (p.white) Color.White else color).copy(alpha = alpha),
                radius = p.radius * density,
                center = Offset(p.x * size.width, p.y * size.height),
            )
        }
    }
}

private class Particle(val x: Float, val y: Float, val radius: Float, val phase: Float, val white: Boolean)

// ---------------------------------------------------------------------------------------------
// Form pieces
// ---------------------------------------------------------------------------------------------

@Composable
private fun CompanyLogos() {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Surface(
            shape = RoundedCornerShape(8.dp),
            color = Color.White,
            border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            modifier = Modifier.size(48.dp),
        ) {
            Image(
                painterResource(R.drawable.logo_zanvar),
                contentDescription = "Zanvar Group",
                modifier = Modifier.padding(6.dp),
            )
        }
        Spacer(Modifier.width(12.dp))
        Box(Modifier.width(1.dp).height(32.dp).background(MaterialTheme.colorScheme.outlineVariant))
        Spacer(Modifier.width(12.dp))
        Image(
            painterResource(R.drawable.logo_hariom),
            contentDescription = "Hariom Tech",
            colorFilter = ColorFilter.tint(HariomOrange),
            modifier = Modifier.size(48.dp),
        )
    }
}

@Composable
private fun CompanySwitch(selected: Company, enabled: Boolean, onChange: (Company) -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.7f))
            .padding(4.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Company.entries.forEach { c ->
            val isSelected = c == selected
            val borderColor by animateColorAsState(
                if (isSelected) MaterialTheme.colorScheme.primary.copy(alpha = 0.55f) else Color.Transparent,
                label = "segBorder",
            )
            val bg by animateColorAsState(
                if (isSelected) MaterialTheme.colorScheme.surface else Color.Transparent,
                label = "segBg",
            )
            Row(
                Modifier
                    .weight(1f)
                    .height(48.dp)
                    .shadow(if (isSelected) 2.dp else 0.dp, RoundedCornerShape(11.dp))
                    .clip(RoundedCornerShape(11.dp))
                    .background(bg)
                    .border(1.dp, borderColor, RoundedCornerShape(11.dp))
                    .clickable(enabled = enabled, role = Role.RadioButton) { onChange(c) },
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                when (c) {
                    Company.ENTERPRISE -> Box(Modifier.size(8.dp).clip(CircleShape).background(EnterpriseDot))
                    Company.HARIOM_TECH -> Box(
                        Modifier
                            .size(22.dp)
                            .border(1.dp, HariomOrange.copy(alpha = 0.5f), RoundedCornerShape(5.dp))
                            .padding(2.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Image(
                            painterResource(R.drawable.logo_hariom),
                            contentDescription = null,
                            colorFilter = ColorFilter.tint(HariomOrange),
                        )
                    }
                }
                Spacer(Modifier.width(10.dp))
                Text(
                    c.label,
                    style = MaterialTheme.typography.bodyLarge.copy(
                        fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Normal,
                    ),
                    color = if (isSelected) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun FieldLabel(text: String, modifier: Modifier = Modifier) {
    Text(
        text,
        style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
        color = MaterialTheme.colorScheme.onSurface,
        modifier = modifier.padding(bottom = 8.dp),
    )
}

@Composable
private fun fieldColors() = OutlinedTextFieldDefaults.colors(
    unfocusedBorderColor = MaterialTheme.colorScheme.outlineVariant,
    focusedBorderColor = MaterialTheme.colorScheme.primary,
    unfocusedLeadingIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
    focusedLeadingIconColor = MaterialTheme.colorScheme.primary,
)

@Composable
private fun buttonText() = TextStyle(fontFamily = Condensed, fontWeight = FontWeight.Bold, fontSize = 19.sp)

@Composable
private fun BuiltByHarmony(modifier: Modifier = Modifier) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier.size(18.dp).border(1.dp, MaterialTheme.colorScheme.primary, RoundedCornerShape(4.dp)),
            contentAlignment = Alignment.Center,
        ) {
            HarmonyMark(MaterialTheme.colorScheme.primary, Modifier.size(11.dp))
        }
        Spacer(Modifier.width(8.dp))
        Text(
            buildAnnotatedString {
                append("Built by  ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurface)) {
                    append("Harmony")
                }
            },
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

// ---------------------------------------------------------------------------------------------
// Drawn icons
// ---------------------------------------------------------------------------------------------

/** The Harmony "M" mark, drawn as lines so it can take the theme colour. */
@Composable
private fun HarmonyMark(color: Color, modifier: Modifier) {
    Canvas(modifier) { drawHarmonyMark(color) }
}

private fun DrawScope.drawHarmonyMark(color: Color) {
    val w = size.width
    val h = size.height
    fun p(x: Float, y: Float) = Offset(x * w, y * h)
    val stroke = (w * 0.09f).coerceAtLeast(1.2f)
    val lines = listOf(
        p(0.10f, 0.14f) to p(0.10f, 0.92f),  // left upright
        p(0.90f, 0.14f) to p(0.90f, 0.92f),  // right upright
        p(0.10f, 0.14f) to p(0.90f, 0.92f),  // left top -> right bottom
        p(0.90f, 0.14f) to p(0.10f, 0.92f),  // right top -> left bottom
        p(0.50f, 0.04f) to p(0.16f, 0.80f),  // centre peak, left leg
        p(0.50f, 0.04f) to p(0.84f, 0.80f),  // centre peak, right leg
    )
    for ((a, b) in lines) drawLine(color, a, b, strokeWidth = stroke, cap = StrokeCap.Round)
}

/** Eye icon for show/hide password (the extended icon set isn't bundled). */
@Composable
private fun EyeIcon(crossed: Boolean, tint: Color, contentDescription: String) {
    Canvas(
        Modifier
            .size(22.dp)
            .semantics { this.contentDescription = contentDescription }
    ) {
        val w = size.width
        val h = size.height
        val stroke = Stroke(width = 1.8f * density, cap = StrokeCap.Round, join = StrokeJoin.Round)
        val path = androidx.compose.ui.graphics.Path().apply {
            moveTo(w * 0.06f, h * 0.5f)
            quadraticTo(w * 0.5f, h * 0.02f, w * 0.94f, h * 0.5f)
            quadraticTo(w * 0.5f, h * 0.98f, w * 0.06f, h * 0.5f)
            close()
        }
        drawPath(path, tint, style = stroke)
        drawCircle(tint, radius = w * 0.14f, center = Offset(w / 2, h / 2), style = stroke)
        if (crossed) {
            drawLine(tint, Offset(w * 0.14f, h * 0.12f), Offset(w * 0.86f, h * 0.88f), strokeWidth = 1.8f * density, cap = StrokeCap.Round)
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------------------------

/** The banner is dark, so status bar icons must be light while this screen is shown. */
@Composable
private fun LightStatusBarIcons() {
    val view = LocalView.current
    DisposableEffect(view) {
        val window = (view.context as? Activity)?.window
        val controller = window?.let { WindowCompat.getInsetsController(it, view) }
        val previous = controller?.isAppearanceLightStatusBars
        controller?.isAppearanceLightStatusBars = false
        onDispose { if (previous != null) controller.isAppearanceLightStatusBars = previous }
    }
}
