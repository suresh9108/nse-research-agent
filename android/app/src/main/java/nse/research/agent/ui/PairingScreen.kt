package nse.research.agent.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
fun PairingScreen(
    initialHost: String,
    busy: Boolean,
    error: String?,
    onPair: (String, String) -> Unit,
) {
    var host by remember { mutableStateOf(initialHost.ifBlank { "http://192.168.1.20:8000" }) }
    var code by remember { mutableStateOf("") }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(bottom = 24.dp),
    ) {
        ScreenHeader("Pair this phone", "Private host API. No order credentials.")
        Banner("Laptop analyzes. Phone alerts. You trade manually. This app never places orders.")
        SectionCard {
            Text("On the host, run pair-start, then serve on a private LAN address.")
            Spacer(Modifier.height(8.dp))
            Text(
                "The pairing code is shown once. The device secret stays on this phone and is never written into the repository.",
                color = Muted,
                fontSize = 13.sp,
            )
        }
        OutlinedTextField(
            value = host,
            onValueChange = { host = it },
            label = { Text("Host URL") },
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp),
            singleLine = true,
        )
        OutlinedTextField(
            value = code,
            onValueChange = { code = it.uppercase() },
            label = { Text("Pairing code") },
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp),
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
        )
        if (!error.isNullOrBlank()) {
            Banner(error, Red)
        }
        Button(
            onClick = { onPair(host, code) },
            enabled = !busy && code.isNotBlank() && host.isNotBlank(),
            modifier = Modifier.fillMaxWidth().padding(16.dp),
        ) {
            Text(if (busy) "Pairing…" else "Pair phone")
        }
        FooterNote()
    }
}
