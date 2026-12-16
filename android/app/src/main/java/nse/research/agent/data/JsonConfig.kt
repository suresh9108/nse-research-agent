package nse.research.agent.data

import kotlinx.serialization.json.Json

val AgentJson = Json {
    ignoreUnknownKeys = true
    isLenient = true
    explicitNulls = false
    coerceInputValues = true
}
