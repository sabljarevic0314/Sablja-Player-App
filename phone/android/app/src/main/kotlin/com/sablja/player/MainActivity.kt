package com.sablja.player

import android.Manifest
import android.app.Activity
import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.Size
import com.ryanheise.audioservice.AudioServiceActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.concurrent.Executors

/** What Flutter cannot do itself: the phone's index of music, permissions, picking files, and torrents. */
class MainActivity : AudioServiceActivity() {
    companion object {
        private const val ASK = 41
        private const val PICK = 42
        private const val VIDEOS = 43
        private const val FOLDER = 44
        private const val MOST = 2000
        private val VIDEO = Regex(".*\\.(mkv|mp4|avi|mov|webm|wmv|mpe?g|m2?ts|flv|m4v|ogv|3gp)", RegexOption.IGNORE_CASE)
        private const val LARGEST = 5 * 1024 * 1024
        private var torrents: Torrents? = null              // outlives the activity, as Flutter's engine does

        @Synchronized
        private fun torrents(context: Context) =
            torrents ?: Torrents(File(context.applicationContext.cacheDir, "torrents")).also {
                it.puncher = Torrents.Puncher(Holes::punch)
                torrents = it
            }
    }

    private val main = Handler(Looper.getMainLooper())
    private val pool = Executors.newCachedThreadPool()
    private val pictures = Executors.newFixedThreadPool(3)
    private var asked: MethodChannel.Result? = null
    private var picking: MethodChannel.Result? = null
    private var wifi: WifiManager.WifiLock? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        pool.execute { runCatching { torrents(this) } }        // deletes what a killed app left behind
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "sablja").setMethodCallHandler { call, result ->
            when (call.method) {
                "permission" -> permission(result)
                "pick" -> pick(result, PICK, Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"))
                "pickVideos" -> pick(result, VIDEOS, Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("video/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true))
                "pickFolder" -> pick(result, FOLDER, Intent(Intent.ACTION_OPEN_DOCUMENT_TREE))
                "openVideo" -> work(result) { contentResolver.openFileDescriptor(Uri.parse(call.arguments as String), "r")!!.detachFd() }
                "forget" -> work(result) { forget(call.arguments as String) }
                "wifi" -> { awake(call.arguments as Boolean); result.success(null) }
                "songs" -> work(result) { songs() }
                "art" -> work(result, pictures) { cover(call) }
                "still" -> work(result, pictures) { still(Uri.parse(call.argument("id")), call.argument<Int>("size") ?: 256) }
                "torrentFiles" -> work(result) {
                    torrents(this).files(call.argument("key"), call.argument("magnet"), 60_000)
                }
                "torrentWarm" -> work(result) { torrents(this).warm() }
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

    private fun permission(result: MethodChannel.Result) {
        val media = if (Build.VERSION.SDK_INT < 33) Manifest.permission.READ_EXTERNAL_STORAGE else Manifest.permission.READ_MEDIA_AUDIO
        if (has(media)) return result.success(true)
        if (asked != null) return result.success(false)
        val names = mutableListOf(media)
        if (Build.VERSION.SDK_INT >= 33) names += Manifest.permission.POST_NOTIFICATIONS
        asked = result
        requestPermissions(names.toTypedArray(), ASK)
    }

    override fun onRequestPermissionsResult(code: Int, names: Array<out String>, grants: IntArray) {
        super.onRequestPermissionsResult(code, names, grants)
        if (code != ASK) return
        asked?.success(grants.isNotEmpty() && grants[0] == PackageManager.PERMISSION_GRANTED)
        asked = null
    }

    /** Wi-Fi saves power by sleeping between packets, which a stream cannot use. */
    private fun awake(on: Boolean) {
        val lock = wifi ?: applicationContext.getSystemService(WifiManager::class.java)?.createWifiLock(
            if (Build.VERSION.SDK_INT >= 29) WifiManager.WIFI_MODE_FULL_LOW_LATENCY
            else @Suppress("DEPRECATION") WifiManager.WIFI_MODE_FULL_HIGH_PERF, "sablja:stream")?.apply { setReferenceCounted(false) } ?: return
        wifi = lock
        if (on) lock.acquire() else lock.release()
    }

    // ---- files the user picks

    private fun pick(result: MethodChannel.Result, code: Int, ask: Intent) {
        picking?.success(null)
        picking = result
        try {
            startActivityForResult(ask, code)
        } catch (e: android.content.ActivityNotFoundException) {
            picking = null
            result.error("failed", "This phone has no file picker", null)
        }
    }

    override fun onActivityResult(code: Int, outcome: Int, data: Intent?) {
        super.onActivityResult(code, outcome, data)
        if (code != PICK && code != VIDEOS && code != FOLDER) return
        val result = picking ?: return
        picking = null
        if (outcome != Activity.RESULT_OK || data == null) return result.success(null)
        if (code == VIDEOS) return work(result) {
            val all = data.clipData?.let { c -> (0 until c.itemCount).map { c.getItemAt(it).uri } } ?: listOfNotNull(data.data)
            all.filter { keep(it) }.map { mapOf("uri" to "$it", "name" to nameOf(it), "grant" to "$it") }
        }
        val uri = data.data ?: return result.success(null)
        if (code == FOLDER) return work(result) { inFolder(uri) }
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

    /** The right to read it also after a restart. A phone has room for a few hundred of them. */
    private fun keep(uri: Uri) = try {
        contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        true
    } catch (e: SecurityException) {
        false
    }

    private fun forget(grant: String) = runCatching {
        contentResolver.releasePersistableUriPermission(Uri.parse(grant), Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }.let { }

    private fun nameOf(uri: Uri): String =
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) it.getString(0) else null }
            ?: uri.lastPathSegment ?: "Video"

    /** The videos of a folder and of those in it; one right covers all of them. */
    private fun inFolder(tree: Uri): List<Map<String, String>> {
        if (!keep(tree)) throw IllegalStateException("The phone does not let the app keep this folder")
        val out = ArrayList<Map<String, String>>()
        fun look(id: String, folder: String, depth: Int) {
            val inside = ArrayList<Pair<String, String>>()
            contentResolver.query(
                DocumentsContract.buildChildDocumentsUriUsingTree(tree, id),
                arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_MIME_TYPE),
                null, null, null
            )?.use { c ->
                while (c.moveToNext()) {
                    val child = c.getString(0)
                    val name = c.getString(1) ?: continue
                    val type = c.getString(2) ?: ""
                    if (type == DocumentsContract.Document.MIME_TYPE_DIR) inside += child to name
                    else if (out.size < MOST && (type.startsWith("video/") || VIDEO.matches(name)))
                        out += mapOf("uri" to "${DocumentsContract.buildDocumentUriUsingTree(tree, child)}", "name" to name, "folder" to folder, "grant" to "$tree")
                }
            }
            if (depth < 4) for ((child, name) in inside) look(child, name, depth + 1)
        }
        val top = DocumentsContract.getTreeDocumentId(tree)
        look(top, top.substringAfterLast('/').substringAfterLast(':'), 0)
        if (out.isEmpty()) forget("$tree")
        return out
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

    private fun jpeg(picture: Bitmap?) =
        picture?.let { ByteArrayOutputStream().apply { it.compress(Bitmap.CompressFormat.JPEG, 88, this) }.toByteArray() }

    private fun still(uri: Uri, size: Int): ByteArray? {
        if (Build.VERSION.SDK_INT >= 29) runCatching { contentResolver.loadThumbnail(uri, Size(size, size), null) }.getOrNull()?.let { return jpeg(it) }
        val look = MediaMetadataRetriever()
        return try {
            look.setDataSource(this, uri)
            jpeg(if (Build.VERSION.SDK_INT >= 27) look.getScaledFrameAtTime(-1, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, size, size) else look.frameAtTime)
        } catch (e: RuntimeException) {
            null                            // a kind the phone itself does not know
        } finally {
            look.release()
        }
    }

    private fun cover(call: MethodCall): ByteArray? {
        val id = (call.argument<Number>("id") ?: return null).toLong()
        val size = call.argument<Int>("size") ?: 256
        val picture: Bitmap? = try {
            when {
                Build.VERSION.SDK_INT >= 29 -> contentResolver.loadThumbnail(
                    ContentUris.withAppendedId(MediaStore.Audio.Albums.EXTERNAL_CONTENT_URI, id), Size(size, size), null)
                else -> contentResolver.openInputStream(ContentUris.withAppendedId(Uri.parse("content://media/external/audio/albumart"), id))
                    ?.use { BitmapFactory.decodeStream(it) }
            }
        } catch (e: java.io.IOException) {
            null                            // it has none
        }
        return jpeg(picture)
    }

    override fun onDestroy() {
        wifi?.let { if (it.isHeld) it.release() }
        if (isFinishing) torrents?.let { t ->
            t.vanish()                      // at once: the phone may end the app right after this
            Thread { t.stop() }.start()
        }
        super.onDestroy()
    }
}
