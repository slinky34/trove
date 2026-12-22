"""Writes Trove.xcodeproj. Run after changing build settings: python3 Tools/make_project.py"""
import os, sys
VERSION, BUILD = "1.4.0", "11"
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
n = [0]
def uid():
    n[0] += 1
    return f"B1{n[0]:022X}"
objs = []
def obj(isa, body, i=None):
    i = i or uid(); objs.append(f"\t\t{i} = {{isa = {isa}; {body}}};"); return i
def lst(xs): return "(" + "".join(x + ", " for x in xs) + ")"
def q(v): return '"' + str(v).replace('"', '\\"') + '"'
def settings(d): return "{" + " ".join(f'"{k}" = {q(v)};' for k, v in d.items()) + "}"
def configs(debug, release):
    a = obj("XCBuildConfiguration", f"name = Debug; buildSettings = {settings(debug)};")
    b = obj("XCBuildConfiguration", f"name = Release; buildSettings = {settings(release)};")
    return obj("XCConfigurationList", f"buildConfigurations = {lst([a, b])}; defaultConfigurationIsVisible = 0; defaultConfigurationName = Release;")

base = dict(ALWAYS_SEARCH_USER_PATHS="NO", CLANG_ENABLE_MODULES="YES", CLANG_ENABLE_OBJC_ARC="YES", COPY_PHASE_STRIP="NO", DEAD_CODE_STRIPPING="YES",
            DEVELOPMENT_TEAM="3YK8WN5C8L", ENABLE_USER_SCRIPT_SANDBOXING="YES", IPHONEOS_DEPLOYMENT_TARGET="17.0", MACOSX_DEPLOYMENT_TARGET="14.0",
            TVOS_DEPLOYMENT_TARGET="17.0", SWIFT_VERSION="5.0", MARKETING_VERSION=VERSION, CURRENT_PROJECT_VERSION=BUILD, CODE_SIGN_STYLE="Automatic",
            GENERATE_INFOPLIST_FILE="YES", ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME="AccentColor", INFOPLIST_KEY_CFBundleDisplayName="Trove",
            INFOPLIST_KEY_NSLocalNetworkUsageDescription="Trove connects to your Trove server on your home network.")
debug = dict(base, DEBUG_INFORMATION_FORMAT="dwarf", ENABLE_TESTABILITY="YES", ONLY_ACTIVE_ARCH="YES", SWIFT_ACTIVE_COMPILATION_CONDITIONS="DEBUG", SWIFT_OPTIMIZATION_LEVEL="-Onone", GCC_OPTIMIZATION_LEVEL="0")
release = dict(base, DEBUG_INFORMATION_FORMAT="dwarf-with-dsym", SWIFT_COMPILATION_MODE="wholemodule")
app = {"PRODUCT_NAME": "Trove", "PRODUCT_BUNDLE_IDENTIFIER": "com.omiegfx.trove", "INFOPLIST_FILE": "Config/Trove-Info.plist", "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon",
       "SDKROOT": "auto", "SUPPORTED_PLATFORMS": "iphoneos iphonesimulator macosx", "SUPPORTS_MACCATALYST": "NO", "SUPPORTS_MAC_DESIGNED_FOR_IPHONE_IPAD": "NO",
       "TARGETED_DEVICE_FAMILY": "1,2", "ENABLE_HARDENED_RUNTIME": "YES", "CODE_SIGN_ENTITLEMENTS[sdk=macosx*]": "Config/Trove-macOS.entitlements",
       # Apple has to grant CarPlay to the account before a phone build can carry it. Then this can cover iphone* too.
       "CODE_SIGN_ENTITLEMENTS[sdk=iphonesimulator*]": "Config/Trove-CarPlay.entitlements",
       "INFOPLIST_KEY_LSApplicationCategoryType": "public.app-category.books", "INFOPLIST_KEY_UILaunchScreen_Generation[sdk=iphone*]": "YES",
       "INFOPLIST_KEY_UISupportedInterfaceOrientations_iPad": "UIInterfaceOrientationPortrait UIInterfaceOrientationPortraitUpsideDown UIInterfaceOrientationLandscapeLeft UIInterfaceOrientationLandscapeRight",
       "INFOPLIST_KEY_UISupportedInterfaceOrientations_iPhone": "UIInterfaceOrientationPortrait UIInterfaceOrientationLandscapeLeft UIInterfaceOrientationLandscapeRight",
       "LD_RUNPATH_SEARCH_PATHS": "@executable_path/Frameworks", "LD_RUNPATH_SEARCH_PATHS[sdk=macosx*]": "@executable_path/../Frameworks"}
# Same bundle id as the phone app, so one purchase record covers every device.
tv = {"PRODUCT_NAME": "Trove", "PRODUCT_MODULE_NAME": "TroveTV", "PRODUCT_BUNDLE_IDENTIFIER": "com.omiegfx.trove", "INFOPLIST_FILE": "Config/TroveTV-Info.plist",
      "ASSETCATALOG_COMPILER_APPICON_NAME": "App Icon & Top Shelf Image", "SDKROOT": "appletvos", "SUPPORTED_PLATFORMS": "appletvos appletvsimulator", "TARGETED_DEVICE_FAMILY": "3",
      "INFOPLIST_KEY_UILaunchScreen_Generation": "YES", "INFOPLIST_KEY_UIApplicationSceneManifest_Generation": "YES", "INFOPLIST_KEY_UIUserInterfaceStyle": "Automatic",
      "LD_RUNPATH_SEARCH_PATHS": "@executable_path/Frameworks"}

widgets = {"PRODUCT_NAME": "TroveWidgets", "PRODUCT_BUNDLE_IDENTIFIER": "com.omiegfx.trove.widgets", "INFOPLIST_FILE": "Config/TroveWidgets-Info.plist", "SDKROOT": "auto",
           "SUPPORTED_PLATFORMS": "iphoneos iphonesimulator macosx", "SUPPORTS_MACCATALYST": "NO", "SUPPORTS_MAC_DESIGNED_FOR_IPHONE_IPAD": "NO", "TARGETED_DEVICE_FAMILY": "1,2",
           "ENABLE_HARDENED_RUNTIME": "YES", "SKIP_INSTALL": "YES", "APPLICATION_EXTENSION_API_ONLY": "YES", "ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME": "",
           # The app's own keychain group, so a widget can use its sign-in.
           "CODE_SIGN_ENTITLEMENTS": "Config/TroveWidgets-iOS.entitlements", "CODE_SIGN_ENTITLEMENTS[sdk=macosx*]": "Config/TroveWidgets-macOS.entitlements",
           "LD_RUNPATH_SEARCH_PATHS": "@executable_path/Frameworks @executable_path/../../Frameworks",
           "LD_RUNPATH_SEARCH_PATHS[sdk=macosx*]": "@executable_path/../Frameworks @executable_path/../../../../Frameworks"}

pkg = obj("XCLocalSwiftPackageReference", "relativePath = TroveKit;")
kitref = obj("PBXFileReference", 'lastKnownFileType = wrapper; path = TroveKit; sourceTree = "<group>";')
shared = obj("PBXFileSystemSynchronizedRootGroup", 'path = Shared; sourceTree = "<group>";')
config = obj("PBXFileSystemSynchronizedRootGroup", 'path = Config; sourceTree = "<group>";')
targets, products, groups = [], [], []
rootid, embed = uid(), None
for name, folder, conf in (("TroveWidgets", "TroveWidgets", widgets), ("Trove", "Trove", app), ("TroveTV", "TroveTV", tv)):
    ext = name == "TroveWidgets"
    if not any(f.endswith(".swift") for f in os.listdir(folder)): continue
    group = obj("PBXFileSystemSynchronizedRootGroup", f'path = {folder}; sourceTree = "<group>";')
    product = obj("PBXFileReference", f'explicitFileType = {'"wrapper.app-extension"' if ext else "wrapper.application"}; includeInIndex = 0; path = {name}.{"appex" if ext else "app"}; sourceTree = BUILT_PRODUCTS_DIR;')
    dep = obj("XCSwiftPackageProductDependency", "productName = TroveKit;")
    bf = obj("PBXBuildFile", f"productRef = {dep};")
    phases = [obj("PBXSourcesBuildPhase", "buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0;"),
              obj("PBXFrameworksBuildPhase", f"buildActionMask = 2147483647; files = ({bf}, ); runOnlyForDeploymentPostprocessing = 0;"),
              obj("PBXResourcesBuildPhase", "buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0;")]
    deps = []
    if name == "Trove":
        product_ref, target_ref = embed
        f = obj("PBXBuildFile", f"fileRef = {product_ref}; settings = {{ATTRIBUTES = (RemoveHeadersOnCopy, ); }};")
        phases.append(obj("PBXCopyFilesBuildPhase", f'name = "Embed Widgets"; buildActionMask = 2147483647; dstPath = ""; dstSubfolderSpec = 13; files = ({f}, ); runOnlyForDeploymentPostprocessing = 0;'))
        proxy = obj("PBXContainerItemProxy", f"containerPortal = {rootid}; proxyType = 1; remoteGlobalIDString = {target_ref}; remoteInfo = TroveWidgets;")
        deps = [obj("PBXTargetDependency", f"target = {target_ref}; targetProxy = {proxy};")]
    targets.append((name, obj("PBXNativeTarget", f'name = {name}; productName = {name}; productType = "com.apple.product-type.{"app-extension" if ext else "application"}"; productReference = {product}; buildConfigurationList = {configs(conf, conf)}; buildPhases = {lst(phases)}; buildRules = (); dependencies = {lst(deps)}; fileSystemSynchronizedGroups = {lst([group] if ext else [group, shared])}; packageProductDependencies = ({dep}, );')))
    if ext: embed = product, targets[-1][1]
    products.append(product); groups.append(group)
pg = obj("PBXGroup", f'name = Products; children = {lst(products)}; sourceTree = "<group>";')
main = obj("PBXGroup", f'children = {lst(groups + [shared, kitref, config, pg])}; sourceTree = "<group>";')
root = obj("PBXProject", f'attributes = {{BuildIndependentTargetsInParallel = 1; LastUpgradeCheck = 2730; }}; buildConfigurationList = {configs(debug, release)}; developmentRegion = en; hasScannedForEncodings = 0; knownRegions = (en, Base, ); mainGroup = {main}; packageReferences = ({pkg}, ); preferredProjectObjectVersion = 77; productRefGroup = {pg}; projectDirPath = ""; projectRoot = ""; targets = {lst(t for _, t in targets)};', rootid)
os.makedirs("Trove.xcodeproj/xcshareddata/xcschemes", exist_ok=True)
open("Trove.xcodeproj/project.pbxproj", "w").write("// !$*UTF8*$!\n{\n\tarchiveVersion = 1;\n\tclasses = {};\n\tobjectVersion = 77;\n\tobjects = {\n" + "\n".join(objs) + f"\n\t}};\n\trootObject = {root};\n}}\n")
for name, t in targets:
    if name == "TroveWidgets": continue
    ref = f'<BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{t}" BuildableName="{name}.app" BlueprintName="{name}" ReferencedContainer="container:Trove.xcodeproj"/>'
    open(f"Trove.xcodeproj/xcshareddata/xcschemes/{name}.xcscheme", "w").write(f'''<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="2730" version="1.7">
  <BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES"><BuildActionEntries><BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">{ref}</BuildActionEntry></BuildActionEntries></BuildAction>
  <LaunchAction buildConfiguration="Debug" launchStyle="0" useCustomWorkingDirectory="NO" ignoresPersistentStateOnLaunch="NO" debugDocumentVersioning="YES" allowLocationSimulation="YES"><BuildableProductRunnable runnableDebuggingMode="0">{ref}</BuildableProductRunnable></LaunchAction>
  <ArchiveAction buildConfiguration="Release" revealArchiveInOrganizer="YES"/>
</Scheme>
''')
print("wrote", [n for n, _ in targets])
