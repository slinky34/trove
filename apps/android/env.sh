# Source this first, from any folder. Put machine-specific paths (JAVA_HOME, ANDROID_HOME) in a file
# of your own and name it in TROVE_ANDROID_ENV; Android Studio's defaults need nothing.
[ -n "$TROVE_ANDROID_ENV" ] && . "$TROVE_ANDROID_ENV"
true
