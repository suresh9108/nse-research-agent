package nse.research.agent.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import nse.research.agent.data.ScreenFlags

@Composable
fun ScreenHeader(title: String, subtitle: String? = null, trailing: String? = null) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(title, fontSize = 24.sp, fontWeight = FontWeight.SemiBold)
            if (!subtitle.isNullOrBlank()) {
                Text(subtitle, color = Muted, fontSize = 13.sp)
            }
        }
        if (!trailing.isNullOrBlank()) {
            StatusChip(trailing, Accent)
        }
    }
}

@Composable
fun Banner(text: String, color: Color = Accent) {
    Text(
        text = text,
        color = color,
        fontSize = 13.sp,
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp)
            .background(color.copy(alpha = 0.12f), RoundedCornerShape(12.dp))
            .padding(12.dp),
    )
}

@Composable
fun StatusChip(text: String, color: Color) {
    Text(
        text = text,
        color = color,
        fontSize = 11.sp,
        fontWeight = FontWeight.SemiBold,
        modifier = Modifier
            .background(color.copy(alpha = 0.16f), RoundedCornerShape(999.dp))
            .padding(horizontal = 10.dp, vertical = 4.dp),
    )
}

@Composable
fun SectionCard(
    modifier: Modifier = Modifier,
    stale: Boolean = false,
    onClick: (() -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 6.dp)
            .alpha(if (stale) 0.55f else 1f)
            .background(CardBg, RoundedCornerShape(16.dp))
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(14.dp),
    ) {
        content()
    }
}

@Composable
fun MetricTile(label: String, value: String, valueColor: Color = MaterialTheme.colorScheme.onSurface) {
    Column(
        modifier = Modifier
            .background(CardBg, RoundedCornerShape(14.dp))
            .padding(12.dp),
    ) {
        Text(label, color = Muted, fontSize = 12.sp)
        Spacer(Modifier.height(4.dp))
        Text(value, color = valueColor, fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
    }
}

@Composable
fun EmptyState(title: String, body: String) {
    SectionCard {
        Text(title, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(6.dp))
        Text(body, color = Muted, fontSize = 13.sp)
    }
}

@Composable
fun ConnectionBanners(unreachable: Boolean, stale: Boolean, cached: Boolean) {
    if (unreachable) {
        Banner("Agent unreachable. Showing last cached state. Prices are not live.", Amber)
    } else if (cached) {
        Banner("Showing cached state from the last successful read.", Muted)
    }
    if (stale) {
        Banner("Feed is stale. Cards are grey. No live-looking alert.", Amber)
    }
}

@Composable
fun FreshnessBadge(label: String?) {
    val caption = ScreenFlags.freshnessCaption(label)
    val color = when (label?.lowercase()) {
        "live" -> Green
        "stale" -> Amber
        "delayed_rest", "simulated" -> Muted
        else -> Accent
    }
    StatusChip(caption, color)
}

@Composable
fun FooterNote(text: String = "Paper research record. The app will not place an order.") {
    Text(
        text = text,
        color = Muted,
        fontSize = 12.sp,
        modifier = Modifier.padding(16.dp),
    )
}

fun decisionColor(decision: String?, outcome: String? = null): Color = when {
    outcome == "HIT_T1" -> Green
    outcome == "HIT_SL" -> Red
    outcome == "EXPIRED" || outcome == "UNSCORED_DATA" -> Amber
    decision == "BUY" -> Green
    decision == "HOLD" -> Amber
    decision == "NO_TRADE" || decision == "SCREEN_FAIL" -> Muted
    else -> Accent
}
