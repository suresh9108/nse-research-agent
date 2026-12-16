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
import nse.research.agent.data.ReportPayload
import nse.research.agent.data.ScreenFlags
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull

@Composable
fun ReportScreen(
    result: LoadResult<ReportPayload>?,
    unreachable: Boolean,
    onBack: () -> Unit,
) {
    val report = result?.value
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        TextButton(onClick = onBack, modifier = Modifier.padding(horizontal = 8.dp)) { Text("← Back") }
        ScreenHeader("Daily report", report?.asOfSession?.let { "$it after NSE close" } ?: "After hours", trailing = report?.sessionStatus)
        ConnectionBanners(unreachable || result?.unreachable == true, stale = false, cached = result?.fromCache == true)
        if (report == null || ScreenFlags.reportEmpty(report)) {
            EmptyState(
                title = "No daily report yet",
                body = result?.error ?: "The host writes a scorecard after close. This screen stays empty until then.",
            )
        } else {
            Banner(report.note ?: "Daily research report. The research queue does not auto-promote a challenger.")
            SectionCard {
                Text("SESSION HEALTH", color = Muted, fontSize = 12.sp)
                Text("Status ${report.sessionStatus ?: "unknown"}")
                val incomplete = report.scorecard?.get("incomplete_reasons")
                if (incomplete != null) {
                    Text("Incomplete reasons: $incomplete", color = Amber, fontSize = 13.sp)
                }
                val operations = (report.scorecard?.get("operations_failure") as? JsonPrimitive)?.booleanOrNull
                if (operations == true) {
                    Text("Incomplete session is an operations failure, not a strategy result.", color = Amber, fontSize = 13.sp)
                }
            }
            SectionCard {
                Text("FUNNEL", color = Muted, fontSize = 12.sp)
                FunnelLine("Cash loaded", report.funnel.cashLoaded)
                FunnelLine("Broken dropped", report.funnel.brokenDropped)
                FunnelLine("Illiquid dropped", report.funnel.illiquidDropped)
                FunnelLine("Survivors", report.funnel.survivors)
                FunnelLine("Screen passers", report.funnel.screenPassers)
                FunnelLine("Full evaluations", report.funnel.fullEvaluations)
                FunnelLine("Alerts pushed", report.funnel.alertsPushed)
                FunnelLine("Evaluations logged", report.funnel.evaluationsLogged)
            }
            SectionCard {
                Text("OUTCOMES TO REVIEW", color = Muted, fontSize = 12.sp)
                if (report.outcomesToReview.isEmpty()) {
                    Text("No resolutions stored for this scorecard.", color = Muted, fontSize = 13.sp)
                } else {
                    report.outcomesToReview.forEach { (label, count) ->
                        Text("• $label · $count")
                    }
                }
            }
            SectionCard {
                Text("WHY NO TRADE", color = Muted, fontSize = 12.sp)
                if (report.whyNoTrade.isEmpty()) {
                    Text("No NO TRADE digest stored.", color = Muted, fontSize = 13.sp)
                } else {
                    report.whyNoTrade.forEach { row ->
                        Text("• ${row.reason ?: "reason"} · ${row.count}", fontSize = 13.sp)
                    }
                }
            }
            SectionCard {
                Text("RESEARCH QUEUE", color = Muted, fontSize = 12.sp)
                Text("Auto-promote: ${report.autoPromote}. Challengers stay silent.", color = Muted, fontSize = 13.sp)
                Spacer(Modifier.height(6.dp))
                if (report.researchQueue.isEmpty()) {
                    Text("Queue is empty.", color = Muted, fontSize = 13.sp)
                } else {
                    report.researchQueue.forEach { item ->
                        Text("• ${item.symbol} ${item.strategyVersion ?: item.strategyId} · ${item.reason ?: ""}", fontSize = 13.sp)
                    }
                }
            }
            paperBlock(report.scorecard)
        }
        Banner("You decide whether any idea is worth a manual order. The report does not place trades.")
        FooterNote()
    }
}

@Composable
private fun FunnelLine(label: String, value: Int) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, color = Muted, fontSize = 13.sp)
        Text("$value")
    }
}

@Composable
private fun paperBlock(scorecard: JsonObject?) {
    val paper = scorecard?.get("paper") as? JsonObject ?: return
    SectionCard {
        Text("PAPER · SCORECARD", color = Muted, fontSize = 12.sp)
        val today = (paper["pnl_today_after_costs"] as? JsonPrimitive)?.contentOrNull
        val running = (paper["pnl_running_after_costs"] as? JsonPrimitive)?.contentOrNull
        Text("Today after costs: ${today ?: "—"}")
        Text("Running after costs: ${running ?: "—"}")
        Text("Paper-only. Not live account P/L.", color = Muted, fontSize = 12.sp)
    }
}
