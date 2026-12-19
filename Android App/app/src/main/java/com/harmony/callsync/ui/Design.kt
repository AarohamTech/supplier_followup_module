package com.harmony.callsync.ui

import androidx.annotation.DrawableRes
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** The app's card: white, very rounded, with a soft shadow. */
@Composable
fun SoftCard(
    modifier: Modifier = Modifier,
    color: Color = MaterialTheme.colorScheme.surface,
    radius: Dp = 28.dp,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val shape = RoundedCornerShape(radius)
    val p = LocalPastels.current
    Column(
        modifier
            // Light: soft shadow. Dark: shadows don't show, so a hairline border separates the card.
            .then(
                if (p.dark) Modifier.border(1.dp, if (color == MaterialTheme.colorScheme.surface) p.cardBorder else Color.Transparent, shape)
                else Modifier.shadow(6.dp, shape, ambientColor = Color(0x14000000), spotColor = Color(0x14000000))
            )
            .clip(shape)
            .background(color)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        content = content,
    )
}

/** Big circular icon button: light grey by default, near-black when [filled]. */
@Composable
fun RoundIconButton(
    @DrawableRes icon: Int? = null,
    vector: ImageVector? = null,
    contentDescription: String?,
    onClick: () -> Unit,
    filled: Boolean = false,
    size: Dp = 52.dp,
    badge: Boolean = false,
) {
    val p = LocalPastels.current
    Box(contentAlignment = Alignment.Center) {
        Box(
            Modifier.size(size).clip(CircleShape).background(if (filled) p.ink else p.chip).clickable(onClick = onClick),
            contentAlignment = Alignment.Center,
        ) {
            val tint = if (filled) p.onInk else p.ink
            when {
                icon != null -> Icon(painterResource(icon), contentDescription, tint = tint, modifier = Modifier.size(size * 0.46f))
                vector != null -> Icon(vector, contentDescription, tint = tint, modifier = Modifier.size(size * 0.46f))
            }
        }
        if (badge) {
            Box(
                Modifier.align(Alignment.TopEnd).padding(top = size * 0.12f, end = size * 0.14f)
                    .size(9.dp).clip(CircleShape).background(p.ink)
            )
        }
    }
}

/** Small pastel pill: "Supplier", "Low", "Ongoing". */
@Composable
fun Tag(text: String, bg: Color, fg: Color, modifier: Modifier = Modifier) {
    Text(
        text,
        style = MaterialTheme.typography.labelMedium,
        color = fg,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        modifier = modifier.clip(RoundedCornerShape(50)).background(bg).padding(horizontal = 12.dp, vertical = 5.dp),
    )
}

/** Filter pill with a count badge: black when selected, outlined otherwise. */
@Composable
fun CountPill(label: String, count: Int, selected: Boolean, onClick: () -> Unit) {
    val p = LocalPastels.current
    Row(
        Modifier
            .height(46.dp)
            .clip(RoundedCornerShape(50))
            .background(if (selected) p.ink else MaterialTheme.colorScheme.surface)
            .border(1.5.dp, if (selected) p.ink else p.ink.copy(alpha = if (p.dark) 0.35f else 0.85f), RoundedCornerShape(50))
            .clickable(onClick = onClick)
            .padding(start = 18.dp, end = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = MaterialTheme.typography.titleSmall, color = if (selected) p.onInk else p.ink)
        Spacer(Modifier.width(10.dp))
        Box(
            Modifier.size(32.dp).clip(CircleShape).background(if (selected) p.mint else p.ink),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                if (count > 99) "99+" else "$count",
                style = MaterialTheme.typography.labelMedium.copy(fontSize = if (count > 99) 10.sp else 13.sp),
                color = if (selected) p.onMint else p.onInk,
            )
        }
    }
}

/** Thick dashed progress, like "▬ ▬ ▬ ▬ ▭ ▭" with [segments] pieces. */
@Composable
fun SegmentedProgress(fraction: Float, modifier: Modifier = Modifier, segments: Int = 6) {
    val p = LocalPastels.current
    val filled = (fraction.coerceIn(0f, 1f) * segments)
    Row(modifier, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        repeat(segments) { i ->
            val part = (filled - i).coerceIn(0f, 1f)
            Box(Modifier.weight(1f).height(8.dp).clip(RoundedCornerShape(50)).background(p.chip)) {
                if (part > 0f) Box(Modifier.fillMaxWidth(part).height(8.dp).clip(RoundedCornerShape(50)).background(p.ink))
            }
        }
    }
}

/** Round avatar with initials, in a pastel picked from the name. */
@Composable
fun InitialsAvatar(name: String, size: Dp = 40.dp, ring: Boolean = false) {
    val p = LocalPastels.current
    val palette = listOf(p.pink to p.onPink, p.cream to p.onCream, p.sage to p.onSage, p.lavender to p.onLavender,
        p.sky to p.onSky, p.mint to p.onMint)
    val (bg, fg) = palette[(name.hashCode() and 0x7fffffff) % palette.size]
    Box(
        Modifier.size(size).clip(CircleShape)
            .then(if (ring) Modifier.border(2.dp, MaterialTheme.colorScheme.surface, CircleShape) else Modifier)
            .background(bg),
        contentAlignment = Alignment.Center,
    ) {
        Text(initials(name), color = fg, style = MaterialTheme.typography.labelLarge.copy(fontSize = (size.value * 0.36f).sp))
    }
}

fun initials(name: String): String =
    name.split(' ', '.', '_').filter { it.isNotBlank() }.take(2).joinToString("") { it.first().uppercase() }.ifBlank { "?" }

/** Half-circle gauge ("90% Done"): track, then the done part in a pastel sweep. */
@Composable
fun HalfGauge(fraction: Float, modifier: Modifier = Modifier, label: String = "Done") {
    val p = LocalPastels.current
    val f = fraction.coerceIn(0f, 1f)
    Box(modifier, contentAlignment = Alignment.BottomCenter) {
        Canvas(Modifier.fillMaxWidth().height(130.dp)) {
            val stroke = 22.dp.toPx()
            val d = minOf(size.width, size.height * 2) - stroke
            val topLeft = Offset((size.width - d) / 2, stroke / 2)
            val arc = Size(d, d)
            drawArc(p.chip, 180f, 180f, false, topLeft, arc, style = Stroke(stroke, cap = StrokeCap.Round))
            if (f > 0f) {
                // done: sage -> lavender, like the reference's green-to-violet arc. On dark the deep pastels
                // would vanish into the track, so the bright "on" shades are used instead.
                val first = if (p.dark) p.onSage else p.sage
                val second = if (p.dark) p.onLavender else p.lavender
                drawArc(first, 180f, 180f * f * 0.45f, false, topLeft, arc, style = Stroke(stroke, cap = StrokeCap.Round))
                drawArc(second, 180f + 180f * f * 0.40f, 180f * f * 0.60f, false, topLeft, arc,
                    style = Stroke(stroke, cap = StrokeCap.Round))
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.padding(bottom = 4.dp)) {
            Text("${(f * 100).toInt()}%", style = MaterialTheme.typography.headlineLarge)
            Text(label, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** Screen title in the app's style: big bold title, optional subtitle, round actions on the right. */
@Composable
fun ScreenHeader(
    title: String,
    subtitle: String? = null,
    modifier: Modifier = Modifier,
    leading: (@Composable () -> Unit)? = null,
    actions: @Composable RowScope.() -> Unit = {},
) {
    Row(
        modifier.fillMaxWidth().windowInsetsPadding(WindowInsets.statusBars).padding(start = 20.dp, end = 16.dp, top = 14.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (leading != null) { leading(); Spacer(Modifier.width(14.dp)) }
        Column(Modifier.weight(1f)) {
            if (subtitle != null) {
                Text(subtitle, style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Text(title, style = MaterialTheme.typography.headlineMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically, content = actions)
    }
}

/** Pastel colours for an H-Connect task source / priority / status. */
@Composable
fun sourceTag(source: String?): Pair<Color, Color> {
    val p = LocalPastels.current
    return when (source?.uppercase()) {
        "CUSTOMER" -> p.mint to p.onMint
        "INTERNAL" -> p.cream to p.onCream
        "ESCALATION" -> p.pink to p.onPink
        "CALL" -> p.sky to p.onSky
        else -> p.lavender to p.onLavender   // SUPPLIER (default)
    }
}

@Composable
fun priorityTag(priority: String?): Pair<Color, Color> {
    val p = LocalPastels.current
    return when (priority?.uppercase()) {
        "HIGH" -> p.pink to p.onPink
        "MEDIUM" -> p.cream to p.onCream
        else -> p.mint to p.onMint
    }
}

@Composable
fun statusTag(status: String): Pair<Color, Color> {
    val p = LocalPastels.current
    return when (status.uppercase()) {
        "DONE" -> p.sage to p.onSage
        "IN_PROGRESS" -> p.lavender to p.onLavender
        "BLOCKED", "ON_HOLD" -> p.pink to p.onPink
        else -> p.sky to p.onSky
    }
}

/** Thin wrapper so Surfaces with the card look can also be used where a Surface is expected. */
@Composable
fun SoftSurface(modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.surface, content: @Composable () -> Unit) {
    Surface(modifier, shape = RoundedCornerShape(28.dp), color = color, shadowElevation = 2.dp, content = content)
}
