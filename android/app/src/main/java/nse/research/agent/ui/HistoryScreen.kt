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
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import nse.research.agent.data.HistoryIdea
import nse.research.agent.data.HistoryPayload
import nse.research.agent.data.LoadResult
import nse.research.agent.data.ScreenFlags

@Composable
fun HistoryScreen(
    result: LoadResult<HistoryPayload>?,
    filter: String,
    version: String?,
    unreachable: Boolean,
    onFilter: (String) -> Unit,
    onVersion: (String?) -> Unit,
    onOpenReport: () -> Unit,
) {
    val payload = result?.value
    val versions = payload?.ideas?.mapNotNull { it.strategyVersion }?.distinct().orEmpty()
    val rows = payload?.ideas.orEmpty().filter { idea ->
        when (filter) {
            "loser" -> idea.outcome == "HIT_SL"
            "expired" -> idea.outcome == "EXPIRED"
            "hit" -> idea.outcome == "HIT_T1"
            else -> true
        }
    }
    Column(Modifier.fillMaxSize()) {
        ScreenHeader("History", "All outcomes kept · paper only", trailing = payload?.label)
        ConnectionBanners(unreachable || result?.unreachable == true, stale = false, cached = result?.fromCache == true)
        Banner("Losers and expiries stay visible. Dropping a stop-out is forbidden.", Muted)
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = filter == "all", onClick = { onFilter("all") }, label = { Text("All") })
            FilterChip(selected = filter == "hit", onClick = { onFilter("hit") }, label = { Text("Hit T1") })
            FilterChip(selected = filter == "loser", onClick = { onFilter("loser") }, label = { Text("Loser") })
            FilterChip(selected = filter == "expired", onClick = { onFilter("expired") }, label = { Text("Expired") })
        }
        Row(Modifier.padding(horizontal = 16.dp, vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = version == null, onClick = { onVersion(null) }, label = { Text("Any version") })
            versions.forEach { item ->
                FilterChip(selected = version == item, onClick = { onVersion(item) }, label = { Text(item) })
            }
        }
        if (payload != null) {
            Text(
                "Losers ${payload.loserCount} · expired ${payload.expiredCount} · losers visible ${payload.losersVisible}",
                color = Muted,
                fontSize = 12.sp,
                modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp),
            )
        }
        if (ScreenFlags.historyEmpty(payload) || rows.isEmpty()) {
            EmptyState(
                title = if (ScreenFlags.historyEmpty(payload)) "No resolved paper ideas yet" else "No rows for this filter",
                body = "History keeps HIT_SL and EXPIRED rows when they exist. An empty list means none are stored.",
            )
        } else {
            LazyColumn(Modifier.weight(1f)) {
                items(rows, key = { it.ideaId ?: it.hashCode() }) { idea ->
                    HistoryRow(idea)
                }
                item {
                    TextButton(onClick = onOpenReport, modifier = Modifier.padding(horizontal = 8.dp)) {
                        Text("Daily report")
                    }
                    FooterNote()
                }
            }
        }
    }
}

@Composable
private fun HistoryRow(idea: HistoryIdea) {
    SectionCard {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column(Modifier.weight(1f)) {
                Text("${idea.symbol ?: "—"} · ${idea.strategyId ?: ""}", fontSize = 16.sp)
                Text(
                    "${idea.strategyVersion ?: ""} · signal ${idea.signalSession ?: "—"} · exit ${idea.exitSession ?: "—"}",
                    color = Muted,
                    fontSize = 12.sp,
                )
            }
            StatusChip(idea.outcome ?: idea.status ?: "—", decisionColor(null, idea.outcome))
        }
        Spacer(Modifier.height(6.dp))
        Text(
            "Paper P/L ${formatPnl(idea.pnlAfterCosts)} · R ${idea.rMultiple?.let { String.format("%.2f", it) } ?: "—"}",
            color = Muted,
            fontSize = 13.sp,
        )
        if (idea.outcome == "HIT_SL") {
            Text("Loser recorded — not hidden.", color = Red, fontSize = 12.sp)
        }
        if (idea.outcome == "EXPIRED") {
            Text("Expired paper idea. Kept for review.", color = Amber, fontSize = 12.sp)
        }
    }
}
