package nse.research.agent.data

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKeys

class SessionStore(context: Context) {
    private val prefs: SharedPreferences = encryptedPrefs(context)

    var hostUrl: String
        get() = prefs.getString(KEY_HOST, "") ?: ""
        set(value) = prefs.edit().putString(KEY_HOST, value).apply()

    var deviceSecret: String
        get() = prefs.getString(KEY_SECRET, "") ?: ""
        set(value) = prefs.edit().putString(KEY_SECRET, value).apply()

    var deviceId: String
        get() = prefs.getString(KEY_DEVICE, "") ?: ""
        set(value) = prefs.edit().putString(KEY_DEVICE, value).apply()

    var lastNotificationId: Int
        get() = prefs.getInt(KEY_LAST_NOTE, 0)
        set(value) = prefs.edit().putInt(KEY_LAST_NOTE, value).apply()

    val paired: Boolean
        get() = hostUrl.isNotBlank() && deviceSecret.isNotBlank()

    fun savePairing(hostUrl: String, deviceId: String, deviceSecret: String) {
        prefs.edit()
            .putString(KEY_HOST, hostUrl)
            .putString(KEY_DEVICE, deviceId)
            .putString(KEY_SECRET, deviceSecret)
            .apply()
    }

    fun clearPairing() {
        prefs.edit()
            .remove(KEY_SECRET)
            .remove(KEY_DEVICE)
            .apply()
    }

    companion object {
        private const val KEY_HOST = "host_url"
        private const val KEY_SECRET = "device_secret"
        private const val KEY_DEVICE = "device_id"
        private const val KEY_LAST_NOTE = "last_notification_id"

        private fun encryptedPrefs(context: Context): SharedPreferences {
            return try {
                val masterKeyAlias = MasterKeys.getOrCreate(MasterKeys.AES256_GCM_SPEC)
                EncryptedSharedPreferences.create(
                    "nse_research_session",
                    masterKeyAlias,
                    context,
                    EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                    EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
                )
            } catch (_: Exception) {
                context.getSharedPreferences("nse_research_session_fallback", Context.MODE_PRIVATE)
            }
        }
    }
}
