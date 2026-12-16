package nse.research.agent.data

import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiException(
    val status: Int,
    override val message: String,
    val pairingRequired: Boolean = false,
) : IOException(message)

class HostApi(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(12, TimeUnit.SECONDS)
        .writeTimeout(12, TimeUnit.SECONDS)
        .build(),
) {
    fun health(baseUrl: String): Pair<HealthPayload, String> =
        get(baseUrl, "/health", secret = null)

    fun pair(baseUrl: String, code: String, deviceName: String): Pair<PairResponse, String> {
        val body = buildJsonObject {
            put("code", code.trim().uppercase())
            put("device_name", deviceName)
        }
        return post(baseUrl, "/pair", secret = null, body = body)
    }

    fun home(baseUrl: String, secret: String): Pair<HomePayload, String> =
        get(baseUrl, "/v1/home", secret)

    fun signals(baseUrl: String, secret: String, tab: String?): Pair<SignalsPayload, String> {
        val query = if (tab.isNullOrBlank() || tab == "all") "" else "?tab=$tab"
        return get(baseUrl, "/v1/signals$query", secret)
    }

    fun signal(baseUrl: String, secret: String, evaluationId: Int): Pair<SignalCard, String> =
        get(baseUrl, "/v1/signals/$evaluationId", secret)

    fun history(baseUrl: String, secret: String, strategyVersion: String?): Pair<HistoryPayload, String> {
        val query = if (strategyVersion.isNullOrBlank()) "" else "?strategy_version=$strategyVersion"
        return get(baseUrl, "/v1/history$query", secret)
    }

    fun paper(baseUrl: String, secret: String, stress: Boolean): Pair<PaperPayload, String> {
        val query = if (stress) "?stress=true" else ""
        return get(baseUrl, "/v1/paper$query", secret)
    }

    fun report(baseUrl: String, secret: String): Pair<ReportPayload, String> =
        get(baseUrl, "/v1/report/daily", secret)

    fun settings(baseUrl: String, secret: String): Pair<SettingsPayload, String> =
        get(baseUrl, "/v1/settings", secret)

    fun notifications(baseUrl: String, secret: String): Pair<NotificationsPayload, String> =
        get(baseUrl, "/v1/notifications", secret)

    fun setPhoneAlerts(baseUrl: String, secret: String, enabled: Boolean): Pair<SettingsPayload, String> {
        val body = buildJsonObject { put("phone_alerts_enabled", enabled) }
        return patch(baseUrl, "/v1/settings/notifications", secret, body)
    }

    private inline fun <reified T> get(baseUrl: String, path: String, secret: String?): Pair<T, String> {
        val request = requestBuilder(baseUrl, path, secret).get().build()
        return execute(request)
    }

    private inline fun <reified T> post(
        baseUrl: String,
        path: String,
        secret: String?,
        body: JsonObject,
    ): Pair<T, String> {
        val request = requestBuilder(baseUrl, path, secret)
            .post(AgentJson.encodeToString(body).toRequestBody(JSON))
            .build()
        return execute(request)
    }

    private inline fun <reified T> patch(
        baseUrl: String,
        path: String,
        secret: String?,
        body: JsonObject,
    ): Pair<T, String> {
        val request = requestBuilder(baseUrl, path, secret)
            .patch(AgentJson.encodeToString(body).toRequestBody(JSON))
            .build()
        return execute(request)
    }

    private fun requestBuilder(baseUrl: String, path: String, secret: String?): Request.Builder {
        val builder = Request.Builder().url(baseUrl.trimEnd('/') + path)
        if (!secret.isNullOrBlank()) {
            builder.header("Authorization", "Bearer $secret")
        }
        return builder
    }

    private inline fun <reified T> execute(request: Request): Pair<T, String> {
        client.newCall(request).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw ApiException(
                    status = response.code,
                    message = errorMessage(response.code, text),
                    pairingRequired = response.code == 401,
                )
            }
            return AgentJson.decodeFromString<T>(text) to text
        }
    }

    private fun errorMessage(status: Int, text: String): String {
        if (status == 401) return "Pairing required."
        return try {
            val parsed = AgentJson.decodeFromString<ApiErrorBody>(text)
            parsed.detail?.toString() ?: "Host returned HTTP $status."
        } catch (_: Exception) {
            "Host returned HTTP $status."
        }
    }

    companion object {
        private val JSON = "application/json; charset=utf-8".toMediaType()
    }
}
