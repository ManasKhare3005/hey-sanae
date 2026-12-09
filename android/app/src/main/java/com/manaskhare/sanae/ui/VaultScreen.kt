package com.manaskhare.sanae.ui

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.os.Build
import android.util.Base64
import android.view.WindowManager
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.manaskhare.sanae.MainViewModel
import com.manaskhare.sanae.Vault
import com.manaskhare.sanae.objects
import com.manaskhare.sanae.str
import kotlinx.coroutines.delay
import org.json.JSONObject

private tailrec fun Context.activity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.activity()
    else -> null
}

/** Me -> Vault: what's in Sanae's vault; each item opens with your fingerprint, on this phone.
 *  The whole screen is FLAG_SECURE: no screenshots, screen recording or recents thumbnail. */
@Composable
fun VaultScreen(vm: MainViewModel, onBack: () -> Unit) {
    val context = LocalContext.current
    val activity = remember { context.activity() }
    DisposableEffect(Unit) {
        activity?.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose { activity?.window?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE) }
    }
    val toast = { msg: String -> Toast.makeText(context, msg, Toast.LENGTH_SHORT).show() }
    var kid by remember { mutableStateOf(vm.prefs.vaultKid) }
    var info by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf("") }
    var linkCode by remember { mutableStateOf("") }        // waiting for the laptop's OK
    var rev by remember { mutableIntStateOf(0) }
    var shown by remember { mutableStateOf<Pair<String, String>?>(null) }   // (label, value), for 30 s
    var left by remember { mutableIntStateOf(0) }
    val biometrics = remember { Vault.canUse(context) }

    LaunchedEffect(rev, linkCode) {
        while (true) {
            vm.quiet({ api -> api.vault(kid) }) { r ->
                info = r; error = ""
                if (linkCode.isNotBlank() && r.optBoolean("linked")) {
                    vm.prefs.vaultKid = kid; linkCode = ""; toast("Linked. Items open with your fingerprint now.")
                }
                if (linkCode.isBlank() && kid.isNotBlank() && !r.optBoolean("linked")) {   // unlinked on the laptop
                    vm.prefs.vaultKid = ""
                }
            }
            if (linkCode.isBlank()) break
            delay(3000)
        }
    }
    LaunchedEffect(shown) {
        if (shown == null) return@LaunchedEffect
        left = Vault.SHOW_SECONDS
        while (left > 0) { delay(1000); left-- }
        shown = null
    }
    val linked = info?.optBoolean("linked") == true && vm.prefs.vaultKid.isNotBlank()

    fun link() {
        val der = runCatching { Vault.publicKey() }.getOrElse { toast("Couldn't make the key: ${it.message}"); return }
        kid = Vault.kid(der)
        val code = Vault.code(der)
        vm.call({ api -> api.vaultLink(Base64.encodeToString(der, Base64.NO_WRAP), "${Build.MANUFACTURER} ${Build.MODEL}") }) { r ->
            if (r.str("code") == code) linkCode = code
            else toast("The laptop saw a different key. Try again.")
        }
    }

    fun open(item: JSONObject) {
        val act = activity ?: return
        vm.call({ api -> api.vaultSealed(item.str("id"), vm.prefs.vaultKid) }) { box ->
            val cipher = Vault.cipher()
            if (cipher == null) {
                vm.prefs.vaultKid = ""; kid = ""; rev++
                toast("A new fingerprint was added, so this phone has to be linked again.")
                return@call
            }
            Vault.fingerprint(act, cipher, item.str("label"), ok = { unlocked ->
                runCatching { Vault.open(unlocked, box) }
                    .onSuccess { shown = item.str("label") to it }
                    .onFailure { toast("That didn't open: ${it.message}") }
            }, fail = { if (it != "Cancelled") toast(it) })
        }
    }

    LazyColumn(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        item { PageHead("Vault", onBack) }
        item {
            Text("Passwords, PINs and codes she keeps for you. Each one opens only with your fingerprint here (or your " +
                 "face at the laptop). This screen can't be screenshotted or recorded.", color = Text2, fontSize = 13.sp)
        }
        shown?.let { (label, value) ->
            item {
                Card {
                    Label("$label · hides in $left s", color = Accent0)
                    Text(value, color = Text1, fontSize = 22.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold,
                         modifier = Modifier.padding(vertical = 10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        GhostButton("Copy", Modifier.weight(1f)) { Vault.copy(context, label, value); toast("Copied: cleared in 30 s") }
                        GhostButton("Hide", Modifier.weight(1f), color = Text2) { shown = null }
                    }
                }
            }
        }
        val data = info
        when {
            data == null -> item { Text(error.ifBlank { "Asking the laptop…" }, color = Dim, fontSize = 13.sp) }
            !data.optBoolean("ready") -> item {
                Card { Text("The vault isn't set up yet. At the laptop, say \"set up my vault\" (it needs your face there once).",
                            color = Text1, fontSize = 14.sp) }
            }
            !biometrics -> item {
                Card { Text("This phone needs a fingerprint set up (Settings → Security) before the vault can open here.",
                            color = Text1, fontSize = 14.sp) }
            }
            linkCode.isNotBlank() -> item {
                Card {
                    Label("Linking this phone", color = Accent0)
                    Text(linkCode, color = Text1, fontSize = 30.sp, fontFamily = FontFamily.Monospace, modifier = Modifier.padding(vertical = 8.dp))
                    Text("The laptop shows a window with a code. If it's this same one, click \"It matches\" there and look at the camera.",
                         color = Text2, fontSize = 13.sp)
                    GhostButton("Cancel", Modifier.padding(top = 10.dp), color = Text2) { linkCode = "" }
                }
            }
            !linked -> item {
                Card {
                    Text("Link this phone to open vault items with your fingerprint. You'll confirm it at the laptop with your face.",
                         color = Text1, fontSize = 14.sp)
                    GhostButton("Link this phone", Modifier.padding(top = 10.dp).fillMaxWidth()) { link() }
                }
            }
        }
        if (data != null && data.optBoolean("ready")) {
            val list = data.optJSONArray("items")?.objects().orEmpty()
            item { Label("In the vault (${list.size})", Modifier.padding(start = 6.dp, top = 6.dp)) }
            if (list.isEmpty()) item { Text("Nothing yet. Add one below, or tell her \"save my wifi password, it's …\".", color = Dim, fontSize = 13.sp) }
            items(list, key = { it.str("id") }) { item ->
                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Color.White.copy(alpha = 0.05f))
                        .clickable(enabled = linked) { open(item) }.padding(horizontal = 14.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Text(item.str("label"), color = Text1, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                    Text(if (linked) "Open" else "Laptop only", color = if (linked) Accent0 else Dim, fontSize = 13.sp)
                }
            }
            item { AddToVault(vm) { rev++ } }
            item { Text("Delete items and unlink phones on the laptop (Privacy tab).", color = Dim, fontSize = 12.sp) }
        }
        item { Spacer(Modifier.height(20.dp)) }
    }
}

@Composable
private fun AddToVault(vm: MainViewModel, added: () -> Unit) {
    var label by remember { mutableStateOf("") }
    var value by remember { mutableStateOf("") }
    val context = LocalContext.current
    Card {
        Label("Add to the vault")
        Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(label, { label = it }, Modifier.fillMaxWidth(), singleLine = true,
                placeholder = { Text("What it is (e.g. wifi password)", color = Dim, fontSize = 14.sp) },
                shape = RoundedCornerShape(10.dp), colors = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = Line, focusedBorderColor = Cyan))
            OutlinedTextField(value, { value = it }, Modifier.fillMaxWidth(), singleLine = true,
                placeholder = { Text("The password / PIN", color = Dim, fontSize = 14.sp) },
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, autoCorrectEnabled = false),
                shape = RoundedCornerShape(10.dp), colors = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = Line, focusedBorderColor = Cyan))
            GhostButton("Lock it in", Modifier.fillMaxWidth()) {
                if (label.isBlank() || value.isBlank()) return@GhostButton
                vm.call({ api -> api.vaultAdd(label.trim(), value) }) {
                    label = ""; value = ""; added()
                    Toast.makeText(context, "Locked in the vault", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }
}
