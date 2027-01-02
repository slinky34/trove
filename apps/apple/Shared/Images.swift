import ImageIO
import MediaPlayer
import SwiftUI
import TroveKit

/// Loads covers and pages with the sign-in in a header, never in the address.
actor ImageLoader {
    static let shared = ImageLoader()
    private final class Box { let image: CGImage; init(_ i: CGImage) { image = i } }
    private let cache: NSCache<NSString, Box> = { let c = NSCache<NSString, Box>(); c.totalCostLimit = 160 << 20; return c }()
    private var running: [String: Task<CGImage, Error>] = [:]

    /// A long webtoon strip kept to `maxPixels` would come out a few hundred pixels wide. With `stripWidth` it stays about that wide, up to what a screen can draw.
    func image(_ url: URL, client: TroveClient?, maxPixels: Int, stripWidth: Int? = nil) async throws -> CGImage {
        let key = "\(maxPixels)|\(stripWidth ?? 0)|\(url.absoluteString)"
        if let hit = cache.object(forKey: key as NSString) { return hit.image }
        if let task = running[key] { return try await task.value }
        let task = Task.detached(priority: .userInitiated) { () throws -> CGImage in
            let data = url.isFileURL ? try Data(contentsOf: url) : try await Self.fetch(url, client)
            guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { throw TroveError.http(415, "That picture can't be shown.") }
            var maxPixels = maxPixels
            if let stripWidth, let p = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
               let w = p[kCGImagePropertyPixelWidth] as? Int, let h = p[kCGImagePropertyPixelHeight] as? Int, w > 0, h > w * 2 { maxPixels = max(maxPixels, min(8192, stripWidth * h / w)) }
            guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                      kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                      kCGImageSourceShouldCacheImmediately: true, kCGImageSourceThumbnailMaxPixelSize: maxPixels] as CFDictionary)
            else { throw TroveError.http(415, "That picture can't be shown.") }
            return image
        }
        running[key] = task
        defer { running[key] = nil }
        let image = try await task.value
        cache.setObject(Box(image), forKey: key as NSString, cost: image.bytesPerRow * image.height)
        return image
    }

    private static func fetch(_ url: URL, _ client: TroveClient?) async throws -> Data {
        guard let client else { throw TroveError.signedOut }
        let request = try await client.authorized(url)
        let (data, response) = try await imageSession.data(for: request)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else { throw TroveError.http(code, "The picture didn't load (\(code)).") }
        return data
    }
    private static let imageSession = TroveClient.makeSession()
}

func nowPlayingArtwork(_ data: Data) -> MPMediaItemArtwork? {
    #if os(macOS)
    guard let i = NSImage(data: data) else { return nil }
    #else
    guard let i = UIImage(data: data) else { return nil }
    #endif
    // Called on the system's own queue, so it can't belong to the main actor.
    let give: @Sendable (CGSize) -> PlatformImage = { _ in i }
    return MPMediaItemArtwork(boundsSize: i.size, requestHandler: give)
}
#if os(macOS)
typealias PlatformImage = NSImage
#else
typealias PlatformImage = UIImage
#endif

struct RemoteImage<Placeholder: View>: View {
    @Environment(AppSession.self) private var session
    let url: URL?
    var maxPixels = 600
    @ViewBuilder var placeholder: () -> Placeholder
    @State private var image: CGImage?

    var body: some View {
        ZStack {
            if let image { Image(decorative: image, scale: 1).resizable().scaledToFill().transition(.opacity) } else { placeholder() }
        }
        .task(id: url) {
            image = nil
            guard let url else { return }
            // A slow server or a dropped connection shouldn't leave a cover blank for good.
            for wait in [0, 1, 4] {
                if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
                if Task.isCancelled { return }
                do {
                    let loaded = try await ImageLoader.shared.image(url, client: session.client, maxPixels: maxPixels)
                    // One that arrives late belongs to what was shown before.
                    if !Task.isCancelled { image = loaded }
                    return
                }
                catch TroveError.http(let code, _) where code == 404 || code == 415 { return }
                catch {}
            }
        }
    }
}

/// A cover, or one made from the title when there isn't any.
struct Cover: View {
    @Environment(AppSession.self) private var session
    let url: URL?
    let title: String
    let ratio: CGFloat
    var radius: CGFloat = 8
    var maxPixels = 600

    static func url(_ item: Item, _ session: AppSession) -> URL? {
        // A chapter's own cover is only its first page, and one read online has none: show the story's.
        if let series = item.comicSeriesId, !session.offline, let client = session.client { return client.seriesCoverURL(series) }
        return session.downloads.cover(item.id) ?? (item.hasCover ? session.client?.coverURL(item.id, width: 600) : nil)
    }

    private var tint: Color {
        let h = title.unicodeScalars.reduce(7) { ($0 &* 31 &+ Int($1.value)) & 0xFFFF }
        return Color(hue: Double(h % 360) / 360, saturation: 0.45, brightness: 0.42)
    }

    var body: some View {
        Color.clear.aspectRatio(ratio, contentMode: .fit)
            .overlay {
                RemoteImage(url: url, maxPixels: maxPixels) {
                    ZStack {
                        LinearGradient(colors: [tint, tint.opacity(0.65)], startPoint: .top, endPoint: .bottom)
                        Text(title).font(.system(.callout, design: .serif, weight: .semibold)).multilineTextAlignment(.center)
                            .foregroundStyle(.white).minimumScaleFactor(0.6).padding(8)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
            .overlay { RoundedRectangle(cornerRadius: radius, style: .continuous).strokeBorder(.white.opacity(0.1)) }
            .accessibilityHidden(true)
    }
}
