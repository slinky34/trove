import SwiftUI

/// Two parts side by side, or one above the other when an iPhone Duo stands half open. Neither crosses the fold.
struct Halves<First: View, Second: View>: View {
    var share = 0.5
    @ViewBuilder var first: First
    @ViewBuilder var second: Second

    var body: some View {
        GeometryReader { g in
            let fold = Fold.active(g), size = g.size
            if let f = fold, f.width > f.height {
                VStack(spacing: f.height) {
                    first.frame(width: size.width, height: max(0, f.minY))
                    second.frame(width: size.width, height: max(0, size.height - f.maxY))
                }
            } else {
                let left = fold?.minX ?? size.width * share, gap = fold?.width ?? 0
                HStack(spacing: gap) {
                    first.frame(width: max(0, left), height: size.height)
                    second.frame(width: max(0, size.width - left - gap), height: size.height)
                }
            }
        }
    }
}

enum Fold {
    /// Where the phone bends, while it's half open. Only where it really crosses this part of the screen.
    static func active(_ g: GeometryProxy) -> CGRect? {
        #if os(iOS)
        guard #available(iOS 27.1, *), let f = g.reservedRegions(kind: .division).first?.frame else { return nil }
        let (at, whole) = f.width > f.height ? (f.midY, g.size.height) : (f.midX, g.size.width)
        return at > whole / 5 && at < whole * 4 / 5 ? f : nil
        #else
        return nil
        #endif
    }
    /// Whether this is a phone that folds, flat or not.
    static func exists(_ g: GeometryProxy) -> Bool {
        #if os(iOS)
        if #available(iOS 27.1, *) { return !g.reservedRegions(kind: .division, options: .includeInactive).isEmpty }
        #endif
        return false
    }
}
