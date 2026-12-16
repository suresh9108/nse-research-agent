package nse.research.agent.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import nse.research.agent.data.LoadResult
import nse.research.agent.data.ScreenFlags
import nse.research.agent.data.SignalCard
import nse.research.agent.data.SignalsPayload

@Composable
fun SignalsScreen(
    result: LoadResult<SignalsPayload>?,
    tab: String,
    unreachable: Boolean,
    feedStale: Boolean,
    onTab: (String) -> Unit,
    onOpen: (Int) -> Unit,
) {
    val payload = result?.value
    Column(Modifier.fillMaxSize()) {
        ScreenHeader("Signals", "Engine output · you decide", trailing = payload?.asOfSession)
        ConnectionBanners(unreachable || result?.unreachable == true, feedStale, result?.fromCache == true)
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TabChip("Alert ${payload?.tabs?.alert ?: 0}", tab == "alert") { onTab("alert") }
            TabChip("Research ${payload?.tabs?.research ?: 0}", tab == "research") { onTab("research") }
            TabChip("NO TRADE ${payload?.tabs?.digest ?: 0}", tab == "digest") { onTab("digest") }
        }
        if (ScreenFlags.signalsEmpty(payload)) {
            EmptyState(
                title = "No signals in this view",
                body = payload?.message ?: "The latest strategy session has no cards for this tab. A quiet list can still mean the scan ran.",
            )
        } else {
            LazyColumn(Modifier.fillMaxSize()) {
                items(payload!!.cards, key = { it.evaluationId ?: it.hashCode() }) { card ->
                    SignalCardRow(card, stale = feedStale || ScreenFlags.cardStale(card)) {
                        card.evaluationId?.let(onOpen)
                    }
                }
                item { FooterNote(payload.footer ?: "Paper research record. The app will not place an order.") }
            }
        }
    }
}

@Composable
private fun TabChip(label: String, selected: Boolean, onClick: () -> Unit) {
    FilterChip(selected = selected, onClick = onClick, label = { Text(label, fontSize = 12.sp) })
}

@Composable
fun SignalCardRow(card: SignalCard, stale: Boolean, onClick: () -> Unit) {
    SectionCard(stale = stale, onClick = onClick) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column(Modifier.weight(1f)) {
                Text(card.symbol ?: "—", fontSize = 18.sp)
                Text(
                    "${card.exchange ?: "NSE"} · ${card.timeframe ?: "1d"} · ${card.strategyVersion ?: card.strategyId ?: ""}",
                    color = Muted,
                    fontSize = 12.sp,
                )
            }
            StatusChip(card.decision ?: card.side ?: "—", decisionColor(card.decision))
        }
        if (card.capOverflow) {
            Spacer(Modifier.height(6.dp))
            StatusChip("Cap overflow · not pushed", Amber)
        }
        if (card.silent) {
            Spacer(Modifier.height(6.dp))
            StatusChip("Silent challenger", Muted)
        }
        if (card.stop != null || card.plannedEntry != null) {
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Level("Entry", formatPrice(card.plannedEntry ?: card.entryRange?.firstOrNull()))
                Level("SL", formatPrice(card.stop))
                Level("T1", formatPrice(card.t1))
                Level("R:R", formatRr(card.rewardToRisk))
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(card.oneLineReason ?: card.reason ?: "No reason stored.", color = Muted, fontSize = 13.sp)
        Spacer(Modifier.height(6.dp))
        FreshnessBadge(card.freshnessBadge ?: card.freshnessLabel)
    }
}

@Composable
private fun Level(label: String, value: String) {
    Column {
        Text(label, color = Muted, fontSize = 11.sp)
        Text(value, fontSize = 13.sp)
    }
}
