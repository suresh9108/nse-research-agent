package nse.research.agent

import nse.research.agent.data.AgentJson
import nse.research.agent.data.HistoryPayload
import nse.research.agent.data.HomePayload
import nse.research.agent.data.PaperPayload
import nse.research.agent.data.ReportPayload
import nse.research.agent.data.ScreenFlags
import nse.research.agent.data.SettingsPayload
import nse.research.agent.data.SignalCard
import nse.research.agent.data.SignalsPayload
import kotlinx.serialization.decodeFromString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PayloadParseTest {
    @Test
    fun homeFunnelParsesAndIsNotAWatchlistCap() {
        val home = AgentJson.decodeFromString<HomePayload>(read("home.json"))
        assertEquals(48, home.funnel.cashLoaded)
        assertEquals(42, home.funnel.survivors)
        assertEquals(41, home.funnel.screenPassers)
        assertFalse(home.incompleteUniverse)
        assertTrue(home.banner!!.contains("never places orders"))
        assertEquals("disabled", home.orders)
        assertFalse(ScreenFlags.homeEmpty(home))
    }

    @Test
    fun emptyHomeIsIncompleteUniverse() {
        val home = AgentJson.decodeFromString<HomePayload>(read("empty-home.json"))
        assertTrue(home.incompleteUniverse)
        assertTrue(ScreenFlags.homeEmpty(home))
        assertEquals(0, home.funnel.cashLoaded)
    }

    @Test
    fun staleHomeIsFlagged() {
        val home = AgentJson.decodeFromString<HomePayload>(read("stale-home.json"))
        assertTrue(ScreenFlags.homeStale(home))
        assertEquals("stale", home.feed.freshnessLabel)
    }

    @Test
    fun emptySignalsStayEmpty() {
        val signals = AgentJson.decodeFromString<SignalsPayload>(read("empty-signals.json"))
        assertTrue(ScreenFlags.signalsEmpty(signals))
        assertEquals("No strategy session stored yet.", signals.message)
    }

    @Test
    fun historyKeepsLosersAndExpiries() {
        val history = AgentJson.decodeFromString<HistoryPayload>(read("history.json"))
        assertTrue(history.losersVisible)
        assertTrue(ScreenFlags.historyHasLosers(history))
        assertTrue(ScreenFlags.historyHasExpired(history))
        assertTrue(history.ideas.any { it.symbol == "CIPLA" && it.outcome == "HIT_SL" })
        assertTrue(history.ideas.any { it.outcome == "EXPIRED" })
        assertEquals("disabled", history.orders)
    }

    @Test
    fun emptyHistoryHasNoHiddenLosers() {
        val history = AgentJson.decodeFromString<HistoryPayload>(read("empty-history.json"))
        assertTrue(ScreenFlags.historyEmpty(history))
        assertTrue(history.losersVisible)
        assertEquals(0, history.loserCount)
    }

    @Test
    fun paperIsLabeledPaperOnlyAndStressParses() {
        val paper = AgentJson.decodeFromString<PaperPayload>(read("paper.json"))
        val stress = AgentJson.decodeFromString<PaperPayload>(read("paper_stress.json"))
        assertEquals("paper-only", paper.label)
        assertEquals("1x", paper.stressSlippage)
        assertEquals("2x", stress.stressSlippage)
        assertTrue(paper.tradeCount >= 1)
        assertTrue(paper.ideas.any { it.outcome == "HIT_SL" })
        assertEquals("disabled", paper.orders)
    }

    @Test
    fun reportDoesNotAutoPromote() {
        val report = AgentJson.decodeFromString<ReportPayload>(read("report.json"))
        assertFalse(report.autoPromote)
        assertEquals("disabled", report.orders)
        assertTrue(report.whyNoTrade.isNotEmpty())
    }

    @Test
    fun emptyReportHasNoScorecard() {
        val report = AgentJson.decodeFromString<ReportPayload>(read("empty-report.json"))
        assertTrue(ScreenFlags.reportEmpty(report))
    }

    @Test
    fun settingsDisableOrdersAndHideSecrets() {
        val settings = AgentJson.decodeFromString<SettingsPayload>(read("settings.json"))
        assertEquals("disabled", settings.orderPlacement)
        assertFalse(settings.orderCredentialsStored)
        assertTrue(settings.versionsReadOnly)
        val raw = read("settings.json")
        assertFalse(raw.contains("device_secret"))
        assertFalse(raw.contains("pairing_code"))
    }

    @Test
    fun detailHasNoPlaceOrderControl() {
        val detail = AgentJson.decodeFromString<SignalCard>(read("detail.json"))
        assertFalse(detail.placeOrder)
        assertEquals("disabled", detail.orders)
        assertTrue(detail.footer!!.contains("will not place an order"))
        assertTrue(detail.qualityChecklist.isNotEmpty())
    }

    @Test
    fun buyCardCarriesFullPayloadWithoutOrders() {
        val card = AgentJson.decodeFromString<SignalCard>(read("buy-card.json"))
        assertEquals("BUY", card.side)
        assertEquals(2432.0, card.stop)
        assertFalse(card.placeOrder)
        assertEquals("No order will be placed.", card.lockScreenFooter)
    }

    @Test
    fun signalsFixtureParsesTabs() {
        val signals = AgentJson.decodeFromString<SignalsPayload>(read("signals.json"))
        assertTrue(signals.cards.isNotEmpty())
        assertEquals("disabled", signals.orders)
        assertTrue(signals.cards.all { !it.placeOrder })
    }

    private fun read(name: String): String {
        val stream = checkNotNull(javaClass.classLoader.getResourceAsStream("api/$name")) {
            "missing fixture $name"
        }
        return stream.bufferedReader().use { it.readText() }
    }
}
