package nse.research.agent.data

import android.content.Context
import kotlinx.serialization.decodeFromString
import java.io.IOException

class AgentRepository(context: Context) {
    val session = SessionStore(context)
    private val cache = CacheStore(context)
    private val api = HostApi()

    fun health(): LoadResult<HealthPayload> = load("health", requiresPair = false) {
        api.health(requireHost())
    }

    fun pair(hostUrl: String, code: String, deviceName: String): PairResponse {
        val normalized = HostUrl.normalize(hostUrl)
        val (payload, _) = api.pair(normalized, code, deviceName)
        session.savePairing(normalized, payload.deviceId, payload.deviceSecret)
        return payload
    }

    fun home(): LoadResult<HomePayload> = load("home") { api.home(requireHost(), requireSecret()) }

    fun signals(tab: String?): LoadResult<SignalsPayload> =
        load("signals-${tab ?: "all"}") { api.signals(requireHost(), requireSecret(), tab) }

    fun signal(evaluationId: Int): LoadResult<SignalCard> =
        load("signal-$evaluationId") { api.signal(requireHost(), requireSecret(), evaluationId) }

    fun history(strategyVersion: String?): LoadResult<HistoryPayload> =
        load("history-${strategyVersion ?: "all"}") {
            api.history(requireHost(), requireSecret(), strategyVersion)
        }

    fun paper(stress: Boolean): LoadResult<PaperPayload> =
        load(if (stress) "paper-2x" else "paper-1x") {
            api.paper(requireHost(), requireSecret(), stress)
        }

    fun report(): LoadResult<ReportPayload> = load("report") { api.report(requireHost(), requireSecret()) }

    fun settings(): LoadResult<SettingsPayload> = load("settings") { api.settings(requireHost(), requireSecret()) }

    fun notifications(): LoadResult<NotificationsPayload> =
        load("notifications") { api.notifications(requireHost(), requireSecret()) }

    fun setPhoneAlerts(enabled: Boolean): SettingsPayload {
        val (payload, raw) = api.setPhoneAlerts(requireHost(), requireSecret(), enabled)
        cache.write("settings", raw)
        return payload
    }

    fun unpairLocal() {
        session.clearPairing()
    }

    private fun requireHost(): String {
        val host = session.hostUrl
        if (host.isBlank()) throw IOException("Host URL is not set.")
        return host
    }

    private fun requireSecret(): String {
        val secret = session.deviceSecret
        if (secret.isBlank()) throw ApiException(401, "Pairing required.", pairingRequired = true)
        return secret
    }

    private inline fun <reified T> load(
        key: String,
        requiresPair: Boolean = true,
        fetch: () -> Pair<T, String>,
    ): LoadResult<T> {
        if (requiresPair && !session.paired) {
            return LoadResult(value = null, fromCache = false, unreachable = false, pairingRequired = true)
        }
        return try {
            val (value, raw) = fetch()
            cache.write(key, raw)
            LoadResult(value = value, fromCache = false, unreachable = false, cachedAtMillis = cache.stamp(key))
        } catch (exc: ApiException) {
            cachedOrFail(key, pairingRequired = exc.pairingRequired, error = exc.message)
        } catch (exc: Exception) {
            cachedOrFail(key, pairingRequired = false, error = exc.message ?: "Agent unreachable.")
        }
    }

    private inline fun <reified T> cachedOrFail(
        key: String,
        pairingRequired: Boolean,
        error: String,
    ): LoadResult<T> {
        val raw = cache.read(key)
        val cached = raw?.let {
            try {
                AgentJson.decodeFromString<T>(it)
            } catch (_: Exception) {
                null
            }
        }
        return LoadResult(
            value = cached,
            fromCache = cached != null,
            unreachable = !pairingRequired,
            pairingRequired = pairingRequired,
            error = if (cached != null) "Agent unreachable. Showing last cached state." else error,
            cachedAtMillis = cache.stamp(key),
        )
    }
}
