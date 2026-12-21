import Foundation
import Security

/// Where sign-in secrets live. Keychain in the apps, memory in tests.
public protocol Vault: Sendable {
    func read(_ key: String) -> Data?
    func write(_ data: Data?, _ key: String)
}

public struct KeychainVault: Vault {
    private let service = "com.omiegfx.trove"
    public init() {}

    private func query(_ key: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
         kSecAttrAccount as String: key, kSecUseDataProtectionKeychain as String: true]
    }

    public func read(_ key: String) -> Data? {
        var q = query(key)
        q[kSecReturnData as String] = true
        var out: AnyObject?
        return SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess ? out as? Data : nil
    }

    public func write(_ data: Data?, _ key: String) {
        SecItemDelete(query(key) as CFDictionary)
        guard let data else { return }
        var q = query(key)
        q[kSecValueData as String] = data
        // After first unlock, so audio can refresh its sign-in with the screen locked.
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }
}

public final class MemoryVault: Vault, @unchecked Sendable {
    private let lock = NSLock()
    private var values: [String: Data] = [:]
    public init() {}
    public func read(_ key: String) -> Data? { lock.withLock { values[key] } }
    public func write(_ data: Data?, _ key: String) { lock.withLock { values[key] = data } }
}
