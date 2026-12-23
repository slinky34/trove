package com.omiegfx.trove

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.Inet6Address
import java.net.InetAddress

/**
 * From Android 17 an app has to be allowed to talk to other devices on the same network, which is where most Trove
 * servers are. Android shows it as "Nearby devices". Without it a home address only ever times out.
 */
object HomeNetwork {
    private const val PERMISSION = "android.permission.ACCESS_LOCAL_NETWORK"
    const val WHY = "Trove isn't allowed to reach devices on your home network, and your server is one. Turn on Nearby devices in this app's permissions."

    fun allowed(c: Context) = Build.VERSION.SDK_INT < 37 || c.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED
    /** Whether that's what stands between this phone and the server. */
    suspend fun blocks(c: Context, host: String) = !allowed(c) && isHome(host)

    /** A name on the internet can still lead to an address at home. */
    suspend fun isHome(host: String): Boolean = when {
        host == "localhost" || host.startsWith("127.") || host == "::1" -> false
        TroveClient.isLocal(host) && ':' !in host -> true
        else -> withContext(Dispatchers.IO) { runCatching { InetAddress.getAllByName(host).any(::isHome) }.getOrDefault(false) }
    }
    fun isHome(a: InetAddress) = a.isSiteLocalAddress || a.isLinkLocalAddress || (a is Inet6Address && (a.address[0].toInt() and 0xfe) == 0xfc)

    fun settings(c: Context) = c.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", c.packageName, null)))

    /** Asks, if this server needs it, and waits for the answer. Android stops showing the question after two refusals. */
    @Composable fun asker(c: Context): suspend (String) -> Unit {
        val waiting = remember { arrayOfNulls<CompletableDeferred<Unit>>(1) }
        val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { waiting[0]?.complete(Unit) }
        return { host ->
            if (blocks(c, host)) {
                session.askedHome = true
                val answer = CompletableDeferred<Unit>(); waiting[0] = answer
                launcher.launch(PERMISSION); answer.await()
            }
        }
    }
}
