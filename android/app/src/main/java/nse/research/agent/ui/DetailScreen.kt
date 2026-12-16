package nse.research.agent.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import nse.research.agent.data.LoadResult
import nse.research.agent.data.ScreenFlags
import nse.research.agent.data.SignalCard
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

@Composable
fun DetailScreen(
    result: LoadResult<SignalCard>?,
    unreachable: Boolean,
    onBack: () -> Unit,
) {
    val card = result?.value
    val stale = card?.let { ScreenFlags.cardStale(it) } == true
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        TextButton(onClick = onBack, modifier = Modifier.padding(horizontal = 8.dp)) { Text("← Signals") }
        if (card == null) {
            EmptyState("Signal not available", result?.error ?: "This evaluation is not in cache.")
            return
        }
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(Modifier.weight(1f)) {
                Text(card.symbol ?: "—", fontSize = 26.sp)
                Text("${card.exchange ?: "NSE"} · paper payload", color = Muted, fontSize = 13.sp)
            }
            StatusChip(card.decision ?: "—", decisionColor(card.decision))
        }
        ConnectionBanners(unreachable || result?.unreachable == true, stale, result?.fromCache == true)
        SectionCard(stale = stale) {
            DetailLine("Last closed", formatPrice(card.lastClosedPrice ?: card.currentOrLastClosedPrice))
            DetailLine("Entry range", card.entryRange?.joinToString(" – ") { formatPrice(it) } ?: "—")
            DetailLine("Stop loss", formatPrice(card.stop))
            DetailLine("Target 1", formatPrice(card.t1))
            DetailLine("Risk : reward", formatRr(card.rewardToRisk))
            DetailLine("Timeframe", card.timeframe ?: "1d")
            DetailLine("Strategy", card.strategyVersion ?: card.strategyId ?: "—")
            DetailLine("Side", card.side ?: "—")
        }
        SectionCard(stale = stale) {
            Text("REASON", color = Muted, fontSize = 12.sp)
            Text(card.reason ?: "—")
            Spacer(Modifier.height(10.dp))
            Text("INVALIDATION", color = Muted, fontSize = 12.sp)
            Text(card.invalidation ?: card.invalidationBeforeFill ?: card.invalidationAfterFill ?: "—")
            Spacer(Modifier.height(10.dp))
            Text("EXPIRY", color = Muted, fontSize = 12.sp)
            Text("Signal ${card.signalExpiry ?: "—"} · paper time stop ${card.paperTimeStop ?: "—"}")
            Spacer(Modifier.height(10.dp))
            Text("DATA TIMESTAMP", color = Muted, fontSize = 12.sp)
            Text("${formatStamp(card.dataTimestamp)} · ${card.source ?: "stored"}")
            Spacer(Modifier.height(6.dp))
            FreshnessBadge(card.freshnessBadge ?: card.freshnessLabel)
            Spacer(Modifier.height(10.dp))
            Text("QUALITY SCORE", color = Muted, fontSize = 12.sp)
            Text("${card.qualityScore ?: "—"} · ${card.qualityNote ?: "Not a win probability."}")
            card.qualityChecklist.forEach { item ->
                val mark = if (item.passed) "passed" else "failed"
                Text("• ${item.name ?: "condition"} · $mark${detailSuffix(item.detail)}", color = Muted, fontSize = 13.sp)
            }
        }
        Banner("Trade yourself in Angel One or Zerodha if you agree. This screen has no order control.")
        FooterNote(card.footer ?: "Paper research record. The app will not place an order.")
    }
}

@Composable
private fun DetailLine(label: String, value: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, color = Muted, fontSize = 13.sp)
        Text(value)
    }
}

private fun detailSuffix(detail: kotlinx.serialization.json.JsonElement?): String {
    val obj = detail as? JsonObject ?: return ""
    if (obj.isEmpty()) return ""
    val bits = obj.entries.take(3).joinToString(", ") { (key, value) ->
        val shown = (value as? JsonPrimitive)?.content ?: value.toString()
        "$key $shown"
    }
    return " · $bits"
}
