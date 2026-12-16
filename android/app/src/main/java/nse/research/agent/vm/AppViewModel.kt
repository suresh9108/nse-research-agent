package nse.research.agent.vm

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import nse.research.agent.NseApplication
import nse.research.agent.data.HistoryPayload
import nse.research.agent.data.HomePayload
import nse.research.agent.data.LoadResult
import nse.research.agent.data.PaperPayload
import nse.research.agent.data.ReportPayload
import nse.research.agent.data.SettingsPayload
import nse.research.agent.data.SignalCard
import nse.research.agent.data.SignalsPayload
import nse.research.agent.notify.AlertNotifier
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class DashboardState(
    val paired: Boolean = false,
    val hostUrl: String = "",
    val pairingBusy: Boolean = false,
    val pairingError: String? = null,
    val unreachable: Boolean = false,
    val pairingRequired: Boolean = false,
    val home: LoadResult<HomePayload>? = null,
    val signals: LoadResult<SignalsPayload>? = null,
    val signalsTab: String = "alert",
    val detail: LoadResult<SignalCard>? = null,
    val history: LoadResult<HistoryPayload>? = null,
    val historyFilter: String = "all",
    val historyVersion: String? = null,
    val paper: LoadResult<PaperPayload>? = null,
    val paperStress: Boolean = false,
    val report: LoadResult<ReportPayload>? = null,
    val settings: LoadResult<SettingsPayload>? = null,
    val refreshing: Boolean = false,
)

class AppViewModel(application: Application) : AndroidViewModel(application) {
    private val repo = (application as NseApplication).repository
    private val _state = MutableStateFlow(
        DashboardState(
            paired = repo.session.paired,
            hostUrl = repo.session.hostUrl,
        ),
    )
    val state: StateFlow<DashboardState> = _state

    init {
        if (repo.session.paired) {
            refreshAll()
        }
    }

    fun pair(hostUrl: String, code: String) {
        viewModelScope.launch {
            _state.update { it.copy(pairingBusy = true, pairingError = null, hostUrl = hostUrl) }
            try {
                withContext(Dispatchers.IO) {
                    repo.pair(hostUrl, code, deviceName = android.os.Build.MODEL ?: "phone")
                }
                _state.update {
                    it.copy(
                        paired = true,
                        pairingBusy = false,
                        pairingError = null,
                        pairingRequired = false,
                        hostUrl = repo.session.hostUrl,
                    )
                }
                refreshAll()
            } catch (exc: Exception) {
                _state.update {
                    it.copy(pairingBusy = false, pairingError = exc.message ?: "Pairing failed.")
                }
            }
        }
    }

    fun unpair() {
        repo.unpairLocal()
        _state.value = DashboardState(paired = false, hostUrl = repo.session.hostUrl)
    }

    fun refreshAll() {
        viewModelScope.launch {
            _state.update { it.copy(refreshing = true) }
            val home = withContext(Dispatchers.IO) { repo.home() }
            val tab = _state.value.signalsTab
            val signals = withContext(Dispatchers.IO) { repo.signals(tab) }
            val history = withContext(Dispatchers.IO) { repo.history(_state.value.historyVersion) }
            val paper = withContext(Dispatchers.IO) { repo.paper(_state.value.paperStress) }
            val report = withContext(Dispatchers.IO) { repo.report() }
            val settings = withContext(Dispatchers.IO) { repo.settings() }
            val notes = withContext(Dispatchers.IO) { repo.notifications() }
            notes.value?.notifications?.let { rows ->
                val newest = AlertNotifier.showIfNew(
                    getApplication(),
                    rows,
                    repo.session.lastNotificationId,
                )
                repo.session.lastNotificationId = newest
            }
            val unreachable = listOf(home, signals, history, paper, report, settings).any { it.unreachable }
            val pairingRequired = listOf(home, signals, history, paper, report, settings).any { it.pairingRequired }
            if (pairingRequired) {
                repo.unpairLocal()
            }
            _state.update {
                it.copy(
                    paired = repo.session.paired,
                    home = home,
                    signals = signals,
                    history = history,
                    paper = paper,
                    report = report,
                    settings = settings,
                    unreachable = unreachable && !pairingRequired,
                    pairingRequired = pairingRequired,
                    refreshing = false,
                )
            }
        }
    }

    fun setSignalsTab(tab: String) {
        _state.update { it.copy(signalsTab = tab) }
        viewModelScope.launch {
            val signals = withContext(Dispatchers.IO) { repo.signals(tab) }
            _state.update {
                it.copy(
                    signals = signals,
                    unreachable = it.unreachable || signals.unreachable,
                    pairingRequired = it.pairingRequired || signals.pairingRequired,
                )
            }
        }
    }

    fun openDetail(evaluationId: Int) {
        viewModelScope.launch {
            val detail = withContext(Dispatchers.IO) { repo.signal(evaluationId) }
            _state.update {
                it.copy(
                    detail = detail,
                    unreachable = it.unreachable || detail.unreachable,
                )
            }
        }
    }

    fun setHistoryFilter(filter: String) {
        _state.update { it.copy(historyFilter = filter) }
    }

    fun setHistoryVersion(version: String?) {
        _state.update { it.copy(historyVersion = version) }
        viewModelScope.launch {
            val history = withContext(Dispatchers.IO) { repo.history(version) }
            _state.update { it.copy(history = history, unreachable = it.unreachable || history.unreachable) }
        }
    }

    fun setPaperStress(stress: Boolean) {
        _state.update { it.copy(paperStress = stress) }
        viewModelScope.launch {
            val paper = withContext(Dispatchers.IO) { repo.paper(stress) }
            _state.update { it.copy(paper = paper, unreachable = it.unreachable || paper.unreachable) }
        }
    }

    fun setPhoneAlerts(enabled: Boolean) {
        viewModelScope.launch {
            try {
                val settings = withContext(Dispatchers.IO) { repo.setPhoneAlerts(enabled) }
                _state.update {
                    it.copy(
                        settings = LoadResult(
                            value = settings,
                            fromCache = false,
                            unreachable = false,
                        ),
                    )
                }
            } catch (_: Exception) {
                refreshAll()
            }
        }
    }
}
