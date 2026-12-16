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
import nse.research.agent.data.HomePayload
import nse.research.agent.data.LoadResult
import nse.research.agent.data.ScreenFlags

@Composable
fun HomeScreen(
    result: LoadResult<HomePayload>?,
    unreachable: Boolean,
    onOpenReport: () -> Unit,
    onRefresh: () -> Unit,
) {
    val home = result?.value
    val stale = ScreenFlags.homeStale(home)
    Column(
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
    ) {
        ScreenHeader(
            title = "NSE Research",
            subtitle = "Private dashboard · alert only",
            trailing = home?.marketSession?.uppercase() ?: "—",
        )
        Banner(home?.banner ?: "Laptop analyzes. Phone alerts. You trade manually. This app never places orders.")
        ConnectionBanners(unreachable = unreachable || result?.unreachable == true, stale = stale, cached = result?.fromCache == true)
        if (home?.incompleteUniverse == true || ScreenFlags.homeEmpty(home) && home != null) {
            Banner(home.bootstrapNote ?: "Universe load is incomplete. Home does not claim that all NSE names are live.", Amber)
        }
        if (home == null) {
            EmptyState(
                title = "No home snapshot yet",
                body = result?.error ?: "Pair the phone and refresh. Cached cards appear here after the first successful read.",
            )
        } else {
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) { MetricTile("Market session", home.marketSession ?: "—", Green) }
                Column(Modifier.weight(1f)) {
                    MetricTile(
                        "Feed status",
                        ScreenFlags.freshnessCaption(home.feed.freshnessLabel),
                        if (stale) Amber else Accent,
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) { MetricTile("Last update", formatStamp(home.lastUpdate)) }
                Column(Modifier.weight(1f)) { MetricTile("Host", home.hostName ?: "—") }
            }
            SectionCard(stale = stale) {
                Text("AGENT HEALTH", color = Muted, fontSize = 12.sp)
                Text(home.engineHealth ?: "unknown", color = Green, fontSize = 20.sp)
                Text("Host ${home.hostName ?: "—"} · feed ${home.feedStatus ?: "unknown"}", color = Muted, fontSize = 13.sp)
                Text("Last tick ${formatStamp(home.feed.lastTickAt)}", color = Muted, fontSize = 13.sp)
            }
            SectionCard {
                Text("UNIVERSE FUNNEL", color = Muted, fontSize = 12.sp)
                Spacer(Modifier.height(8.dp))
                FunnelRow("Cash list loaded", home.funnel.cashLoaded)
                FunnelRow("Broken dropped", home.funnel.brokenDropped)
                FunnelRow("Illiquid dropped", home.funnel.illiquidDropped)
                FunnelRow("Survivors", home.funnel.survivors)
                FunnelRow("Screen passers", home.funnel.screenPassers)
                FunnelRow("Full evaluations", home.funnel.fullEvaluations)
                FunnelRow("Alerts pushed", home.funnel.alertsPushed)
                FunnelRow("Evaluations logged", home.funnel.evaluationsLogged)
                home.funnel.asOfSession?.let {
                    Text("As of session $it", color = Muted, fontSize = 12.sp)
                }
            }
            SectionCard {
                Text("TODAY · PAPER ONLY", color = Muted, fontSize = 12.sp)
                Spacer(Modifier.height(8.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Column {
                        Text("Active paper ideas", color = Muted, fontSize = 12.sp)
                        Text("${home.today.activePaperIdeas}")
                    }
                    Column {
                        Text("NO TRADE", color = Muted, fontSize = 12.sp)
                        Text("${home.today.noTradeCount}")
                    }
                    Column {
                        Text("Paper P/L", color = Muted, fontSize = 12.sp)
                        Text(formatPnl(home.today.paperPnlAfterCosts), color = if (home.today.paperPnlAfterCosts >= 0) Green else Red)
                    }
                }
            }
            Banner("Manual execution only. Open your broker app yourself. This screen has no order control.")
            Row(Modifier.padding(horizontal = 8.dp)) {
                TextButton(onClick = onOpenReport) { Text("Daily report") }
                TextButton(onClick = onRefresh) { Text("Refresh") }
            }
        }
        FooterNote(home?.footer ?: "Paper research record. The app will not place an order.")
    }
}

@Composable
private fun FunnelRow(label: String, value: Int) {
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, color = Muted, fontSize = 13.sp)
        Text("$value")
    }
}
