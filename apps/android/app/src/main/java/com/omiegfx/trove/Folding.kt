package com.omiegfx.trove

import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorManager
import android.os.Build
import androidx.compose.foundation.layout.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.window.layout.FoldingFeature
import androidx.window.layout.WindowInfoTracker

/** Where a half-open phone bends, in the window's own pixels. `across` runs left to right, as on a Flip stood on a table. */
data class Fold(val across: Boolean, val start: Int, val end: Int)

/** Null when there's no fold, or it's flat and nothing needs to keep clear of it. */
val LocalFold = compositionLocalOf<Fold?> { null }

@Composable fun currentFold(): Fold? {
    val activity = LocalContext.current as Activity
    val info by remember(activity) { WindowInfoTracker.getOrCreate(activity).windowLayoutInfo(activity) }.collectAsState(null)
    val folds = info?.displayFeatures?.filterIsInstance<FoldingFeature>()
    if (!folds.isNullOrEmpty()) SideEffect { foldSeen = true }
    val f = folds?.firstOrNull { it.isSeparating || it.state == FoldingFeature.State.HALF_OPENED } ?: return null
    val across = f.orientation == FoldingFeature.Orientation.HORIZONTAL
    return if (across) Fold(true, f.bounds.top, f.bounds.bottom) else Fold(false, f.bounds.left, f.bounds.right)
}

/** Android has shown the app a fold, in whatever state. */
private var foldSeen by mutableStateOf(false)

/** Whether this phone folds. Not every one that does lists the feature, so its hinge sensor or a fold in the window will do. */
fun foldable(context: Context) = foldSeen || Build.VERSION.SDK_INT >= 30 && (context.packageManager.hasSystemFeature(PackageManager.FEATURE_SENSOR_HINGE_ANGLE) ||
    context.getSystemService(SensorManager::class.java)?.getDefaultSensor(Sensor.TYPE_HINGE_ANGLE) != null)

/** Two parts side by side, or one above the other when the phone stands half open. Neither crosses the fold. */
@Composable fun Halves(modifier: Modifier = Modifier, share: Float = .5f, first: @Composable BoxScope.() -> Unit, second: @Composable BoxScope.() -> Unit) {
    val fold = LocalFold.current; val density = LocalDensity.current; var origin by remember { mutableIntStateOf(0) }
    BoxWithConstraints(modifier.fillMaxSize().onGloballyPositioned { c -> c.positionInWindow().let { origin = (if (fold?.across == true) it.y else it.x).toInt() } }) {
        val whole = if (fold?.across == true) constraints.maxHeight else constraints.maxWidth
        // Only where the fold really crosses this part of the screen.
        val at = fold?.let { it.start - origin }?.takeIf { it > whole / 5 && it < whole * 4 / 5 }
        val before = with(density) { (at ?: (whole * share).toInt()).toDp() }; val gap = if (at != null) with(density) { (fold.end - fold.start).toDp() } else 0.dp
        if (fold?.across == true && at != null) Column { Box(Modifier.height(before).fillMaxWidth(), content = first); Spacer(Modifier.height(gap)); Box(Modifier.weight(1f).fillMaxWidth(), content = second) }
        else Row { Box(Modifier.width(before).fillMaxHeight(), content = first); Spacer(Modifier.width(gap)); Box(Modifier.weight(1f).fillMaxHeight(), content = second) }
    }
}
