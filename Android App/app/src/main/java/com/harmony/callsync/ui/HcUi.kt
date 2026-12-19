package com.harmony.callsync.ui

import androidx.annotation.DrawableRes
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.harmony.callsync.R

/*
 * Building blocks of the H-Connect mobile design (Design_imgs.pdf). Colours come from [LocalHc].
 */

/** White card with a hairline border and generous rounding (20-24 dp in the design). */
@Composable
fun HcCard(
    modifier: Modifier = Modifier,
    color: Color? = null,
    borderColor: Color? = null,
    radius: Dp = 24.dp,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val h = LocalHc.current
    val shape = RoundedCornerShape(radius)
    Column(
        modifier
            .clip(shape)
            .background(color ?: h.card)
            .border(1.dp, borderColor ?: h.border, shape)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        content = content,
    )
}

/** Near-black summary card ("Waiting on you", "Today", PO value). */
@Composable
fun InkCard(modifier: Modifier = Modifier, radius: Dp = 28.dp, onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    val h = LocalHc.current
    Column(
        modifier.clip(RoundedCornerShape(radius)).background(h.ink)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        content = content,
    )
}

/** Page header: optional red caps eyebrow ("HARIOM TECH"), big title, round actions on the right. */
@Composable
fun HcHeader(
    title: String,
    eyebrow: String? = null,
    greeting: String? = null,
    actions: @Composable RowScope.() -> Unit = {},
) {
    val h = LocalHc.current
    Row(
        Modifier.fillMaxWidth().windowInsetsPadding(WindowInsets.statusBars).padding(start = 20.dp, end = 20.dp, top = 16.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            if (eyebrow != null) {
                Text(eyebrow.uppercase(), color = h.redText, style = MaterialTheme.typography.labelLarge.copy(letterSpacing = 1.2.sp))
            }
            if (greeting != null) Text(greeting, color = h.muted, style = MaterialTheme.typography.bodyLarge)
            Text(title, style = MaterialTheme.typography.headlineMedium, color = h.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically, content = actions)
    }
}

/** Header for pages opened from another page: back arrow, optional eyebrow and title, actions. */
@Composable
fun HcBackHeader(title: String, onBack: () -> Unit, eyebrow: String? = null, actions: @Composable RowScope.() -> Unit = {}) {
    val h = LocalHc.current
    Row(
        Modifier.fillMaxWidth().windowInsetsPadding(WindowInsets.statusBars).padding(start = 8.dp, end = 16.dp, top = 8.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(48.dp).clip(CircleShape).clickable(onClick = onBack), contentAlignment = Alignment.Center) {
            Icon(painterResource(R.drawable.hc_arrow_left), "Back", tint = h.text, modifier = Modifier.size(24.dp))
        }
        Spacer(Modifier.width(6.dp))
        Column(Modifier.weight(1f)) {
            if (eyebrow != null) {
                Text(eyebrow.uppercase(), color = h.redText, style = MaterialTheme.typography.labelLarge.copy(letterSpacing = 1.2.sp))
            }
            Text(title, style = MaterialTheme.typography.headlineSmall.copy(fontSize = 26.sp), color = h.text,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically, content = actions)
    }
}

/** 44-48 dp round button: white with a border, or [ink] / [red] filled. */
@Composable
fun CircleButton(
    @DrawableRes icon: Int,
    contentDescription: String?,
    onClick: () -> Unit,
    style: CircleStyle = CircleStyle.PLAIN,
    size: Dp = 48.dp,
) {
    val h = LocalHc.current
    val (bg, fg) = when (style) {
        CircleStyle.PLAIN -> h.card to h.text
        CircleStyle.RED -> h.red to h.onRed
        CircleStyle.INK -> (if (h.dark) h.ink else h.ink) to h.onInk
    }
    Box(
        Modifier.size(size).clip(CircleShape).background(bg)
            .then(if (style == CircleStyle.PLAIN) Modifier.border(1.dp, h.border, CircleShape) else Modifier)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) { Icon(painterResource(icon), contentDescription, tint = fg, modifier = Modifier.size(size * 0.44f)) }
}

enum class CircleStyle { PLAIN, RED, INK }

/** The signed-in user's initials in a red-tinted circle; opens Profile & settings. */
@Composable
fun ProfileAvatar(label: String, onClick: () -> Unit, size: Dp = 48.dp) {
    val h = LocalHc.current
    Box(Modifier.size(size).clip(CircleShape).background(h.redTint).clickable(onClick = onClick), contentAlignment = Alignment.Center) {
        Text(initials(label), color = h.redText2, style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold,
            fontSize = (size.value * 0.34f).sp))
    }
}

/** Rounded-square initials ("SS" for Shree Steel), on the subtle grey. */
@Composable
fun InitialsSquare(name: String, size: Dp = 48.dp) {
    val h = LocalHc.current
    Box(Modifier.size(size).clip(RoundedCornerShape(14.dp)).background(h.subtle), contentAlignment = Alignment.Center) {
        Text(initials(name), color = h.text, style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold))
    }
}

enum class Tone { RED, AMBER, GREEN, GREY }

/** Small rounded badge: "Urgent" (red), "Over budget" (amber), "+8 days", "Uploaded · 482 kB" (green). */
@Composable
fun Badge(text: String, tone: Tone, modifier: Modifier = Modifier, big: Boolean = false) {
    val h = LocalHc.current
    val (bg, fg) = when (tone) {
        Tone.RED -> h.redTint to h.redText
        Tone.AMBER -> h.amberTint to h.amberText
        Tone.GREEN -> h.greenTint to h.greenText
        Tone.GREY -> h.subtle to h.text2
    }
    Text(
        text, color = fg, maxLines = 1, overflow = TextOverflow.Ellipsis,
        style = (if (big) MaterialTheme.typography.labelLarge else MaterialTheme.typography.labelMedium).copy(fontWeight = FontWeight.Bold),
        modifier = modifier.clip(RoundedCornerShape(50)).background(bg).padding(horizontal = 10.dp, vertical = 4.dp),
    )
}

/** Grey chip with semibold text: "PO-2412-0164", "Commitment". */
@Composable
fun RefChip(text: String, modifier: Modifier = Modifier) {
    val h = LocalHc.current
    Text(
        text, color = h.text2, maxLines = 1,
        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
        modifier = modifier.clip(RoundedCornerShape(8.dp)).background(h.subtle).padding(horizontal = 8.dp, vertical = 3.dp),
    )
}

/** Scrolling row of filter chips; the selected one is filled. */
@Composable
fun <T> FilterChips(options: List<T>, selected: T, label: (T) -> String, onSelect: (T) -> Unit) {
    val h = LocalHc.current
    LazyRow(contentPadding = PaddingValues(horizontal = 20.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        items(options, key = { label(it) }) { o ->
            val on = o == selected
            Box(
                Modifier.height(44.dp).clip(RoundedCornerShape(50))
                    .background(if (on) h.chipOn else h.card)
                    .border(1.dp, if (on) h.chipOn else h.border, RoundedCornerShape(50))
                    .clickable { onSelect(o) }.padding(horizontal = 18.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(label(o), color = if (on) h.onChipOn else h.text,
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = if (on) FontWeight.Bold else FontWeight.Medium))
            }
        }
    }
}

/** iOS-style segmented control on a grey track ("Mine · Team · Done", "System · Light · Dark"). */
@Composable
fun <T> Segmented(options: List<T>, selected: T, label: (T) -> String, onSelect: (T) -> Unit, modifier: Modifier = Modifier,
                  fill: Boolean = false, leading: (@Composable (T) -> Unit)? = null) {
    val h = LocalHc.current
    Row(modifier.clip(RoundedCornerShape(16.dp)).background(h.border).padding(4.dp), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        options.forEach { o ->
            val on = o == selected
            Row(
                (if (fill) Modifier.weight(1f) else Modifier).heightIn(min = 40.dp).clip(RoundedCornerShape(12.dp))
                    .background(if (on) h.segOn else Color.Transparent).clickable { onSelect(o) }.padding(horizontal = 14.dp),
                horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically,
            ) {
                leading?.invoke(o)
                Text(label(o), color = if (on) h.text else h.text2, maxLines = 1,
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = if (on) FontWeight.Bold else FontWeight.Medium))
            }
        }
    }
}

/** Red filled action ("Approve", "Accept"). */
@Composable
fun RedButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, @DrawableRes icon: Int? = null, enabled: Boolean = true,
              height: Dp = 52.dp) {
    val h = LocalHc.current
    ActionButton(text, onClick, modifier, h.red.copy(alpha = if (enabled) 1f else 0.5f), h.onRed, null, icon, enabled, height)
}

/** Grey action ("Reject"). */
@Composable
fun GreyButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, @DrawableRes icon: Int? = null, enabled: Boolean = true,
               height: Dp = 52.dp) {
    val h = LocalHc.current
    ActionButton(text, onClick, modifier, h.subtle, h.text, null, icon, enabled, height)
}

/** White, bordered action ("New date", "Call supplier", "Transcript"). */
@Composable
fun OutlineButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, @DrawableRes icon: Int? = null, enabled: Boolean = true,
                  height: Dp = 52.dp) {
    val h = LocalHc.current
    ActionButton(text, onClick, modifier, h.card, h.text, h.border, icon, enabled, height)
}

@Composable
private fun ActionButton(text: String, onClick: () -> Unit, modifier: Modifier, bg: Color, fg: Color, border: Color?,
                         @DrawableRes icon: Int?, enabled: Boolean, height: Dp) {
    val shape = RoundedCornerShape(16.dp)
    Row(
        modifier.height(height).clip(shape).background(bg)
            .then(if (border != null) Modifier.border(1.dp, border, shape) else Modifier)
            .clickable(enabled = enabled, onClick = onClick).padding(horizontal = 10.dp),
        horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) { Icon(painterResource(icon), null, tint = fg, modifier = Modifier.size(20.dp)); Spacer(Modifier.width(8.dp)) }
        Text(text, color = fg, maxLines = 1, overflow = TextOverflow.Ellipsis, softWrap = false,
            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Bold, fontSize = 16.sp))
    }
}

/** Red switch, as in "Notify me" and "Call recordings". */
@Composable
fun HcSwitch(checked: Boolean, onCheckedChange: (Boolean) -> Unit) {
    val h = LocalHc.current
    Switch(
        checked = checked, onCheckedChange = onCheckedChange,
        colors = SwitchDefaults.colors(
            checkedThumbColor = Color.White, checkedTrackColor = h.red, checkedBorderColor = h.red,
            uncheckedThumbColor = Color.White, uncheckedTrackColor = h.off, uncheckedBorderColor = h.off,
        ),
    )
}

/** Section title ("Needs your approval", "Recent", "Items"). */
@Composable
fun SectionTitle(text: String, modifier: Modifier = Modifier, trailing: (@Composable () -> Unit)? = null) {
    val h = LocalHc.current
    Row(modifier.fillMaxWidth().padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text, style = MaterialTheme.typography.headlineSmall, color = h.text, modifier = Modifier.weight(1f))
        trailing?.invoke()
    }
}

/** Small stat card: big number over a label, optionally tinted ("2 Slipped" in red). */
@Composable
fun StatCard(value: String, label: String, modifier: Modifier = Modifier, tone: Tone? = null, dot: Color? = null) {
    val h = LocalHc.current
    val (bg, border, fg) = when (tone) {
        Tone.RED -> Triple(h.redTint2, h.redBorder, h.redText)
        else -> Triple(h.card, h.border, h.text)
    }
    HcCard(modifier, color = bg, borderColor = border, radius = 20.dp) {
        Column(Modifier.padding(horizontal = 16.dp, vertical = 14.dp)) {
            Text(value, color = fg, style = MaterialTheme.typography.headlineMedium.copy(fontSize = 30.sp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (dot != null) { Box(Modifier.size(8.dp).clip(CircleShape).background(dot)); Spacer(Modifier.width(6.dp)) }
                Text(label, color = if (tone == Tone.RED) h.redText else h.muted, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

/** A row inside a settings card: title, subtitle, trailing control. */
@Composable
fun HcRow(
    title: String,
    subtitle: String? = null,
    onClick: (() -> Unit)? = null,
    subtitleColor: Color? = null,
    trailing: (@Composable () -> Unit)? = null,
) {
    val h = LocalHc.current
    Row(
        Modifier.fillMaxWidth().then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(horizontal = 18.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, color = h.text, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold))
            if (subtitle != null) Text(subtitle, color = subtitleColor ?: h.muted, style = MaterialTheme.typography.bodyMedium)
        }
        if (trailing != null) { Spacer(Modifier.width(12.dp)); trailing() }
        else if (onClick != null) Icon(painterResource(R.drawable.hc_chevron_right), null, tint = h.faint, modifier = Modifier.size(20.dp))
    }
}

@Composable
fun HcDivider(inset: Dp = 18.dp) {
    val h = LocalHc.current
    Box(Modifier.fillMaxWidth().padding(horizontal = inset).height(1.dp).background(h.subtle))
}

/** What a page shows while its data can't be shown: loading, not built yet on H-Connect, or an error. */
@Composable
fun PageState(state: LoadState, what: String, onRetry: () -> Unit) {
    val h = LocalHc.current
    Column(Modifier.fillMaxWidth().padding(horizontal = 32.dp, vertical = 40.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        when (state) {
            LoadState.Loading -> CircularProgressIndicator(color = h.red, strokeWidth = 3.dp, modifier = Modifier.size(32.dp))
            LoadState.NotAvailable -> {
                Text("Coming from H-Connect", style = MaterialTheme.typography.titleMedium, color = h.text, textAlign = TextAlign.Center)
                Spacer(Modifier.height(6.dp))
                Text("$what will show here as soon as H-Connect turns on this part of its mobile API.",
                    style = MaterialTheme.typography.bodyMedium, color = h.muted, textAlign = TextAlign.Center)
            }
            is LoadState.Error -> {
                Text(state.message, style = MaterialTheme.typography.bodyMedium, color = h.redText, textAlign = TextAlign.Center)
                Spacer(Modifier.height(14.dp))
                OutlineButton("Try again", onRetry, Modifier.width(160.dp), height = 44.dp)
            }
            LoadState.Empty -> Text("Nothing here right now.", style = MaterialTheme.typography.bodyLarge, color = h.muted,
                textAlign = TextAlign.Center)
            LoadState.Ready -> Unit
        }
    }
}

sealed interface LoadState {
    data object Loading : LoadState
    data object Ready : LoadState
    data object Empty : LoadState
    /** H-Connect has not built this endpoint yet (404 / 405 / 501). */
    data object NotAvailable : LoadState
    data class Error(val message: String) : LoadState
}

/** Click without the ripple, for text links inside cards. */
@Composable
internal fun Modifier.clickableNoRipple(onClick: () -> Unit): Modifier =
    clickable(interactionSource = androidx.compose.runtime.remember { androidx.compose.foundation.interaction.MutableInteractionSource() },
        indication = null, onClick = onClick)

/**
 * One line of text that shrinks until it fits its slot, so "PO Approvals" never gets cut, even with
 * the phone's larger text sizes. It is drawn only once it fits, so it never flashes clipped.
 */
@Composable
internal fun FitText(text: String, color: Color, style: androidx.compose.ui.text.TextStyle, modifier: Modifier = Modifier,
                     align: androidx.compose.ui.text.style.TextAlign = androidx.compose.ui.text.style.TextAlign.Center,
                     /** Labels in one row share this, so they all end up the same size. */
                     shared: androidx.compose.runtime.MutableFloatState? = null) {
    val own = androidx.compose.runtime.remember(text, style) { androidx.compose.runtime.mutableFloatStateOf(1f) }
    val scale = shared ?: own
    var ready by androidx.compose.runtime.remember(text, style) { androidx.compose.runtime.mutableStateOf(false) }
    Text(
        text, color = color, maxLines = 1, softWrap = false,
        textAlign = align,
        style = style.copy(fontSize = style.fontSize * scale.floatValue),
        onTextLayout = { r -> if (r.didOverflowWidth && scale.floatValue > 0.6f) scale.floatValue *= 0.92f else ready = true },
        modifier = modifier.fillMaxWidth().padding(horizontal = 2.dp)
            .drawWithContent { if (ready) drawContent() },
    )
}
