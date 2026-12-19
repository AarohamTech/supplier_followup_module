package com.harmony.callsync.ui

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.harmony.callsync.R
import com.harmony.callsync.auth.Company

/**
 * Brand accent per company, matching H-Connect's login page:
 * Enterprise is blue, Hariom Tech is red.
 */
@Immutable
data class Brand(
    val accent: Color,
    /** Glow colour behind the logo on the dark sign-in banner. */
    val glow: Color,
    /** Lighter accent for text on the dark banner ("followed through."). */
    val onDarkAccent: Color,
    val lightContainer: Color,
    val onLightContainer: Color,
    val darkPrimary: Color,
    val darkOnPrimary: Color,
    val darkContainer: Color,
    val darkOnContainer: Color,
)

private val EnterpriseBrand = Brand(
    accent = Color(0xFF2563EB), glow = Color(0xFF1D6FD8), onDarkAccent = Color(0xFF6EA8FF),
    lightContainer = Color(0xFFDCE6FF), onLightContainer = Color(0xFF00174D),
    darkPrimary = Color(0xFFB4C5FF), darkOnPrimary = Color(0xFF002A78),
    darkContainer = Color(0xFF1C3D99), darkOnContainer = Color(0xFFDCE4FF),
)

private val HariomBrand = Brand(
    accent = Color(0xFFE11D2E), glow = Color(0xFFD9481C), onDarkAccent = Color(0xFFFF5262),
    lightContainer = Color(0xFFFFE0E2), onLightContainer = Color(0xFF5C0A12),
    darkPrimary = Color(0xFFFFB3B5), darkOnPrimary = Color(0xFF68000F),
    darkContainer = Color(0xFF8E1520), darkOnContainer = Color(0xFFFFDADB),
)

fun brandOf(company: Company): Brand = when (company) {
    Company.ENTERPRISE -> EnterpriseBrand
    Company.HARIOM_TECH -> HariomBrand
}

val LocalBrand = staticCompositionLocalOf { EnterpriseBrand }

private fun lightColors(brand: Brand) = lightColorScheme(
    primary = brand.accent,
    onPrimary = Color.White,
    primaryContainer = brand.lightContainer,
    onPrimaryContainer = brand.onLightContainer,
    secondaryContainer = Color(0xFFE3E7F4),
    onSecondaryContainer = Color(0xFF1A2236),
    background = Color(0xFFF3F5FA),
    onBackground = Color(0xFF181C25),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF181C25),
    surfaceVariant = Color(0xFFE8EBF3),
    onSurfaceVariant = Color(0xFF5A6273),
    outlineVariant = Color(0xFFE1E4EC),
    error = Color(0xFFC62828),
    errorContainer = Color(0xFFFDE7E7),
    onErrorContainer = Color(0xFF5F1111),
)

private fun darkColors(brand: Brand) = darkColorScheme(
    primary = brand.darkPrimary,
    onPrimary = brand.darkOnPrimary,
    primaryContainer = brand.darkContainer,
    onPrimaryContainer = brand.darkOnContainer,
    secondaryContainer = Color(0xFF2B3245),
    onSecondaryContainer = Color(0xFFDDE2F2),
    background = Color(0xFF0F121A),
    onBackground = Color(0xFFE2E5EE),
    surface = Color(0xFF181C26),
    onSurface = Color(0xFFE2E5EE),
    surfaceVariant = Color(0xFF262B38),
    onSurfaceVariant = Color(0xFFA9B0C0),
    outlineVariant = Color(0xFF2C3242),
    error = Color(0xFFFFB4AB),
    errorContainer = Color(0xFF5C1A16),
    onErrorContainer = Color(0xFFFFDAD6),
)

/** Status colours that Material's scheme doesn't provide. */
@Immutable
data class StatusColors(
    val success: Color,
    val successContainer: Color,
    val onSuccessContainer: Color,
    val warning: Color,
    val warningContainer: Color,
    val onWarningContainer: Color,
)

private val LightStatus = StatusColors(
    success = Color(0xFF1B8A4B), successContainer = Color(0xFFDDF5E5), onSuccessContainer = Color(0xFF0B3D20),
    warning = Color(0xFFB26A00), warningContainer = Color(0xFFFFEFD6), onWarningContainer = Color(0xFF4A2C00),
)
private val DarkStatus = StatusColors(
    success = Color(0xFF7BD89A), successContainer = Color(0xFF173D27), onSuccessContainer = Color(0xFFC4F2D3),
    warning = Color(0xFFFFC56B), warningContainer = Color(0xFF4A3410), onWarningContainer = Color(0xFFFFE2B8),
)

val LocalStatusColors = staticCompositionLocalOf { LightStatus }

// ---------------------------------------------------------------------------------------------
// Signed-in app look: off-white canvas, white rounded cards, near-black accent, pastel highlights.
// ---------------------------------------------------------------------------------------------

/** Plus Jakarta Sans (SIL Open Font License, see assets/licenses), one variable font file. */
@OptIn(ExperimentalTextApi::class)
val Jakarta = FontFamily(
    listOf(400, 500, 600, 700, 800).map { w ->
        Font(R.font.plus_jakarta_sans, FontWeight(w), variationSettings = FontVariation.Settings(FontVariation.weight(w)))
    }
)

/**
 * The H-Connect mobile design (Design.html / Design_imgs.pdf): light grey canvas, white cards with a
 * hairline border, near-black summary cards, red (#E11D2E) for actions, soft red / green / amber tints.
 * Exact values from the design, light and dark.
 */
@Immutable
data class Hc(
    val bg: Color, val card: Color, val nav: Color,
    val text: Color, val text2: Color, val muted: Color, val muted2: Color, val faint: Color,
    val border: Color, val borderStrong: Color, val subtle: Color,
    /** Summary cards ("Waiting on you", "Today", PO value): near-black in light, slate in dark. */
    val ink: Color, val ink2: Color,
    /** Selected segment of a segmented control. */
    val segOn: Color,
    /** Switch track when off. */
    val off: Color,
    val redText: Color, val redText2: Color, val redTint: Color, val redTint2: Color, val redBorder: Color,
    val greenTint: Color, val greenTint2: Color, val greenBorder: Color, val greenText: Color, val greenText2: Color,
    val amberTint: Color, val amberText: Color,
    /** Selected filter chip ("Pending · 6"). */
    val chipOn: Color, val onChipOn: Color,
    val dark: Boolean,
) {
    /** Primary action red, the same in both themes. */
    val red: Color get() = Color(0xFFE11D2E)
    val onRed: Color get() = Color.White
    val green: Color get() = Color(0xFF16A34A)
    /** Text on the [ink] summary cards. */
    val onInk: Color get() = Color.White
    val onInkMuted: Color get() = Color(0xFFD1D5DB)
}

private val HcLight = Hc(
    bg = Color(0xFFF7F8FA), card = Color.White, nav = Color.White,
    text = Color(0xFF111827), text2 = Color(0xFF374151), muted = Color(0xFF6B7280), muted2 = Color(0xFF4B5563),
    faint = Color(0xFF9CA3AF), border = Color(0xFFE5E7EB), borderStrong = Color(0xFFD1D5DB), subtle = Color(0xFFF3F4F6),
    ink = Color(0xFF111827), ink2 = Color(0xFF1F2937), segOn = Color.White, off = Color(0xFFD1D5DB),
    redText = Color(0xFFB91C1C), redText2 = Color(0xFF991B1B), redTint = Color(0xFFFEE2E2), redTint2 = Color(0xFFFEF2F2),
    redBorder = Color(0xFFFECACA),
    greenTint = Color(0xFFDCFCE7), greenTint2 = Color(0xFFF0FDF4), greenBorder = Color(0xFFBBF7D0),
    greenText = Color(0xFF166534), greenText2 = Color(0xFF14532D),
    amberTint = Color(0xFFFEF3C7), amberText = Color(0xFF92400E),
    chipOn = Color(0xFF111827), onChipOn = Color.White,
    dark = false,
)

private val HcDark = Hc(
    bg = Color(0xFF0D1117), card = Color(0xFF161B22), nav = Color(0xFF0A0D12),
    text = Color(0xFFE6EAF0), text2 = Color(0xFFC9D1D9), muted = Color(0xFF9BA3AE), muted2 = Color(0xFFA8B0BA),
    faint = Color(0xFF6E7681), border = Color(0xFF262C36), borderStrong = Color(0xFF3A424E), subtle = Color(0xFF21262D),
    ink = Color(0xFF262D38), ink2 = Color(0xFF1A1F27), segOn = Color(0xFF3A424E), off = Color(0xFF3A424E),
    redText = Color(0xFFF87171), redText2 = Color(0xFFFCA5A5), redTint = Color(0xFF3A1A20), redTint2 = Color(0xFF2A161B),
    redBorder = Color(0xFF5C1F27),
    greenTint = Color(0xFF0F2E1D), greenTint2 = Color(0xFF0E241A), greenBorder = Color(0xFF1F5A3A),
    greenText = Color(0xFF6EE7B7), greenText2 = Color(0xFF86EFAC),
    amberTint = Color(0xFF33270F), amberText = Color(0xFFFCD34D),
    chipOn = Color(0xFF3A424E), onChipOn = Color(0xFFE6EAF0),
    dark = true,
)

val LocalHc = staticCompositionLocalOf { HcLight }

/**
 * Older accent names, kept so every screen shares one look: each now maps onto the H-Connect palette
 * (cream = amber tint, mint / sage = green tint, pink = red tint, lavender / sky = grey).
 */
@Immutable
data class Pastels(
    val cream: Color, val onCream: Color,
    val mint: Color, val onMint: Color,
    val lavender: Color, val onLavender: Color,
    val pink: Color, val onPink: Color,
    val sky: Color, val onSky: Color,
    val sage: Color, val onSage: Color,
    /** Primary buttons, selected pills. */
    val ink: Color, val onInk: Color,
    /** Light grey round icon buttons. */
    val chip: Color,
    val dark: Boolean = false,
    val cardBorder: Color = Color.Transparent,
)

private fun pastelsOf(h: Hc) = Pastels(
    cream = h.amberTint, onCream = h.amberText,
    mint = h.greenTint, onMint = h.greenText,
    lavender = h.subtle, onLavender = h.text2,
    pink = h.redTint, onPink = h.redText,
    sky = h.subtle, onSky = h.text2,
    sage = h.greenTint, onSage = h.greenText,
    ink = h.red, onInk = Color.White,
    chip = h.subtle,
    dark = h.dark,
    cardBorder = h.border,
)

private val LightPastels = pastelsOf(HcLight)
private val DarkPastels = pastelsOf(HcDark)
val LocalPastels = staticCompositionLocalOf { LightPastels }

private val AppLight = lightColorScheme(
    primary = Color(0xFFE11D2E), onPrimary = Color.White,
    primaryContainer = HcLight.redTint, onPrimaryContainer = HcLight.redText2,
    secondaryContainer = HcLight.subtle, onSecondaryContainer = HcLight.text,
    background = HcLight.bg, onBackground = HcLight.text,
    surface = HcLight.card, onSurface = HcLight.text,
    surfaceVariant = HcLight.subtle, onSurfaceVariant = HcLight.muted,
    surfaceContainer = HcLight.card, surfaceContainerLow = HcLight.card,
    surfaceContainerHigh = HcLight.card, surfaceContainerHighest = HcLight.subtle,
    outline = HcLight.borderStrong, outlineVariant = HcLight.border,
    error = HcLight.redText, errorContainer = HcLight.redTint, onErrorContainer = HcLight.redText2,
)
private val AppDark = darkColorScheme(
    primary = Color(0xFFE11D2E), onPrimary = Color.White,
    primaryContainer = HcDark.redTint, onPrimaryContainer = HcDark.redText2,
    secondaryContainer = HcDark.subtle, onSecondaryContainer = HcDark.text,
    background = HcDark.bg, onBackground = HcDark.text,
    surface = HcDark.card, onSurface = HcDark.text,
    surfaceVariant = HcDark.subtle, onSurfaceVariant = HcDark.muted,
    surfaceContainer = HcDark.card, surfaceContainerLow = HcDark.card,
    surfaceContainerHigh = HcDark.ink2, surfaceContainerHighest = HcDark.subtle,
    outline = HcDark.borderStrong, outlineVariant = HcDark.border,
    error = HcDark.redText, errorContainer = HcDark.redTint, onErrorContainer = HcDark.redText2,
)

/** Light, dark, or follow the phone. Chosen in Profile & settings, saved in [com.harmony.callsync.AppSettings.themeMode]. */
enum class ThemeMode(val key: String, val label: String) {
    SYSTEM("system", "System"), LIGHT("light", "Light"), DARK("dark", "Dark");

    companion object {
        fun of(key: String?) = entries.firstOrNull { it.key == key } ?: SYSTEM
    }
}

/** Lets screens read and change the theme (Settings > Appearance). */
@Immutable
data class ThemeController(val mode: ThemeMode, val set: (ThemeMode) -> Unit)

val LocalThemeController = staticCompositionLocalOf { ThemeController(ThemeMode.SYSTEM) {} }

private fun jakartaTypography(): Typography {
    val b = Typography()
    fun TextStyle.j(weight: FontWeight? = null, size: Int? = null, spacing: Float? = null) = copy(
        fontFamily = Jakarta,
        fontWeight = weight ?: fontWeight,
        fontSize = size?.sp ?: fontSize,
        letterSpacing = spacing?.sp ?: letterSpacing,
    )
    return Typography(
        displayLarge = b.displayLarge.j(FontWeight.ExtraBold), displayMedium = b.displayMedium.j(FontWeight.ExtraBold),
        displaySmall = b.displaySmall.j(FontWeight.Bold),
        headlineLarge = b.headlineLarge.j(FontWeight.ExtraBold, 34, -0.5f),
        headlineMedium = b.headlineMedium.j(FontWeight.Bold, 32, -0.6f),
        headlineSmall = b.headlineSmall.j(FontWeight.Bold, 22, -0.4f),
        titleLarge = b.titleLarge.j(FontWeight.Bold, 21, -0.2f),
        titleMedium = b.titleMedium.j(FontWeight.Bold, 17),
        titleSmall = b.titleSmall.j(FontWeight.SemiBold),
        bodyLarge = b.bodyLarge.j(), bodyMedium = b.bodyMedium.j(), bodySmall = b.bodySmall.j(),
        labelLarge = b.labelLarge.j(FontWeight.SemiBold), labelMedium = b.labelMedium.j(FontWeight.SemiBold),
        labelSmall = b.labelSmall.j(FontWeight.SemiBold),
    )
}

/**
 * [branded] = the H-Connect sign-in screens: company colours (red / blue), as on H-Connect's own page.
 * Otherwise the app's own look (see [Pastels]).
 */
@Composable
fun CallSyncTheme(
    company: Company = Company.DEFAULT,
    branded: Boolean = false,
    mode: ThemeMode = ThemeMode.SYSTEM,
    content: @Composable () -> Unit,
) {
    val dark = when (mode) {
        ThemeMode.SYSTEM -> isSystemInDarkTheme()
        ThemeMode.LIGHT -> false
        ThemeMode.DARK -> true
    }
    val brand = brandOf(company)
    val typography = remember { jakartaTypography() }

    // Status / navigation bar icons follow the app's theme, not the phone's (dark icons on light).
    // Not on the branded sign-in screens: those set light icons over their dark banner themselves.
    val view = LocalView.current
    if (!view.isInEditMode && !branded) {
        SideEffect {
            val window = (view.context as? Activity)?.window ?: return@SideEffect
            WindowCompat.getInsetsController(window, view).apply {
                isAppearanceLightStatusBars = !dark
                isAppearanceLightNavigationBars = !dark
            }
        }
    }
    androidx.compose.runtime.CompositionLocalProvider(
        LocalStatusColors provides if (dark) DarkStatus else LightStatus,
        LocalBrand provides brand,
        LocalPastels provides if (dark) DarkPastels else LightPastels,
        LocalHc provides if (dark) HcDark else HcLight,
    ) {
        MaterialTheme(
            colorScheme = when {
                branded -> if (dark) darkColors(brand) else lightColors(brand)
                else -> if (dark) AppDark else AppLight
            },
            typography = typography,
            content = content,
        )
    }
}
