// Draws the app icons from Shared/Theme.swift's gem. Run through Tools/make-icons.sh.
import SwiftUI
import AppKit
@MainActor func png(_ v: some View, _ w: CGFloat, _ h: CGFloat, _ path: String, opaque: Bool = true) {
    let r = ImageRenderer(content: v.frame(width: w, height: h)); r.scale = 1; r.isOpaque = opaque
    try! NSBitmapImageRep(cgImage: r.cgImage!).representation(using: .png, properties: [:])!.write(to: URL(filePath: path))
}
@main struct Icons {
    @MainActor static func main() {
        let out = CommandLine.arguments[1]
        png(ZStack { Theme.gem; GemMark().padding(190) }, 1024, 1024, "\(out)/ios-1024.png")
        for s in [16, 32, 64, 128, 256, 512, 1024] as [CGFloat] {
            let inset = s * 0.098, body = s - inset * 2
            png(ZStack { RoundedRectangle(cornerRadius: body * 0.225, style: .continuous).fill(Theme.gem); GemMark().padding(body * 0.19) }.frame(width: body, height: body).padding(inset), s, s, "\(out)/mac-\(Int(s)).png", opaque: false)
        }
        // Apple TV: a red back layer and the gem in front, so it moves under your thumb.
        let tv = CommandLine.arguments[2]
        for (folder, sizes) in [("App Icon", [(400, 240, "1x"), (800, 480, "2x")]), ("App Icon - App Store", [(1280, 768, "1x")])] as [(String, [(CGFloat, CGFloat, String)])] {
            for (w, h, scale) in sizes {
                png(Theme.gem, w, h, "\(tv)/\(folder).imagestack/Back.imagestacklayer/Content.imageset/\(scale).png")
                png(GemMark().padding(h * 0.17), w, h, "\(tv)/\(folder).imagestack/Front.imagestacklayer/Content.imageset/\(scale).png", opaque: false)
            }
        }
        for (folder, w) in [("Top Shelf Image", 1920), ("Top Shelf Image Wide", 2320)] as [(String, CGFloat)] {
            for k in [1, 2] as [CGFloat] {
                png(ZStack { Theme.gem; HStack(spacing: 50 * k) { GemMark().frame(width: 260 * k, height: 260 * k); Text("Trove").font(.system(size: 190 * k, weight: .bold)).foregroundStyle(.white) } }, w * k, 720 * k, "\(tv)/\(folder).imageset/\(Int(k))x.png")
            }
        }
    }
}
