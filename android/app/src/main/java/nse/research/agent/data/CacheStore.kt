package nse.research.agent.data

import android.content.Context
import java.io.File

class CacheStore(context: Context) {
    private val dir = File(context.filesDir, "agent-cache").apply { mkdirs() }

    fun write(key: String, json: String) {
        File(dir, "$key.json").writeText(json)
        File(dir, "$key.stamp").writeText(System.currentTimeMillis().toString())
    }

    fun read(key: String): String? {
        val file = File(dir, "$key.json")
        return if (file.isFile) file.readText() else null
    }

    fun stamp(key: String): Long? {
        val file = File(dir, "$key.stamp")
        return file.takeIf { it.isFile }?.readText()?.toLongOrNull()
    }
}
