package com.omiegfx.trove

/**
 * Where each file of a chosen folder goes. A folder of chapters is one series, a folder of
 * tracks one audiobook, and a folder of those folders is many. The same rules are in
 * `web/src/lib/folderPlan.ts` and the Apple apps' `FolderPlan.swift`.
 */
object FolderPlan {
    data class Place(val group: String, val name: String)

    fun accepts(name: String, type: MediaType): Boolean {
        val known = when (type) {
            MediaType.COMIC -> setOf("cbz", "cbr", "cb7", "zip")
            MediaType.AUDIOBOOK -> setOf("m4b", "m4a", "mp3", "flac", "ogg", "opus", "aac", "wav")
            // Notes that come with books are often .txt, so those are only taken when picked by hand.
            else -> setOf("epub", "kepub", "pdf", "mobi", "azw3", "azw", "fb2", "djvu")
        }
        return !name.startsWith(".") && name.substringAfterLast('.', "").lowercase() in known
    }

    /** Each of `files` is the folders under the chosen one, then the file's own name. */
    fun places(files: List<List<String>>, chosen: String, type: MediaType, typed: String = ""): List<Place> {
        if (type != MediaType.COMIC && type != MediaType.AUDIOBOOK) return files.map { Place("", it.last()) }
        val part = Regex(if (type == MediaType.COMIC) """(volumes|chapters|(vol(ume)?|season|chapters?|ch|part)\W*\d.*)""" else """(cd|dis[ck]|part)\W*\d+""", RegexOption.IGNORE_CASE)
        // Which story each is in, and any "CD 1" or "Volume 2" folders passed on the way.
        val split = files.map { f ->
            val story = (listOf(chosen) + f.dropLast(1)).toMutableList(); val parts = ArrayDeque<String>()
            while (story.size > 1 && part.matches(story.last())) parts.addFirst(story.removeAt(story.lastIndex))
            story.toList() to parts.toList()
        }
        val stories = split.map { it.first }.toSet(); val many = stories.any { it.size > 1 }
        val names = stories.groupingBy { it.last().lowercase() }.eachCount()
        val groups = files.zip(split) { f, (story, _) ->
            when {
                typed.isNotEmpty() -> typed
                // An M4B is a whole book, and says which one itself.
                type == MediaType.AUDIOBOOK && f.last().endsWith(".m4b", true) -> ""
                story.size == 1 -> if (many) "" else chosen
                names.getValue(story.last().lowercase()) > 1 -> story[story.lastIndex - 1] + " - " + story.last()
                else -> story.last()
            }
        }
        val seen = files.indices.groupingBy { groups[it] + "/" + files[it].last().lowercase() }.eachCount()
        return files.indices.map { i ->
            val g = groups[i]; val name = files[i].last(); val parts = split[i].second
            // Tracks numbered from 1 on every disc have to stay in order, and chapters apart.
            if (g.isNotEmpty() && parts.isNotEmpty() && (type == MediaType.AUDIOBOOK || seen.getValue(g + "/" + name.lowercase()) > 1)) Place(g, parts.joinToString(" ", transform = ::padded) + " - " + name)
            else Place(g, name)
        }
    }

    /** "CD 2" as "CD 02", so it comes before "CD 10". */
    private fun padded(s: String): String { val m = Regex("""\d+""").find(s) ?: return s; return if (m.value.length == 1) s.replaceRange(m.range, "0" + m.value) else s }
}
