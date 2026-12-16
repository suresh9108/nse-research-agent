package nse.research.agent

import android.app.Application
import nse.research.agent.data.AgentRepository
import nse.research.agent.notify.AlertNotifier

class NseApplication : Application() {
    lateinit var repository: AgentRepository
        private set

    override fun onCreate() {
        super.onCreate()
        repository = AgentRepository(this)
        AlertNotifier.ensureChannel(this)
    }
}
