import AuthenticationServices
import SwiftUI
import TroveKit

struct SignInView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.webAuthenticationSession) private var web
    @AppStorage("server.address") private var address = ""
    /// Where Return goes next.
    private enum Box { case password, again }
    @FocusState private var box: Box?
    @State private var server: URL?
    @State private var sso: SSOConfig?
    @State private var useKey = false
    @State private var username = ""
    @State private var secret = ""
    @State private var busy = false
    @State private var problem: String?
    @State private var fresh = ""
    @State private var again = ""

    var body: some View {
        Form {
            Section {
                VStack(spacing: 14) {
                    AppMark()
                    Text("Trove").font(.largeTitle.bold())
                    Text(session.notice ?? "Your books, audiobooks, comics and music, from your own server.")
                        .foregroundStyle(.secondary).multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity).padding(.vertical, 12)
            }
            .listRowBackground(Color.clear)

            if session.choosing {
                Section {
                    SecureField("New password", text: $fresh).textContentType(.newPassword).submitLabel(.next).onSubmit { box = .again }
                    SecureField("Same password again", text: $again).textContentType(.newPassword).focused($box, equals: .again).onSubmit { Task { await choose() } }
                    Button { Task { await choose() } } label: { action("Save and continue") }
                        .disabled(busy || fresh.count < 8 || again.isEmpty).keyboardShortcut(.defaultAction)
                    Button("Cancel") { session.stopChoosing(); fresh = ""; again = ""; problem = nil }
                } header: { Text("Choose your own password") } footer: { Text("The one you were given is temporary. Use at least 8 characters.") }
            } else if let server {
                Section {
                    LabeledContent("Server", value: server.host.map { $0 + (server.port.map { ":\($0)" } ?? "") } ?? "")
                    Button("Use a different server") { self.server = nil; problem = nil }
                } footer: {
                    if server.scheme == "http" { Text("This connection isn't encrypted. That's fine at home; use an https address when you're away.") }
                }
                if let sso, sso.enabled, sso.app == true {
                    Section { Button { Task { await singleSignOn(server) } } label: { Label("Sign in with \(sso.name)", systemImage: "person.badge.key").frame(maxWidth: .infinity) } }
                }
                Section {
                    Picker("Sign in with", selection: $useKey) { Text("Password").tag(false); Text("API key").tag(true) }.pickerStyle(.segmented).labelsHidden()
                    if useKey {
                        SecureField("API key (trove_…)", text: $secret).onSubmit { Task { await signIn(server) } }
                    } else {
                        TextField("Username", text: $username).textContentType(.username).autocorrectionDisabled().submitLabel(.next).onSubmit { box = .password }
                            #if os(iOS)
                            .textInputAutocapitalization(.never)
                            #endif
                        SecureField("Password", text: $secret).textContentType(.password).focused($box, equals: .password).onSubmit { Task { await signIn(server) } }
                    }
                    Button { Task { await signIn(server) } } label: { action("Sign in") }
                        .disabled(busy || secret.isEmpty || (!useKey && username.isEmpty)).keyboardShortcut(.defaultAction)
                } footer: {
                    if useKey { Text("Make one on your server under Settings → Account → API keys.") }
                    else if sso?.enabled == true, sso?.app != true { Text("To use \(sso!.name) here, update your server to Trove 0.37, or sign in with an API key.") }
                }
            } else {
                Section {
                    TextField("Server address", text: $address, prompt: Text("192.168.1.10:11881")).autocorrectionDisabled()
                        #if os(iOS)
                        .textInputAutocapitalization(.never).keyboardType(.URL)
                        #endif
                        .onSubmit { Task { await find() } }
                    Button { Task { await find() } } label: { action("Continue") }.disabled(busy || address.isEmpty).keyboardShortcut(.defaultAction)
                } footer: { Text("The address you open Trove at in a browser.") }
            }
            if let problem { Section { Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.red) } }
        }
        .formStyle(.grouped)
        .frame(maxWidth: 520).frame(maxWidth: .infinity)
    }

    private func action(_ title: String) -> some View {
        HStack { if busy { ProgressView().controlSize(.small) }; Text(title).bold() }.frame(maxWidth: .infinity)
    }

    private func attempt(_ work: () async throws -> Void) async {
        guard !busy else { return }
        busy = true; problem = nil
        do { try await work() } catch is CancellationError {} catch let e as ASWebAuthenticationSessionError where e.code == .canceledLogin {} catch { problem = error.localizedDescription }
        busy = false
    }

    private func find() async {
        await attempt {
            guard let url = TroveClient.parseAddress(address) else { throw TroveError.badAddress }
            sso = try await TroveClient.probe(url)
            server = url
        }
    }

    private func signIn(_ server: URL) async {
        await attempt {
            let credential = useKey ? try await TroveClient.signIn(server, apiKey: secret.trimmingCharacters(in: .whitespacesAndNewlines))
                : try await TroveClient.signIn(server, username: username, password: secret)
            secret = ""
            await session.signIn(server, credential)
        }
    }

    private func choose() async {
        await attempt {
            guard fresh == again else { throw TroveError.http(400, "The two passwords aren't the same.") }
            try await session.choosePassword(fresh)
            fresh = ""; again = ""
        }
    }

    private func singleSignOn(_ server: URL) async {
        await attempt {
            let attempt = TroveClient.ssoAttempt(server)
            let back = try await web.authenticate(using: attempt.url, callbackURLScheme: "trove", preferredBrowserSession: nil)
            await session.signIn(server, try await TroveClient.finishSSO(server, attempt, callback: back))
        }
    }
}
