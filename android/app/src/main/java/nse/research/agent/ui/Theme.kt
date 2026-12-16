package nse.research.agent.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Bg = Color(0xFF0B1220)
val CardBg = Color(0xFF151C2C)
val Accent = Color(0xFF2DD4BF)
val Green = Color(0xFF34D399)
val Red = Color(0xFFF87171)
val Amber = Color(0xFFFBBF24)
val Muted = Color(0xFF94A3B8)
val Line = Color(0xFF243044)

private val Scheme = darkColorScheme(
    primary = Accent,
    onPrimary = Color(0xFF042F2E),
    background = Bg,
    surface = CardBg,
    onBackground = Color(0xFFE5E7EB),
    onSurface = Color(0xFFE5E7EB),
    secondary = Amber,
    error = Red,
)

@Composable
fun NseTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = Scheme, content = content)
}
