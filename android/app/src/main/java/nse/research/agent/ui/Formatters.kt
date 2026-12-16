package nse.research.agent.ui

import java.util.Locale

fun formatPrice(value: Double?): String {
    if (value == null) return "—"
    return if (value >= 100) String.format(Locale.US, "%,.2f", value) else String.format(Locale.US, "%.2f", value)
}

fun formatPnl(value: Double?): String {
    if (value == null) return "—"
    val sign = if (value > 0) "+" else ""
    return sign + String.format(Locale.US, "%,.2f", value)
}

fun formatRr(value: Double?): String {
    if (value == null) return "—"
    return "1 : ${String.format(Locale.US, "%.1f", value)}"
}

fun formatStamp(value: String?): String = value?.replace('T', ' ')?.take(19) ?: "—"
