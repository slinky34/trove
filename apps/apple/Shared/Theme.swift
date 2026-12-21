import SwiftUI
import TroveKit

/// Trove's look: near-black, white text, the ruby from the gem icon.
enum Theme {
    static let accent = Color(red: 0.98, green: 0.176, blue: 0.282)
    static let accentDeep = Color(red: 0.72, green: 0.07, blue: 0.227)
    static let gem = LinearGradient(colors: [Color(red: 1, green: 0.416, blue: 0.36), accent, accentDeep], startPoint: .topLeading, endPoint: .bottomTrailing)
}

extension MediaType {
    var label: String {
        switch self { case .book: "Books"; case .audiobook: "Audiobooks"; case .comic: "Comics"; case .podcast: "Podcasts" }
    }
    var symbol: String {
        switch self { case .book: "book.closed"; case .audiobook: "headphones"; case .comic: "book.pages"; case .podcast: "mic" }
    }
    /// Width over height of a cover.
    var coverRatio: CGFloat { isAudio ? 1 : 2 / 3 }
}

/// The gem, drawn from web/public/icon.svg.
struct GemMark: View {
    var body: some View {
        Canvas { g, size in
            let s = min(size.width, size.height) / 300
            func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: size.width / 2 + x * s, y: size.height / 2 + (y - 23) * s) }
            func fill(_ pts: [CGPoint], _ c: Color) { var path = Path(); path.addLines(pts); path.closeSubpath(); g.fill(path, with: .color(c)) }
            func tint(_ r: Double, _ gr: Double, _ b: Double) -> Color { Color(red: r / 255, green: gr / 255, blue: b / 255) }
            fill([p(-88, -92), p(88, -92), p(144, -34), p(0, 138), p(-144, -34)], .white)
            fill([p(-88, -92), p(-50, -34), p(0, -92)], tint(255, 225, 230))
            fill([p(88, -92), p(50, -34), p(0, -92)], tint(255, 208, 216))
            fill([p(-144, -34), p(-88, -92), p(-50, -34)], tint(255, 244, 246))
            fill([p(144, -34), p(88, -92), p(50, -34)], tint(255, 194, 205))
            fill([p(-50, -34), p(50, -34), p(0, 138)], tint(255, 231, 235))
            fill([p(50, -34), p(144, -34), p(0, 138)], tint(255, 179, 193))
        }
        .accessibilityHidden(true)
    }
}

struct AppMark: View {
    var size: CGFloat = 88
    var body: some View {
        GemMark().padding(size * 0.2).frame(width: size, height: size)
            .background(Theme.gem, in: RoundedRectangle(cornerRadius: size * 0.22, style: .continuous))
    }
}

func clock(_ seconds: Double) -> String {
    let t = Int(max(0, seconds.isFinite ? seconds : 0)), h = t / 3600, m = t / 60 % 60, s = t % 60
    return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%d:%02d", m, s)
}

func length(_ seconds: Double) -> String {
    Duration.seconds(seconds).formatted(.units(allowed: [.hours, .minutes], width: .abbreviated))
}

/// Descriptions arrive with HTML in them.
func plain(_ html: String) -> String {
    var s = html.replacingOccurrences(of: "(?i)<br ?/?>|</p>", with: "\n", options: .regularExpression)
        .replacingOccurrences(of: "<[^>]+>", with: "", options: .regularExpression)
    for (a, b) in [("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", "\""), ("&#39;", "'"), ("&nbsp;", " "), ("&rsquo;", "’"), ("&mdash;", "—")] {
        s = s.replacingOccurrences(of: a, with: b)
    }
    return s.replacingOccurrences(of: "\n{3,}", with: "\n\n", options: .regularExpression).trimmingCharacters(in: .whitespacesAndNewlines)
}
