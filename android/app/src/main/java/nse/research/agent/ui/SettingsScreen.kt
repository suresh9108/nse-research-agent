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
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import nse.research.agent.data.LoadResult
import nse.research.agent.data.SettingsPayload
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

@Composable
fun SettingsScreen(
    result: LoadResult<SettingsPayload>?,
    hostUrl: String,
    unreachable: Boolean,
    onToggleAlerts: (Boolean) -> Unit,
    onUnpair: () -> Unit,
    onRefresh: () -> Unit,
) {
    val settings = result?.value
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        ScreenHeader("Settings", "Pair phone to laptop engine")
        ConnectionBanners(unreachable || result?.unreachable == true, stale = false, cached = result?.fromCache == true)
        if (unreachable) {
            Banner("Windows / host engine unreachable. Cached settings only.", Amber)
        } else if (settings != null) {
            Banner("Host engine reachable · ${settings.hostName ?: hostUrl}", Green)
        }
        if (settings == null) {
            EmptyState("No settings snapshot", result?.error ?: "Refresh after pairing.")
        } else {
            SectionCard {
                Text("ENGINE", color = Muted, fontSize = 12.sp)
                SettingLine("Host", settings.hostName ?: "—")
                SettingLine("API", if (settings.pairing.paired) "paired" else "not paired")
                SettingLine("Reachable", if (unreachable) "no" else "yes")
                SettingLine("Token configured", if (settings.tokenConfigured) "yes" else "no")
            }
            SectionCard {
                Text("DATA FEED", color = Muted, fontSize = 12.sp)
                SettingLine("Source", settings.feedSource ?: "none")
                SettingLine("Last tick", formatStamp(settings.lastTickAt))
                SettingLine("Stale rule", "${settings.staleRuleSeconds ?: "—"}s · no alert if stale")
                SettingLine("Feed version", settings.feedVersion ?: "—")
            }
            Banner(
                "Order execution: disabled. No order APIs. No order credentials stored. Manual trades stay in Angel One or Zerodha.",
                Red,
            )
            SectionCard {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Text("Push notifications")
                    Switch(
                        checked = settings.notificationToggles.phoneAlertsEnabled,
                        onCheckedChange = onToggleAlerts,
                    )
                }
                Text(
                    "Channel ${settings.notificationToggles.channel ?: "local_log"} · FCM configured ${settings.notificationToggles.fcmConfigured}",
                    color = Muted,
                    fontSize = 12.sp,
                )
                Spacer(Modifier.height(8.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Order placement")
                        Text("Disabled. No stored order credentials.", color = Muted, fontSize = 12.sp)
                    }
                    Switch(checked = false, onCheckedChange = {}, enabled = false)
                }
            }
            SectionCard {
                Text("VERSIONS · READ ONLY", color = Muted, fontSize = 12.sp)
                Text("Edits happen on the host between windows.", color = Muted, fontSize = 12.sp)
                Spacer(Modifier.height(6.dp))
                versionLines(settings.versions).forEach { line ->
                    Text(line, fontSize = 13.sp)
                }
            }
        }
        Row(Modifier.padding(horizontal = 8.dp)) {
            TextButton(onClick = onRefresh) { Text("Refresh") }
            TextButton(onClick = onUnpair) { Text("Unpair this phone") }
        }
        FooterNote(settings?.footer ?: "Paper research record. The app will not place an order.")
    }
}

@Composable
private fun SettingLine(label: String, value: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, color = Muted, fontSize = 13.sp)
        Text(value)
    }
}

private fun versionLines(versions: JsonObject?): List<String> {
    if (versions == null) return listOf("No versions stored.")
    val lines = mutableListOf<String>()
    val universe = versions["universe"] as? JsonObject
    val broken = ((universe?.get("broken") as? JsonObject)?.get("version") as? JsonPrimitive)?.contentOrNull
    val liquidity = ((universe?.get("liquidity") as? JsonObject)?.get("version") as? JsonPrimitive)?.contentOrNull
    val screen = ((universe?.get("screen") as? JsonObject)?.get("version") as? JsonPrimitive)?.contentOrNull
    val strategies = versions["strategies"] as? JsonObject
    val feed = versions["feed"] as? JsonObject
    lines += "Universe ${broken ?: "—"} · ${liquidity ?: "—"} · ${screen ?: "—"}"
    lines += "S1 ${(strategies?.get("s1_version") as? JsonPrimitive)?.contentOrNull ?: "—"}"
    lines += "S2 ${(strategies?.get("s2_version") as? JsonPrimitive)?.contentOrNull ?: "—"}"
    lines += "C2 ${(strategies?.get("c2_version") as? JsonPrimitive)?.contentOrNull ?: "—"} · silent"
    val c1 = versions["c1"] as? JsonObject
    lines += "C1 ${(c1?.get("status") as? JsonPrimitive)?.contentOrNull ?: "deferred"}"
    lines += "Feed ${(feed?.get("version") as? JsonPrimitive)?.contentOrNull ?: "—"}"
    lines += "Costs ${(versions["costs"] as? JsonPrimitive)?.contentOrNull ?: "—"}"
    return lines
}
