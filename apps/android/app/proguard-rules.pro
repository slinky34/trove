# The reader page calls this by name.
-keepclassmembers class com.omiegfx.trove.** { @android.webkit.JavascriptInterface <methods>; }
# The widgets' background work makes these by name. Shrunk away, the app stops as it opens.
-keep class * extends androidx.room.RoomDatabase { <init>(); }
-keep class * extends androidx.work.InputMerger { <init>(); }
-keep class * extends androidx.work.ListenableWorker { <init>(android.content.Context, androidx.work.WorkerParameters); }
