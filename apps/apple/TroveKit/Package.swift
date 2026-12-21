// swift-tools-version:5.9
// TroveKit: networking, sign-in, offline progress, downloads and the audio engine shared by
// every Apple client of Trove (iPhone, iPad, Mac, Apple TV). No UI lives here.
import PackageDescription

let package = Package(
    name: "TroveKit",
    platforms: [.iOS(.v17), .macOS(.v14), .tvOS(.v17)],
    products: [
        .library(name: "TroveKit", targets: ["TroveKit"]),
        .executable(name: "trove-smoke", targets: ["trove-smoke"]),
    ],
    targets: [
        .target(name: "TroveKit"),
        .executableTarget(name: "trove-smoke", dependencies: ["TroveKit"]),
        .testTarget(name: "TroveKitTests", dependencies: ["TroveKit"]),
    ]
)
