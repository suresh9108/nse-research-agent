package nse.research.agent.data

data class LoadResult<T>(
    val value: T?,
    val fromCache: Boolean,
    val unreachable: Boolean,
    val pairingRequired: Boolean = false,
    val error: String? = null,
    val cachedAtMillis: Long? = null,
) {
    val hasValue: Boolean get() = value != null
}
