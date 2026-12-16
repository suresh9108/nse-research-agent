package nse.research.agent

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.core.content.ContextCompat
import nse.research.agent.ui.AppRoot
import nse.research.agent.ui.NseTheme
import nse.research.agent.vm.AppViewModel

class MainActivity : ComponentActivity() {
    private val viewModel: AppViewModel by viewModels()

    private val notificationPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestNotificationPermission()
        val openId = intent?.getIntExtra("evaluation_id", -1)?.takeIf { it > 0 }
        setContent {
            NseTheme {
                AppRoot(viewModel = viewModel, openEvaluationId = openId)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        if ((application as NseApplication).repository.session.paired) {
            viewModel.refreshAll()
        }
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT < 33) return
        val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
        if (!granted) {
            notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
}
