// Runs TroveKit end to end against a THROWAWAY Trove. It changes progress and requests, so it
// refuses anything that isn't on this machine.
import Foundation
import TroveKit

let args = CommandLine.arguments
guard args.count == 4, let base = TroveClient.parseAddress(args[1]), ["127.0.0.1", "localhost"].contains(base.host ?? "") else {
    print("usage: trove-smoke http://127.0.0.1:PORT user password"); exit(2)
}
var failures = 0
func check(_ name: String, _ ok: Bool) { print(ok ? "ok   \(name)" : "FAIL \(name)"); if !ok { failures += 1 } }

let sso = try await TroveClient.probe(base)
check("probe", !sso.enabled)
do { _ = try await TroveClient.signIn(base, username: args[2], password: "wrong-password"); check("wrong password refused", false) }
catch { check("wrong password refused", (error as? TroveError) == .http(401, "Incorrect username or password")) }
let client = TroveClient(baseURL: base, credential: try await TroveClient.signIn(base, username: args[2], password: args[3]))
check("me", try await client.me().username == args[2])
let libs = try await client.libraries()
check("libraries", libs.count == 3 && libs.allSatisfy { $0.itemCount > 0 })
let all = try await client.items()
check("comics collapse to series", all.items.filter { $0.isSeriesCard }.count == 2)
check("search", try await client.items(q: "harbour").items.count == 2)
let series = try await client.series()
let detail = try await client.seriesDetail(series.items[0].id)
check("series order", detail.readingOrder.map(\.label) == ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"])
let comic = detail.readingOrder[0]
check("pages", try await client.pageCount(comic.id) == 8)
check("page image", try await client.data("/items/\(comic.id)/pages/0").starts(with: [0xFF, 0xD8]))
let books = try await client.items(type: .audiobook).items
let multi = try await client.audio(books.first { $0.title != "The Harbour Ledger" }!.id)
check("two tracks, one timeline", multi.tracks.count == 2 && Timeline(multi).locate(90).track == 1)
let stream = try await client.streamURL(multi.itemId, sequence: 1)
var ranged = URLRequest(url: stream); ranged.setValue("bytes=0-99", forHTTPHeaderField: "Range")
let (part, resp) = try await URLSession.shared.data(for: ranged)
check("range streaming", part.count == 100 && (resp as? HTTPURLResponse)?.statusCode == 206)
let token = try await client.accessToken()
check("token refresh", try await client.accessToken(rejecting: token).isEmpty == false)

let home = FileManager.default.temporaryDirectory.appending(path: "trove-smoke-\(UUID().uuidString)")
let box = ProgressOutbox(file: home.appending(path: "p.json"))
await box.save(comic.id, ProgressUpdate(percent: 50, page: 4, status: "reading"), with: client)
check("progress saved", try await client.progress(comic.id).page == 4)
check("continue shelf", try await client.continueItems().contains { $0.id == comic.id })
let mark = try await client.addBookmark(comic.id, locator: "page:2", title: "Page 3", percent: 28)
check("bookmark", try await client.bookmarks(comic.id).contains { $0.id == mark.id })
try await client.deleteBookmark(mark.id)
try await client.markSeries(detail.id, read: true)
check("mark series read", try await client.seriesDetail(detail.id).readCount == 4)
try await client.markSeries(detail.id, read: false)

let epub = try await client.items(type: .book).items.first { $0.formats.contains("epub") }!
let targets = [epub, books[0], try await client.item(comic.id)]
let store = await MainActor.run { Downloads(root: home.appending(path: "d")) }
await MainActor.run { for t in targets { store.start(t, client: client) } }
for _ in 0..<100 { if await MainActor.run(body: { store.saved.count == 3 }) { break }; try await Task.sleep(for: .milliseconds(100)) }
let reopened = await MainActor.run { Downloads(root: home.appending(path: "d")) }
check("downloads survive a restart", await MainActor.run { reopened.saved.count == 3 && targets.allSatisfy { reopened.file($0.id) != nil } })
check("comic kept as pages", await MainActor.run { reopened.saved[comic.id]?.pageCount == 8 && reopened.file(comic.id, sequence: 7) != nil })
try? FileManager.default.removeItem(at: home)
print(failures == 0 ? "ALL PASSED" : "\(failures) FAILED"); exit(failures == 0 ? 0 : 1)
