package com.sablja.player

import android.Manifest
import android.app.Activity
import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Size
import com.ryanheise.audioservice.AudioServiceActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.concurrent.Executors

/** What Flutter cannot do itself: the phone's index of music and videos, permissions, picking a file, and torrents. */
class MainActivity : AudioServiceActivity() {
    companion object {
        private const val ASK = 41
        private const val PICK = 42
        private const val LARGEST = 5 * 1024 * 1024
        private var torrents: Torrents? = null              // outlives the activity, as Flutter's engine does

        @Synchronized
        private fun torrents(context: Context) =
            torrents ?: Torrents(File(context.applicationContext.cacheDir, "torrents")).also { torrents = it }
    }

    private val main = Handler(Looper.getMainLooper())
    private val pool = Executors.newCachedThreadPool()
    private val pictures = Executors.newFixedThreadPool(3)
    private var asked: MethodChannel.Result? = null
    private var picking: MethodChannel.Result? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "sablja").setMethodCallHandler { call, result ->
            when (call.method) {
                "permission" -> permission(call.arguments as String, result)
                "pick" -> pick(result)
                "songs" -> work(result) { songs() }
                "videos" -> work(result) { videos() }
                "art" -> work(result, pictures) { picture(MediaStore.Audio.Albums.EXTERNAL_CONTENT_URI, call, true) }
                "still" -> work(result, pictures) { picture(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, call, false) }
                "torrentFiles" -> work(result) {
                    torrents(this).files(call.argument("key"), call.argument("magnet"), 60_000)
                }
                "torrentPlay" -> work(result) { torrents(this).play(call.arguments as Int) }
                "torrentStop" -> work(result) { torrents?.stop() }
                "torrentKick" -> work(result) { torrents?.kick() }
                "torrentFacts" -> work(result) { torrents?.facts() ?: emptyMap<String, Any>() }
                else -> result.notImplemented()
            }
        }
    }

    private fun work(result: MethodChannel.Result, on: java.util.concurrent.Executor = pool, what: () -> Any?) = on.execute {
        try {
            val value = what().let { if (it === Unit) null else it }
            main.post { result.success(value) }
        } catch (e: Throwable) {            // also a library that does not load: the app must go on without torrents
            main.post { result.error("failed", e.message ?: e.javaClass.simpleName, null) }
        }
    }

    // ---- permissions

    private fun has(name: String) = checkSelfPermission(name) == PackageManager.PERMISSION_GRANTED

    private fun permission(kind: String, result: MethodChannel.Result) {
        val media = when {
            Build.VERSION.SDK_INT < 33 -> Manifest.permission.READ_EXTERNAL_STORAGE
            kind == "video" -> Manifest.permission.READ_MEDIA_VIDEO
            else -> Manifest.permission.READ_MEDIA_AUDIO
        }
        if (has(media)) return result.success(true)
        if (asked != null) return result.success(false)
        val names = mutableListOf(media)
        if (kind == "audio" && Build.VERSION.SDK_INT >= 33) names += Manifest.permission.POST_NOTIFICATIONS
        asked = result
        requestPermissions(names.toTypedArray(), ASK)
    }

    override fun onRequestPermissionsResult(code: Int, names: Array<out String>, grants: IntArray) {
        super.onRequestPermissionsResult(code, names, grants)
        if (code != ASK) return
        asked?.success(grants.isNotEmpty() && grants[0] == PackageManager.PERMISSION_GRANTED)
        asked = null
    }

    // ---- a subtitle file

    private fun pick(result: MethodChannel.Result) {
        picking?.success(null)
        picking = result
        try {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), PICK)
        } catch (e: android.content.ActivityNotFoundException) {
            picking = null
            result.error("failed", "This phone has no file picker", null)
        }
    }

    override fun onActivityResult(code: Int, outcome: Int, data: Intent?) {
        super.onActivityResult(code, outcome, data)
        if (code != PICK) return
        val result = picking ?: return
        picking = null
        val uri = data?.data
        if (outcome != Activity.RESULT_OK || uri == null) return result.success(null)
        work(result) {
            contentResolver.openInputStream(uri)?.use { stream ->
                val out = ByteArrayOutputStream()
                val part = ByteArray(65536)
                while (true) {
                    val n = stream.read(part)
                    if (n < 0) break
                    out.write(part, 0, n)
                    require(out.size() <= LARGEST) { "That file is too large to be subtitles" }
                }
                out.toByteArray()
            }
        }
    }

    // ---- the phone's index

    private fun rows(uri: Uri, columns: Array<String>, where: String?, order: String): List<Map<String, Any?>> {
        val out = ArrayList<Map<String, Any?>>()
        contentResolver.query(uri, columns, where, null, order)?.use { c ->
            while (c.moveToNext()) {
                val row = HashMap<String, Any?>()
                for (i in columns.indices) {
                    row[columns[i]] = if (c.getType(i) == android.database.Cursor.FIELD_TYPE_INTEGER) c.getLong(i) else c.getString(i)
                }
                out += row
            }
        }
        return out
    }

    private fun songs() = rows(
        MediaStore.Audio.Media.EXTERNAL_CONTENT_URI,
        arrayOf("_id", "_data", "title", "artist", "album", "album_id", "duration", "track"),
        "is_music != 0", "title COLLATE NOCASE"
    )

    private fun videos() = rows(
        MediaStore.Video.Media.EXTERNAL_CONTENT_URI,
        arrayOf("_id", "_data", "_display_name", "duration", "_size", "date_added"),
        null, "date_added DESC"
    )

    private fun picture(base: Uri, call: MethodCall, album: Boolean): ByteArray? {
        val id = (call.argument<Number>("id") ?: return null).toLong()
        val size = call.argument<Int>("size") ?: 256
        val picture: Bitmap? = try {
            when {
                Build.VERSION.SDK_INT >= 29 -> contentResolver.loadThumbnail(ContentUris.withAppendedId(base, id), Size(size, size), null)
                album -> contentResolver.openInputStream(ContentUris.withAppendedId(Uri.parse("content://media/external/audio/albumart"), id))
                    ?.use { BitmapFactory.decodeStream(it) }
                else -> @Suppress("DEPRECATION") MediaStore.Video.Thumbnails.getThumbnail(
                    contentResolver, id, MediaStore.Video.Thumbnails.MINI_KIND, null)
            }
        } catch (e: java.io.IOException) {
            null                            // it has none
        }
        return picture?.let { ByteArrayOutputStream().apply { it.compress(Bitmap.CompressFormat.JPEG, 88, this) }.toByteArray() }
    }

    override fun onDestroy() {
        if (isFinishing) torrents?.let { t -> Thread { t.stop() }.start() }
        super.onDestroy()
    }
}
