import CoreImage.CIFilterBuiltins
import SwiftUI
import TroveKit

/// A code to approve on a phone or computer that's signed in, so nothing is typed with the remote.
struct TVCodePanel: View {
    @Environment(AppSession.self) private var session
    let server: URL
    let password: () -> Void
    @State private var code: TVCode?
    @State private var picture: CGImage?
    @State private var problem: String?
    @State private var round = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 30) {
            Text("Sign in with your phone or computer").font(.headline)
            if let code {
                HStack(spacing: 50) {
                    if let picture { Image(decorative: picture, scale: 1).interpolation(.none).resizable().frame(width: 260, height: 260).padding(20).background(.white, in: RoundedRectangle(cornerRadius: 24)) }
                    VStack(alignment: .leading, spacing: 16) {
                        Text(code.code).font(.system(size: 92, weight: .bold, design: .monospaced)).lineLimit(1).minimumScaleFactor(0.6).accessibilityLabel(code.code.map(String.init).joined(separator: " "))
                        Text("Scan this, or open\n\(address)").foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
                Text("You can also use Trove on your phone: Settings, then Sign in a TV.").font(.caption).foregroundStyle(.secondary)
            } else if problem == nil { ProgressView() }
            if let problem { Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.red); Button("Get a new code") { round += 1 } }
            Button("Use a password instead", action: password)
        }
        .task(id: round) { await run() }
    }

    private var address: String {
        let page = TroveClient.approvalPage(server).absoluteString
        return page.replacingOccurrences(of: "https://", with: "").replacingOccurrences(of: "http://", with: "")
    }

    private func run() async {
        code = nil; problem = nil
        do {
            while !Task.isCancelled {
                let c = try await TroveClient.newCode(server, name: TVRouter.name)
                code = c; picture = Self.qr(TroveClient.approvalPage(server, c))
                let end = Date().addingTimeInterval(TimeInterval(c.expiresIn) - 5)
                while Date() < end {
                    try await Task.sleep(for: .seconds(2))
                    do { if let credential = try await TroveClient.claim(server, c) { await session.signIn(server, credential); return } }
                    catch let e as TroveError where e.isTemporary {}
                    catch TroveError.http(410, _) { break }
                }
            }
        } catch is CancellationError {}
        catch TroveError.http(let status, _) where status == 404 || status == 405 { password() } // a server from before codes
        catch { if !Task.isCancelled { code = nil; problem = error.localizedDescription } }
    }

    private static func qr(_ url: URL) -> CGImage? {
        let f = CIFilter.qrCodeGenerator()
        f.message = Data(url.absoluteString.utf8)
        return f.outputImage.flatMap { CIContext().createCGImage($0, from: $0.extent) }
    }
}
