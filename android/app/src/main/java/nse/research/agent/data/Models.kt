package nse.research.agent.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

@Serializable
data class HealthPayload(
    val status: String? = null,
    val service: String? = null,
    val orders: String? = null,
    @SerialName("pairing_required") val pairingRequired: Boolean = true,
    val paired: Boolean = false,
    @SerialName("fcm_configured") val fcmConfigured: Boolean = false,
    val agent: String? = null,
)

@Serializable
data class PairResponse(
    @SerialName("device_id") val deviceId: String,
    @SerialName("device_secret") val deviceSecret: String,
    @SerialName("device_name") val deviceName: String? = null,
    val paired: Boolean = false,
    val orders: String? = null,
    val note: String? = null,
)

@Serializable
data class FeedStatus(
    val status: String? = null,
    @SerialName("feed_mode") val feedMode: String? = null,
    @SerialName("subscribe_mode") val subscribeMode: String? = null,
    @SerialName("last_tick_at") val lastTickAt: String? = null,
    @SerialName("freshness_label") val freshnessLabel: String? = null,
    val stale: Boolean = false,
    @SerialName("session_date") val sessionDate: String? = null,
    @SerialName("incomplete_reasons") val incompleteReasons: List<String> = emptyList(),
)

@Serializable
data class FunnelCounts(
    @SerialName("cash_loaded") val cashLoaded: Int = 0,
    @SerialName("broken_dropped") val brokenDropped: Int = 0,
    @SerialName("illiquid_dropped") val illiquidDropped: Int = 0,
    val survivors: Int = 0,
    @SerialName("screen_passers") val screenPassers: Int = 0,
    @SerialName("screen_fail") val screenFail: Int = 0,
    @SerialName("full_evaluations") val fullEvaluations: Int = 0,
    @SerialName("alerts_pushed") val alertsPushed: Int = 0,
    @SerialName("evaluations_logged") val evaluationsLogged: Int = 0,
    @SerialName("as_of_session") val asOfSession: String? = null,
    @SerialName("incomplete_universe") val incompleteUniverse: Boolean = false,
)

@Serializable
data class TodaySnapshot(
    @SerialName("active_paper_ideas") val activePaperIdeas: Int = 0,
    @SerialName("no_trade_count") val noTradeCount: Int = 0,
    @SerialName("paper_pnl_after_costs") val paperPnlAfterCosts: Double = 0.0,
    @SerialName("paper_only") val paperOnly: Boolean = true,
)

@Serializable
data class HomePayload(
    @SerialName("market_session") val marketSession: String? = null,
    @SerialName("feed_status") val feedStatus: String? = null,
    val feed: FeedStatus = FeedStatus(),
    @SerialName("last_update") val lastUpdate: String? = null,
    @SerialName("engine_health") val engineHealth: String? = null,
    @SerialName("host_name") val hostName: String? = null,
    val funnel: FunnelCounts = FunnelCounts(),
    val today: TodaySnapshot = TodaySnapshot(),
    val banner: String? = null,
    @SerialName("incomplete_universe") val incompleteUniverse: Boolean = false,
    @SerialName("bootstrap_note") val bootstrapNote: String? = null,
    val orders: String? = null,
    @SerialName("paper_only") val paperOnly: Boolean = true,
    val footer: String? = null,
)

@Serializable
data class ChecklistItem(
    val name: String? = null,
    val passed: Boolean = false,
    val detail: JsonElement? = null,
)

@Serializable
data class SignalCard(
    val symbol: String? = null,
    val exchange: String? = null,
    val side: String? = null,
    val decision: String? = null,
    @SerialName("last_closed_price") val lastClosedPrice: Double? = null,
    @SerialName("current_or_last_closed_price") val currentOrLastClosedPrice: Double? = null,
    @SerialName("entry_range") val entryRange: List<Double>? = null,
    @SerialName("planned_entry") val plannedEntry: Double? = null,
    val stop: Double? = null,
    val t1: Double? = null,
    @SerialName("reward_to_risk") val rewardToRisk: Double? = null,
    @SerialName("strategy_id") val strategyId: String? = null,
    @SerialName("strategy_version") val strategyVersion: String? = null,
    val timeframe: String? = null,
    val reason: String? = null,
    @SerialName("quality_checklist") val qualityChecklist: List<ChecklistItem> = emptyList(),
    @SerialName("quality_score") val qualityScore: Int? = null,
    @SerialName("quality_note") val qualityNote: String? = null,
    val invalidation: String? = null,
    @SerialName("invalidation_before_fill") val invalidationBeforeFill: String? = null,
    @SerialName("invalidation_after_fill") val invalidationAfterFill: String? = null,
    @SerialName("signal_expiry") val signalExpiry: String? = null,
    @SerialName("paper_time_stop") val paperTimeStop: String? = null,
    @SerialName("data_timestamp") val dataTimestamp: String? = null,
    @SerialName("freshness_label") val freshnessLabel: String? = null,
    @SerialName("freshness_badge") val freshnessBadge: String? = null,
    val source: String? = null,
    val session: String? = null,
    val footer: String? = null,
    @SerialName("lock_screen_footer") val lockScreenFooter: String? = null,
    val orders: String? = null,
    @SerialName("paper_only") val paperOnly: Boolean = true,
    @SerialName("evaluation_id") val evaluationId: Int? = null,
    @SerialName("one_line_reason") val oneLineReason: String? = null,
    val tab: String? = null,
    @SerialName("alert_eligible") val alertEligible: Boolean = false,
    @SerialName("phone_alert") val phoneAlert: Boolean = false,
    @SerialName("cap_overflow") val capOverflow: Boolean = false,
    val silent: Boolean = false,
    @SerialName("place_order") val placeOrder: Boolean = false,
    val payload: JsonObject? = null,
)

@Serializable
data class SignalTabs(
    val alert: Int = 0,
    val research: Int = 0,
    val digest: Int = 0,
)

@Serializable
data class SignalsPayload(
    @SerialName("as_of_session") val asOfSession: String? = null,
    val tab: String? = null,
    val cards: List<SignalCard> = emptyList(),
    val tabs: SignalTabs = SignalTabs(),
    @SerialName("strategy_run") val strategyRun: JsonElement? = null,
    val message: String? = null,
    val orders: String? = null,
    val footer: String? = null,
)

@Serializable
data class HistoryIdea(
    @SerialName("idea_id") val ideaId: Int? = null,
    val symbol: String? = null,
    @SerialName("strategy_id") val strategyId: String? = null,
    @SerialName("strategy_version") val strategyVersion: String? = null,
    val status: String? = null,
    val outcome: String? = null,
    @SerialName("signal_session") val signalSession: String? = null,
    @SerialName("fill_session") val fillSession: String? = null,
    @SerialName("exit_session") val exitSession: String? = null,
    @SerialName("pnl_after_costs") val pnlAfterCosts: Double? = null,
    @SerialName("r_multiple") val rMultiple: Double? = null,
    @SerialName("paper_only") val paperOnly: Boolean = true,
)

@Serializable
data class HistoryPayload(
    val ideas: List<HistoryIdea> = emptyList(),
    @SerialName("losers_visible") val losersVisible: Boolean = true,
    @SerialName("loser_count") val loserCount: Int = 0,
    @SerialName("expired_count") val expiredCount: Int = 0,
    @SerialName("strategy_version") val strategyVersion: String? = null,
    val label: String? = null,
    val orders: String? = null,
)

@Serializable
data class PaperCurvePoint(
    @SerialName("idea_id") val ideaId: Int? = null,
    val equity: Double = 0.0,
    @SerialName("pnl_after_costs") val pnlAfterCosts: Double = 0.0,
)

@Serializable
data class PaperIdea(
    @SerialName("idea_id") val ideaId: Int? = null,
    val symbol: String? = null,
    @SerialName("strategy_id") val strategyId: String? = null,
    val status: String? = null,
    val outcome: String? = null,
    @SerialName("pnl_after_costs") val pnlAfterCosts: Double? = null,
    @SerialName("paper_only") val paperOnly: Boolean = true,
)

@Serializable
data class PaperPayload(
    val label: String? = null,
    @SerialName("stress_slippage") val stressSlippage: String? = null,
    @SerialName("trade_count") val tradeCount: Int = 0,
    @SerialName("open_count") val openCount: Int = 0,
    @SerialName("pnl_after_costs") val pnlAfterCosts: Double = 0.0,
    @SerialName("win_count") val winCount: Int = 0,
    @SerialName("loss_count") val lossCount: Int = 0,
    @SerialName("max_drawdown") val maxDrawdown: Double = 0.0,
    val curve: List<PaperCurvePoint> = emptyList(),
    val ideas: List<PaperIdea> = emptyList(),
    @SerialName("cost_version") val costVersion: String? = null,
    val orders: String? = null,
    val note: String? = null,
)

@Serializable
data class WhyNoTrade(
    val reason: String? = null,
    val count: Int = 0,
)

@Serializable
data class ResearchQueueItem(
    val symbol: String? = null,
    @SerialName("strategy_id") val strategyId: String? = null,
    @SerialName("strategy_version") val strategyVersion: String? = null,
    val reason: String? = null,
)

@Serializable
data class ReportPayload(
    @SerialName("as_of_session") val asOfSession: String? = null,
    @SerialName("session_status") val sessionStatus: String? = null,
    val scorecard: JsonObject? = null,
    val funnel: FunnelCounts = FunnelCounts(),
    @SerialName("outcomes_to_review") val outcomesToReview: Map<String, Int> = emptyMap(),
    @SerialName("why_no_trade") val whyNoTrade: List<WhyNoTrade> = emptyList(),
    @SerialName("research_queue") val researchQueue: List<ResearchQueueItem> = emptyList(),
    @SerialName("auto_promote") val autoPromote: Boolean = false,
    val orders: String? = null,
    @SerialName("paper_only") val paperOnly: Boolean = true,
    val note: String? = null,
)

@Serializable
data class PairingDevice(
    @SerialName("device_id") val deviceId: String? = null,
    @SerialName("device_name") val deviceName: String? = null,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("last_seen_at") val lastSeenAt: String? = null,
    @SerialName("fcm_token_configured") val fcmTokenConfigured: Boolean = false,
)

@Serializable
data class PairingInfo(
    val paired: Boolean = false,
    @SerialName("device_count") val deviceCount: Int = 0,
    val devices: List<PairingDevice> = emptyList(),
    @SerialName("pairing_open") val pairingOpen: Boolean = false,
    val orders: String? = null,
)

@Serializable
data class NotificationToggles(
    @SerialName("phone_alerts_enabled") val phoneAlertsEnabled: Boolean = true,
    @SerialName("fcm_configured") val fcmConfigured: Boolean = false,
    val channel: String? = null,
)

@Serializable
data class SettingsPayload(
    @SerialName("host_reachable") val hostReachable: Boolean = true,
    @SerialName("host_name") val hostName: String? = null,
    @SerialName("feed_source") val feedSource: String? = null,
    @SerialName("last_tick_at") val lastTickAt: String? = null,
    @SerialName("stale_rule_seconds") val staleRuleSeconds: Int? = null,
    @SerialName("feed_version") val feedVersion: String? = null,
    val pairing: PairingInfo = PairingInfo(),
    @SerialName("notification_toggles") val notificationToggles: NotificationToggles = NotificationToggles(),
    @SerialName("order_placement") val orderPlacement: String? = null,
    @SerialName("order_credentials_stored") val orderCredentialsStored: Boolean = false,
    @SerialName("token_configured") val tokenConfigured: Boolean = false,
    val versions: JsonObject? = null,
    @SerialName("versions_read_only") val versionsReadOnly: Boolean = true,
    val orders: String? = null,
    val footer: String? = null,
)

@Serializable
data class NotificationRow(
    @SerialName("notification_id") val notificationId: Int? = null,
    @SerialName("as_of_session") val asOfSession: String? = null,
    val symbol: String? = null,
    @SerialName("strategy_id") val strategyId: String? = null,
    val status: String? = null,
    val reason: String? = null,
    val channel: String? = null,
    val payload: SignalCard? = null,
)

@Serializable
data class NotificationsPayload(
    val notifications: List<NotificationRow> = emptyList(),
    val orders: String? = null,
)

@Serializable
data class ApiErrorBody(
    val detail: JsonElement? = null,
)
