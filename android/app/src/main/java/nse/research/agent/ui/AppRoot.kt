package nse.research.agent.ui

import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.automirrored.outlined.ShowChart
import androidx.compose.material.icons.outlined.Timeline
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import nse.research.agent.data.ScreenFlags
import nse.research.agent.vm.AppViewModel

private data class Tab(val route: String, val label: String, val icon: androidx.compose.ui.graphics.vector.ImageVector)

@Composable
fun AppRoot(viewModel: AppViewModel, openEvaluationId: Int?) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    if (!state.paired || state.pairingRequired) {
        PairingScreen(
            initialHost = state.hostUrl,
            busy = state.pairingBusy,
            error = state.pairingError,
            onPair = viewModel::pair,
        )
        return
    }

    val nav = rememberNavController()
    val tabs = listOf(
        Tab("home", "Home", Icons.Outlined.Home),
        Tab("signals", "Signals", Icons.AutoMirrored.Outlined.ShowChart),
        Tab("history", "History", Icons.Outlined.History),
        Tab("paper", "Paper", Icons.Outlined.Timeline),
        Tab("settings", "Settings", Icons.Outlined.Settings),
    )
    val backStack by nav.currentBackStackEntryAsState()
    val current = backStack?.destination?.route
    val hideBar = current?.startsWith("detail") == true || current == "report"

    LaunchedEffect(openEvaluationId) {
        if (openEvaluationId != null) {
            viewModel.openDetail(openEvaluationId)
            nav.navigate("detail/$openEvaluationId")
        }
    }

    Scaffold(
        containerColor = Bg,
        bottomBar = {
            if (!hideBar) {
                NavigationBar(containerColor = CardBg) {
                    tabs.forEach { tab ->
                        NavigationBarItem(
                            selected = current == tab.route,
                            onClick = {
                                nav.navigate(tab.route) {
                                    popUpTo(nav.graph.findStartDestination().id) { saveState = true }
                                    launchSingleTop = true
                                    restoreState = true
                                }
                            },
                            icon = { Icon(tab.icon, contentDescription = tab.label) },
                            label = { Text(tab.label) },
                        )
                    }
                }
            }
        },
    ) { padding ->
        NavHost(
            navController = nav,
            startDestination = "home",
            modifier = Modifier.padding(padding),
        ) {
            composable("home") {
                HomeScreen(
                    result = state.home,
                    unreachable = state.unreachable,
                    onOpenReport = { nav.navigate("report") },
                    onRefresh = viewModel::refreshAll,
                )
            }
            composable("signals") {
                SignalsScreen(
                    result = state.signals,
                    tab = state.signalsTab,
                    unreachable = state.unreachable,
                    feedStale = ScreenFlags.homeStale(state.home?.value),
                    onTab = viewModel::setSignalsTab,
                    onOpen = { id ->
                        viewModel.openDetail(id)
                        nav.navigate("detail/$id")
                    },
                )
            }
            composable("detail/{id}") { entry ->
                val id = entry.arguments?.getString("id")?.toIntOrNull()
                if (id != null && state.detail?.value?.evaluationId != id) {
                    LaunchedEffect(id) { viewModel.openDetail(id) }
                }
                DetailScreen(
                    result = state.detail,
                    unreachable = state.unreachable,
                    onBack = { nav.popBackStack() },
                )
            }
            composable("history") {
                HistoryScreen(
                    result = state.history,
                    filter = state.historyFilter,
                    version = state.historyVersion,
                    unreachable = state.unreachable,
                    onFilter = viewModel::setHistoryFilter,
                    onVersion = viewModel::setHistoryVersion,
                    onOpenReport = { nav.navigate("report") },
                )
            }
            composable("paper") {
                PaperScreen(
                    result = state.paper,
                    stress = state.paperStress,
                    unreachable = state.unreachable,
                    onStress = viewModel::setPaperStress,
                )
            }
            composable("report") {
                ReportScreen(
                    result = state.report,
                    unreachable = state.unreachable,
                    onBack = { nav.popBackStack() },
                )
            }
            composable("settings") {
                SettingsScreen(
                    result = state.settings,
                    hostUrl = state.hostUrl,
                    unreachable = state.unreachable,
                    onToggleAlerts = viewModel::setPhoneAlerts,
                    onUnpair = viewModel::unpair,
                    onRefresh = viewModel::refreshAll,
                )
            }
        }
    }
}
