package nse.research.agent.data

import java.net.InetAddress
import java.net.URI

object HostUrl {
    fun normalize(raw: String): String {
        val trimmed = raw.trim().trimEnd('/')
        if (trimmed.isEmpty()) {
            throw IllegalArgumentException("Host URL is required.")
        }
        val withScheme = if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            trimmed
        } else {
            "http://$trimmed"
        }
        val uri = URI(withScheme)
        val host = uri.host ?: throw IllegalArgumentException("Host URL must include a host name or private IP.")
        if (!isPrivateHost(host)) {
            throw IllegalArgumentException("Use localhost or a private LAN / mesh address. Public hosts are refused.")
        }
        val port = if (uri.port == -1) "" else ":${uri.port}"
        val path = uri.path?.trimEnd('/') ?: ""
        return "${uri.scheme}://$host$port$path"
    }

    fun isPrivateHost(host: String): Boolean {
        val text = host.trim().lowercase()
        if (text == "localhost" || text.endsWith(".local") || text.endsWith(".lan")) {
            return true
        }
        return try {
            val address = InetAddress.getByName(text)
            address.isLoopbackAddress || address.isSiteLocalAddress || address.isLinkLocalAddress
        } catch (_: Exception) {
            false
        }
    }
}
