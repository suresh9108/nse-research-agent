package nse.research.agent.ui

import androidx.compose.foundation.Canvas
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
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import nse.research.agent.data.LoadResult
import nse.research.agent.data.PaperPayload
import nse.research.agent.data.ScreenFlags

@Composable
fun PaperScreen(
    result: LoadResult<PaperPayload>?,
    stress: Boolean,
    unreachable: Boolean,
    onStress: (Boolean) -> Unit,
) {
    val paper = result?.value
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        ScreenHeader("Paper book", "Simulated fills · costs assumed", trailing = "PAPER ONLY")
        ConnectionBanners(unreachable || result?.unreachable == true, stale = false, cached = result?.fromCache == true)
        Banner(paper?.note ?: "Paper P/L after costs. This is not live account P/L.", Amber)
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = !stress, onClick = { onStress(false) }, label = { Text("1× slippage") })
            FilterChip(selected = stress, onClick = { onStress(true) }, label = { Text("2× slippage") })
        }
        if (paper == null || ScreenFlags.paperEmpty(paper)) {
            EmptyState(
                title = "No paper trades yet",
                body = result?.error ?: "Paper metrics appear after the ledger records fills. This is not a live account.",
            )
        } else {
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) { MetricTile("Closed trades", "${paper.tradeCount}") }
                Column(Modifier.weight(1f)) {
                    val winRate = if (paper.tradeCount == 0) "—" else "${(paper.winCount * 100) / paper.tradeCount}%"
                    MetricTile("Win rate", winRate)
                }
            }
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) {
                    MetricTile("Paper P/L", formatPnl(paper.pnlAfterCosts), if (paper.pnlAfterCosts >= 0) Green else Red)
                }
                Column(Modifier.weight(1f)) { MetricTile("Max drawdown", formatPnl(paper.maxDrawdown), Red) }
            }
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) { MetricTile("Wins", "${paper.winCount}") }
                Column(Modifier.weight(1f)) { MetricTile("Losses", "${paper.lossCount}") }
            }
            SectionCard {
                Text("PAPER EQUITY AFTER COSTS · ${paper.stressSlippage ?: "1x"}", color = Muted, fontSize = 12.sp)
                Spacer(Modifier.height(8.dp))
                EquityChart(paper)
            }
            SectionCard {
                Text("IDEAS", color = Muted, fontSize = 12.sp)
                paper.ideas.forEach { idea ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${idea.symbol} · ${idea.strategyId} · ${idea.outcome ?: idea.status}")
                        Text(formatPnl(idea.pnlAfterCosts), color = if ((idea.pnlAfterCosts ?: 0.0) >= 0) Green else Red)
                    }
                }
            }
        }
        FooterNote("Paper-only. Not live results. This app will not place an order.")
    }
}

@Composable
private fun EquityChart(paper: PaperPayload) {
    val points = paper.curve
    if (points.isEmpty()) {
        Text("No closed-trade curve yet.", color = Muted, fontSize = 13.sp)
        return
    }
    val min = points.minOf { it.equity }
    val max = points.maxOf { it.equity }
    val span = (max - min).takeIf { it != 0.0 } ?: 1.0
    Canvas(Modifier.fillMaxWidth().height(140.dp)) {
        val path = Path()
        points.forEachIndexed { index, point ->
            val x = if (points.size == 1) size.width / 2f else size.width * index / (points.size - 1).toFloat()
            val y = size.height - (((point.equity - min) / span).toFloat() * size.height)
            if (index == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        drawPath(path, Accent, style = Stroke(width = 4f))
        points.forEachIndexed { index, point ->
            val x = if (points.size == 1) size.width / 2f else size.width * index / (points.size - 1).toFloat()
            val y = size.height - (((point.equity - min) / span).toFloat() * size.height)
            drawCircle(if (point.pnlAfterCosts >= 0) Green else Red, radius = 6f, center = Offset(x, y))
        }
    }
}
