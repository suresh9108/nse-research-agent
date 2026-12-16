package nse.research.agent.data

object ScreenFlags {
    fun homeEmpty(home: HomePayload?): Boolean {
        if (home == null) return true
        return home.incompleteUniverse || home.funnel.cashLoaded == 0
    }

    fun homeStale(home: HomePayload?): Boolean {
        if (home == null) return false
        return home.feed.stale || home.feed.freshnessLabel.equals("stale", ignoreCase = true)
    }

    fun cardStale(card: SignalCard): Boolean {
        val label = card.freshnessBadge ?: card.freshnessLabel
        return label.equals("stale", ignoreCase = true)
    }

    fun signalsEmpty(payload: SignalsPayload?): Boolean {
        return payload == null || payload.cards.isEmpty()
    }

    fun historyEmpty(payload: HistoryPayload?): Boolean {
        return payload == null || payload.ideas.isEmpty()
    }

    fun historyHasLosers(payload: HistoryPayload?): Boolean {
        if (payload == null) return false
        return payload.loserCount > 0 || payload.ideas.any { it.outcome == "HIT_SL" }
    }

    fun historyHasExpired(payload: HistoryPayload?): Boolean {
        if (payload == null) return false
        return payload.expiredCount > 0 || payload.ideas.any { it.outcome == "EXPIRED" }
    }

    fun paperEmpty(payload: PaperPayload?): Boolean {
        return payload == null || (payload.tradeCount == 0 && payload.ideas.isEmpty())
    }

    fun reportEmpty(payload: ReportPayload?): Boolean {
        return payload == null || (payload.scorecard == null && payload.asOfSession.isNullOrBlank())
    }

    fun freshnessCaption(label: String?): String = when (label?.lowercase()) {
        "live" -> "Live"
        "closed_bar" -> "Closed bar"
        "delayed_rest" -> "Delayed / REST"
        "stale" -> "Stale"
        "simulated" -> "Simulated"
        "unreachable" -> "Unreachable"
        else -> label ?: "Unknown"
    }
}
