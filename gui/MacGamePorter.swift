// SiyaFox — GUI for porter.sh (install a Windows game / FreeArc repack as a Mac app).
import AppKit
import SwiftUI
import UniformTypeIdentifiers

let home = FileManager.default.homeDirectoryForCurrentUser
let porterHome = ProcessInfo.processInfo.environment["PORTER_HOME"].map { URL(fileURLWithPath: $0) }
    ?? home.appendingPathComponent("Library/Application Support/MacGamePorter")
let gamesDir = ProcessInfo.processInfo.environment["PORTER_GAMES"].map { URL(fileURLWithPath: $0) }
    ?? home.appendingPathComponent("Games")

func slug(_ name: String) -> String {
    let s = String(name.map { $0.isLetter || $0.isNumber ? $0 : "-" }).trimmingCharacters(in: CharacterSet(charactersIn: "-"))
    return s.isEmpty ? "game" : s.lowercased()
}

/// Resources bundled into the .app by gui/build.sh; falls back to the repo when run from source.
func resource(_ path: String) -> URL {
    if let r = Bundle.main.resourceURL?.appendingPathComponent(path), FileManager.default.fileExists(atPath: r.path) {
        return r
    }
    return URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent(path)
}

enum SourceKind: Sendable { case repack(Int), game, unknown }

func inspect(_ url: URL) -> SourceKind {
    let files = (try? FileManager.default.contentsOfDirectory(atPath: url.path)) ?? []
    let archives = files.filter { ["bin", "arc"].contains(($0 as NSString).pathExtension.lowercased()) }
    if files.contains(where: { $0.lowercased() == "setup.exe" }) && !archives.isEmpty { return .repack(archives.count) }
    let e = FileManager.default.enumerator(at: url, includingPropertiesForKeys: nil)
    while !Task.isCancelled, let file = e?.nextObject() as? URL {
        if file.pathExtension.lowercased() == "exe", file.lastPathComponent.lowercased() != "setup.exe",
           (try? file.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true { return .game }
    }
    return .unknown
}

func suggestedName(_ url: URL) -> String {
    var n = url.lastPathComponent
    for pattern in [#"\[[^\]]*\]"#, #"\([^)]*\)"#, #"(?i)\b(fitgirl|dodi|elamigos|repack|goty|v\d[\w.]*)\b"#] {
        n = n.replacingOccurrences(of: pattern, with: "", options: .regularExpression)
    }
    return n.replacingOccurrences(of: "_", with: " ").trimmingCharacters(in: .whitespacesAndNewlines.union(CharacterSet(charactersIn: "-")))
}

struct InstalledGame: Identifiable {
    let url: URL
    let tools: [String]
    let updateSource: URL?
    var id: String { url.path }
    var name: String { url.deletingPathExtension().lastPathComponent }

    init(url: URL) {
        self.url = url
        let info = url.appendingPathComponent("Contents/Info.plist")
        let data = try? Data(contentsOf: info)
        let plist = data.flatMap { try? PropertyListSerialization.propertyList(from: $0, format: nil) as? [String: Any] }
        tools = plist?["PorterTools"] as? [String] ?? []
        let dataFolder = porterHome.appendingPathComponent("games/\(slug(url.deletingPathExtension().lastPathComponent))")
        updateSource = plist?["PorterGame"] == nil && FileManager.default.fileExists(atPath: dataFolder.path)
            ? dataFolder : nil
    }

    // Finder can still show the previous icon just after an app is rebuilt.
    var image: NSImage {
        NSImage(contentsOf: url.appendingPathComponent("Contents/Resources/AppIcon.icns"))
            ?? NSWorkspace.shared.icon(forFile: url.path)
    }

    func runTool(_ tool: String) {
        if NSWorkspace.shared.runningApplications.contains(where: { $0.bundleURL == url }) {
            let alert = NSAlert()
            alert.messageText = "Quit \(name) first"
            alert.informativeText = "Close the game before opening \(tool) so it can load the new settings next time."
            alert.runModal()
            return
        }
        let config = NSWorkspace.OpenConfiguration()
        config.arguments = ["--exe", tool]
        NSWorkspace.shared.openApplication(at: url, configuration: config) { _, error in
            if let error { DispatchQueue.main.async { NSApp.presentError(error) } }
        }
    }
}

func installedGames() -> [InstalledGame] {
    let apps = (try? FileManager.default.contentsOfDirectory(at: gamesDir, includingPropertiesForKeys: nil)) ?? []
    return apps.filter { FileManager.default.fileExists(atPath: $0.appendingPathComponent("Contents/Resources/porter.conf").path) }
        .sorted { $0.lastPathComponent < $1.lastPathComponent }.map(InstalledGame.init)
}

// The backend reports cumulative output across all archives. Keep the recent
// rate separate from the longer average used for a less jumpy estimate.
struct ExtractionSample: Decodable {
    var runID: String
    var phase: String
    var updated: Double
    var elapsed: Double
    var written: Double
    var total: Double
    var resumed: Double
    var preparing: Bool
    var archiveIndex: Int?
    var archiveCount: Int?

    enum CodingKeys: String, CodingKey {
        case runID = "run_id", phase, updated, elapsed, preparing
        case written = "overall_written", total = "overall_total", resumed = "resume_bytes"
        case archiveIndex = "archive_index", archiveCount = "archive_count"
    }
}

struct ExtractionMeter {
    private var samples: [(seconds: Double, bytes: Double)] = []
    private(set) var sample: ExtractionSample?
    private(set) var rate: Double?
    private(set) var remaining: Double?
    private(set) var waiting = false

    var fraction: Double? {
        guard let s = sample, s.total > 0 else { return nil }
        return min(1, max(0, s.written / s.total))
    }

    mutating func ingest(_ s: ExtractionSample, now: Double) {
        guard s.total > 0, s.elapsed >= 0, s.written >= s.resumed, s.resumed >= 0,
              s.written <= s.total else { return }
        if let last = sample, last.runID != s.runID || last.elapsed > s.elapsed || last.written > s.written {
            self = ExtractionMeter()
        }
        waiting = now - s.updated > 20
        if waiting {
            rate = nil
            remaining = nil
            samples.removeAll()
            sample = s
            return
        }
        if sample?.elapsed == s.elapsed { return }
        sample = s
        let bytes = s.written - s.resumed
        samples.append((s.elapsed, bytes))
        while samples.count > 2 && samples[1].seconds < s.elapsed - 20 { samples.removeFirst() }
        rate = nil
        remaining = nil
        guard !s.preparing, s.phase != "verified", s.elapsed >= 2,
              !s.phase.contains(": unpacking"), bytes > 0 else { return }
        let average = bytes / s.elapsed
        if let first = samples.first, s.elapsed - first.seconds >= 3 {
            let recent = (bytes - first.bytes) / (s.elapsed - first.seconds)
            if recent > 0 { rate = recent }
        } else {
            rate = average
        }
        if rate != nil, s.elapsed >= 12, bytes >= 1_000_000, s.total > s.written {
            remaining = (s.total - s.written) / average
        }
    }

    var amount: String {
        guard let s = sample else { return "" }
        let gb = s.total >= 1e9
        let divisor = gb ? 1e9 : 1e6
        return String(format: "%.2f of %.2f %@", s.written / divisor, s.total / divisor, gb ? "GB" : "MB")
    }

    var speed: String {
        guard let rate else { return waiting ? "Processing…" : "Measuring…" }
        return rate >= 1e6 ? String(format: "%.1f MB/s", rate / 1e6) :
            String(format: "%.0f KB/s", rate / 1e3)
    }

    var estimate: String {
        guard let remaining, remaining.isFinite else { return "Estimating time…" }
        if remaining < 60 { return "Under a minute left" }
        if remaining > 7 * 86400 { return "Over a week left" }
        let step = remaining >= 3600 ? 5 : 1
        let minutes = Int(ceil(remaining / (60 * Double(step)))) * step
        let hours = minutes / 60
        let rest = minutes % 60
        let value = hours == 0 ? "\(rest) min" : rest == 0 ? "\(hours) hr" : "\(hours) hr \(rest) min"
        return "About \(value) left"
    }
}

struct ExtractionReadout: View {
    let meter: ExtractionMeter
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text(meter.amount).foregroundStyle(.secondary)
                Spacer()
                if let progress = meter.fraction {
                    Text(progress >= 1 ? "100%" : String(format: "%.1f%%", min(99.9, progress * 100)))
                        .font(.headline).foregroundStyle(.tint)
                }
            }
            ProgressView(value: meter.fraction).progressViewStyle(.linear).accessibilityLabel("Game files unpacked")
            if let s = meter.sample, !s.preparing, s.written < s.total {
                HStack(spacing: 14) {
                    Label(meter.speed, systemImage: "speedometer")
                    Label(meter.estimate, systemImage: "clock")
                        .help("Estimated time to unpack the game files. Building the app comes next.")
                    Spacer()
                    if let index = s.archiveIndex, let count = s.archiveCount {
                        Text("Archive \(index) of \(count)").foregroundStyle(.secondary)
                    }
                }.font(.callout)
            }
        }.monospacedDigit()
    }
}

@MainActor
final class PortJob: ObservableObject {
    @Published var source: URL?
    @Published var kind: SourceKind = .unknown
    @Published var name = ""
    @Published var makeDMG = false
    @Published var icon: URL?
    @Published var useStaging = false
    @Published var showLog = false
    @Published var dropTargeted = false
    @Published var running = false
    @Published var finished = false
    @Published var failed = false
    @Published var phase = ""
    @Published var checking = false
    @Published var cancelling = false
    private var scan: Task<SourceKind, Never>?
    @Published var meter = ExtractionMeter()
    private var runID = ""
    @Published var log: [String] = []
    @Published var games = [InstalledGame]()
    private var libraryScan: Task<Void, Never>?

    // Scanning a custom library can block on an external drive or a permission dialog.
    func refreshGames() {
        libraryScan?.cancel()
        libraryScan = Task { [weak self] in
            let current = await Task.detached(priority: .userInitiated) { installedGames() }.value
            guard !Task.isCancelled else { return }
            self?.games = current
        }
    }

    private var process: Process?
    private var timer: Timer?

    var innoextractMissing: Bool {
        if case .repack = kind {
            return ![resource("tools/innoextract").path,
                      "/opt/homebrew/bin/innoextract",
                      "/usr/local/bin/innoextract"].contains { FileManager.default.fileExists(atPath: $0) }
        }
        return false
    }

    var validSource: Bool {
        guard source != nil, !checking else { return false }
        if case .unknown = kind { return false }
        return true
    }

    var nameError: String? {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return "Enter a game name." }
        if trimmed.contains("/") || trimmed.contains(":") || trimmed.hasPrefix(".") {
            return "Use a name without slashes, colons or leading dots."
        }
        return nil
    }

    func reset() {
        guard !running else { return }
        scan?.cancel()
        checking = false
        source = nil
        kind = .unknown
        name = ""
        icon = nil
        useStaging = false
        makeDMG = false
        finished = false
        failed = false
        meter = ExtractionMeter()
        phase = ""
        log = []
        showLog = false
    }

    func choose(_ url: URL, updating game: InstalledGame? = nil) {
        guard !running else { return }
        reset()
        source = url
        name = game?.name ?? suggestedName(url)
        checking = true
        // Large folders and external drives can take time. Ignore an older scan
        // if the player changes folders before it finishes.
        let task = Task.detached(priority: .userInitiated) { inspect(url) }
        scan = task
        Task { [weak self] in
            let result = await task.value
            guard !task.isCancelled, let self else { return }
            self.kind = result
            self.checking = false
            switch result {
            case .repack(let count):
                self.phase = "\(count) game archive\(count == 1 ? "" : "s") found"
            case .game:
                self.phase = game == nil ? "Windows game folder" : "Quit the game before updating its app."
            case .unknown:
                self.phase = "Choose the whole game folder, including its .exe file."
            }
        }
    }

    func start() {
        guard let source, validSource, nameError == nil, !running, !finished, !innoextractMissing else { return }
        name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        var args = [resource("porter-src/porter.sh").path, "install", source.path, "--name", name]
        if makeDMG { args.append("--dmg") }
        if let icon { args += ["--icon", icon.path] }
        if useStaging { args += ["--game-runtime", "staging"] }
        p.arguments = args
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PORTER_TOOLS"] = resource("tools").path
        env["PYTHONUNBUFFERED"] = "1"
        runID = UUID().uuidString
        env["PORTER_RUN_ID"] = runID
        let system = ProcessInfo.processInfo
        if system.isLowPowerModeEnabled || system.thermalState == .serious || system.thermalState == .critical {
            env["PORTER_CONSERVE"] = "1"
        }
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            guard !data.isEmpty, let text = String(data: data, encoding: .utf8) else { return }
            Task { @MainActor in self?.append(text) }
        }
        p.terminationHandler = { [weak self] proc in
            Task { @MainActor in self?.ended(proc.terminationStatus) }
        }
        log = []; running = true; finished = false; failed = false
        meter = ExtractionMeter()
        phase = "Preparing your game…"
        do { try p.run() } catch { append("could not start porter: \(error)\n"); ended(1); return }
        process = p
        let status = porterHome.appendingPathComponent("work/\(slug(name))/status.json")
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.poll(status) }
        }
    }

    func cancel() {
        cancelling = true
        meter = ExtractionMeter()
        process?.terminate()        // porter forwards SIGTERM to every decoder in its process group
        phase = "Cancelling…"
    }

    private func append(_ text: String) {
        for line in text.split(separator: "\n", omittingEmptySubsequences: true) {
            log.append(String(line))
            guard running, !cancelling, line.hasPrefix("[porter] ") else { continue }
            let message = line.dropFirst(9)
            if message.hasPrefix("verified ") || message.hasPrefix("engine:") ||
                message.hasPrefix("creating DMG") || message.hasPrefix("assembling app bundle") {
                finishExtraction()
                phase = "Preparing your Mac app…"
            }
            if message.hasPrefix("checking archive dependencies") { phase = "Checking the installer files…" }
            else if message.hasPrefix("preparing unpacking tools") { phase = "Preparing the tools to unpack your game…" }
            else if message.hasPrefix("copying game") { phase = "Copying game files…" }
            else if message.hasPrefix("downloading") { phase = "Downloading support files…" }
            else if message.hasPrefix("unpacking") { phase = "Unpacking support files…" }
            else if message.hasPrefix("creating DMG") { phase = "Creating the disk image…" }
            else if message.hasPrefix("engine:") { phase = "Building your Mac app…" }
        }
        if log.count > 2000 { log.removeFirst(log.count - 2000) }
    }

    private func poll(_ url: URL) {
        guard running, !cancelling, !runID.isEmpty, let data = try? Data(contentsOf: url),
              let sample = try? JSONDecoder().decode(ExtractionSample.self, from: data),
              sample.runID == runID else { return }
        if sample.phase == "verified" {
            finishExtraction()
            phase = "Preparing your Mac app…"
            return
        }
        meter.ingest(sample, now: Date().timeIntervalSince1970)
        phase = sample.preparing ? "Preparing the unpacking tools…" :
            (meter.waiting ? "Working on a large block…" : "Unpacking your game…")
    }

    private func finishExtraction() {
        runID = ""
        timer?.invalidate()
        timer = nil
        meter = ExtractionMeter()
    }

    private func ended(_ code: Int32) {
        finishExtraction()
        cleanUpPipe()
        running = false
        process = nil
        refreshGames()
        if code == 0 {
            showLog = false
            finished = true
            phase = "Ready to play"
        } else if cancelling {
            phase = "Cancelled. You can try again when you’re ready."
        } else {
            failed = true
            if log.contains(where: { $0.contains("Missing unpacking tool:") }) {
                phase = "An unpacking tool is missing. Choose the folder with the installer and all its archives."
            } else if log.contains(where: { $0.contains("Circular unpacking dependency") || $0.contains("Ambiguous unpacking tool:") }) {
                phase = "These archives can’t be unpacked together. Choose a single complete installer folder."
            } else if log.contains(where: { $0.hasPrefix("The game is incomplete.") }) {
                phase = "This installer builds extra game files after unpacking, which SiyaFox can’t do yet."
            } else {
                phase = "Couldn’t finish the port. Check the log for details."
            }
        }
        cancelling = false
    }

    private func cleanUpPipe() {
        (process?.standardOutput as? Pipe)?.fileHandleForReading.readabilityHandler = nil
    }

    var appURL: URL { gamesDir.appendingPathComponent("\(name).app") }
}

private let ink = Color(red: 0.045, green: 0.13, blue: 0.29)
private let ocean = Color(red: 0.08, green: 0.32, blue: 0.86)
private let guide = URL(string: "https://karmsakha.github.io/mac-game-porter/#quick-start")!

struct ContentView: View {
    @StateObject private var job = PortJob()
    @State private var moreOptions = false
    @State private var query = ""
    @State private var invalidDrop = false
    @Environment(\.scenePhase) private var scene

    private var visibleGames: [InstalledGame] {
        let search = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let matches = job.games.filter { search.isEmpty || $0.name.localizedCaseInsensitiveContains(search) }
        guard job.finished, let newest = matches.first(where: { $0.url.path == job.appURL.path }) else { return matches }
        return [newest] + matches.filter { $0.id != newest.id }
    }

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    banner.id("banner")
                    if job.source != nil && !job.running && !job.finished { setup }
                    if job.running || job.finished || job.failed || !job.log.isEmpty { activity }
                    library
                }
                .padding(22)
            }
            .onChange(of: job.source) { _, _ in reader.scrollTo("banner", anchor: .top) }
            .onChange(of: job.running) { _, _ in reader.scrollTo("banner", anchor: .top) }
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .frame(minWidth: 650, minHeight: 520)
        .onChange(of: job.source) { _, _ in moreOptions = false }
        .onChange(of: job.finished) { _, ready in if ready { query = "" } }
        .onChange(of: scene, initial: true) { previous, phase in
            if previous == phase || phase == .active { job.refreshGames() }
        }
        .onDrop(of: [.fileURL], isTargeted: $job.dropTargeted) { providers in
            guard !job.running, let item = providers.first else { return false }
            _ = item.loadObject(ofClass: URL.self) { url, _ in
                Task { @MainActor in
                    guard let url, (try? url.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true else {
                        invalidDrop = true
                        return
                    }
                    job.choose(url)
                }
            }
            return true
        }
        .alert("Drop a game folder", isPresented: $invalidDrop) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("Select the folder containing the Windows game and its data files.")
        }
    }

    private var banner: some View {
        let intro = job.source == nil
        let height: CGFloat = intro ? 210 : 132
        let shape = RoundedRectangle(cornerRadius: 19, style: .continuous)
        let sky = Color(red: 0.535, green: 0.862, blue: 1)
        return VStack(alignment: .leading, spacing: intro ? 11 : 7) {
            Text(job.finished ? "Ready to play" : job.running ? "Creating your app" : intro ? "Add a Windows game" : "Set up your game")
                .font(.system(size: intro ? 28 : 23, weight: .bold, design: .rounded))
                .accessibilityAddTraits(.isHeader)
            if let source = job.source {
                Label(job.running || job.finished ? job.name : source.lastPathComponent,
                      systemImage: job.running || job.finished ? "gamecontroller.fill" : "folder.fill")
                    .lineLimit(1).truncationMode(.middle).help(source.path)
            } else {
                Text("Drop your game folder here to turn it\ninto a Mac app.")
                    .font(.system(size: 15, weight: .medium)).lineSpacing(2)
            }
            if !job.running {
                HStack(spacing: 14) {
                    if job.finished {
                        Button { job.reset() } label: { Label("Add Another Game", systemImage: "plus") }
                            .buttonStyle(PrimaryAction())
                    } else {
                        Button { pickFolder() } label: {
                            Label(intro ? "Choose Folder…" : "Change Folder…", systemImage: "folder.fill")
                                .fontWeight(.semibold)
                        }
                        .buttonStyle(PrimaryAction(large: intro))
                        .keyboardShortcut("o")
                        if !intro {
                            Button("Clear") { job.reset() }.buttonStyle(.plain).help("Remove this selection")
                        }
                    }
                }
                .padding(.top, intro ? 5 : 2)
            }
        }
        .foregroundStyle(ink)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.leading, 26).padding(.trailing, height * 0.95)
        .frame(height: height)
        .background(alignment: .trailing) {
            Image(nsImage: NSImage(contentsOf: resource("valley.webp")) ?? NSImage())
                .resizable().interpolation(.none).scaledToFit().frame(height: height)
                .overlay(LinearGradient(stops: [
                    .init(color: sky, location: 0), .init(color: sky, location: 0.13),
                    .init(color: sky.opacity(0), location: 0.55)
                ], startPoint: .leading, endPoint: .trailing))
        }
        .background(sky)
        .clipShape(shape)
        .overlay {
            if job.dropTargeted && !job.running {
                shape.fill(ink.opacity(0.9))
                    .overlay(Label("Drop your game folder", systemImage: "folder.badge.plus")
                        .font(.title2.bold()).foregroundStyle(.white))
            }
        }
    }

    @ViewBuilder private var setup: some View {
        if job.checking {
            HStack { ProgressView().controlSize(.small); Text("Checking your folder…") }
        } else if !job.validSource || job.innoextractMissing {
            Label(job.innoextractMissing ? "Download the full SiyaFox app to unpack this game." : job.phase,
                  systemImage: "exclamationmark.triangle.fill").foregroundStyle(.primary)
        } else {
            VStack(alignment: .leading, spacing: 13) {
                HStack(spacing: 16) {
                    if let url = job.icon, let image = NSImage(contentsOf: url) {
                        Image(nsImage: image).resizable().scaledToFit().frame(width: 56, height: 56)
                            .accessibilityLabel("Custom icon")
                    } else {
                        Image(systemName: "gamecontroller.fill").font(.system(size: 28))
                            .foregroundStyle(.blue).frame(width: 56, height: 56)
                            .background(.blue.opacity(0.11), in: RoundedRectangle(cornerRadius: 13))
                            .accessibilityHidden(true)
                    }
                    VStack(alignment: .leading, spacing: 5) {
                        Text("Game name").font(.headline)
                        TextField("Game name", text: $job.name).labelsHidden().controlSize(.large)
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        Text(job.icon == nil ? "Automatic icon" : "Custom icon").font(.headline)
                        HStack {
                            Button("Choose Image…") { pickIcon() }
                            if job.icon != nil { Button("Reset") { job.icon = nil } }
                        }
                    }
                }
                if job.games.contains(where: { slug($0.name) == slug(job.name) }) {
                    Label("This name uses an existing game’s files. Choose a different name for a new game.",
                          systemImage: "info.circle").foregroundStyle(.secondary)
                }
                Divider()
                DisclosureGroup("More Options", isExpanded: $moreOptions) {
                    VStack(alignment: .leading, spacing: 9) {
                        Picker("Game runtime", selection: $job.useStaging) {
                            Text("Game Porting Toolkit · D3DMetal").tag(false)
                            Text("Wine Staging · Compatibility").tag(true)
                        }
                        .fixedSize()
                        Text(job.useStaging
                             ? "Uses separate saves and no D3DMetal. Try this if Unity fails to load IL2CPP."
                             : "Keep the default for most games. Changing this setting switches save folders.")
                            .foregroundStyle(.secondary)
                        Toggle("Also create a disk image (.dmg) for another Mac", isOn: $job.makeDMG)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading).padding(.top, 8)
                }
                HStack(spacing: 12) {
                    if let error = job.nameError {
                        Label(error, systemImage: "exclamationmark.circle")
                    } else if job.failed {
                        Text("Check the details below before retrying.").foregroundStyle(.secondary)
                    } else if job.useStaging || job.makeDMG {
                        Text([job.useStaging ? "Wine Staging · Separate saves" : nil,
                              job.makeDMG ? "Export DMG" : nil].compactMap { $0 }.joined(separator: "  ·  "))
                    } else {
                        Label(job.phase, systemImage: "checkmark.circle.fill").foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button { job.start() } label: { Label(job.failed ? "Try Again" : "Port Game", systemImage: job.failed ? "arrow.clockwise.circle.fill" : "arrow.right.circle.fill").fontWeight(.semibold) }
                        .keyboardShortcut(.defaultAction).buttonStyle(PrimaryAction())
                        .disabled(job.nameError != nil)
                }
            }.panel()
        }
    }

    private var activity: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 10) {
                if job.running {
                    Text(job.phase).font(.headline)
                    Spacer()
                    Button("Cancel", role: .cancel) { job.cancel() }.disabled(job.cancelling)
                } else if job.finished {
                    Label(job.makeDMG ? "App and disk image saved in your Games folder" : "Saved in your Games folder",
                          systemImage: "checkmark.circle.fill").foregroundStyle(.primary)
                    Spacer()
                    Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([job.appURL]) }
                } else {
                    Label(job.phase, systemImage: job.failed ? "exclamationmark.triangle" : "info.circle")
                    Spacer()
                }
                Button(job.showLog ? "Hide Log" : "Show Log") { job.showLog.toggle() }
            }
            if job.running {
                if job.meter.sample != nil {
                    ExtractionReadout(meter: job.meter)
                } else {
                    ProgressView().progressViewStyle(.linear)
                }
            }
            if job.showLog { logView }
        }.panel()
    }

    private var library: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(job.games.isEmpty ? "How to play" : "Your games").font(.system(size: 21, weight: .bold, design: .rounded)).accessibilityAddTraits(.isHeader)
                Spacer()
                if job.games.count > 4 || !query.isEmpty {
                    TextField("Search games", text: $query).textFieldStyle(.roundedBorder).frame(maxWidth: 174)
                }
                Link(destination: guide) { Label("Quick guide", systemImage: "questionmark.circle") }
            }
            if job.games.isEmpty {
                VStack(alignment: .leading, spacing: 15) {
                    tip("folder.fill", .blue, "Choose a folder", "Include the game’s .exe and all its files, or a full installer with its archives.")
                    tip("wand.and.stars", .purple, "Click Port Game", "Check the name and icon. Stay online for your first game.")
                    tip("play.fill", .green, "Play your game", "Your games will appear here and in the Games folder on your Mac.")
                }.panel()
            } else if visibleGames.isEmpty {
                HStack {
                    Text("No games match your search.").foregroundStyle(.secondary)
                    Button("Clear Search") { query = "" }
                }
            } else {
                LazyVStack(spacing: 10) {
                    ForEach(visibleGames) { game in
                        HStack(spacing: 12) {
                            Image(nsImage: game.image)
                                .resizable().frame(width: 44, height: 44).accessibilityHidden(true)
                            Text(game.name).font(.headline).lineLimit(2).help(game.name)
                            Spacer()
                            if let folder = game.updateSource {
                                Button("Update App…") { job.choose(folder, updating: game) }.disabled(job.running)
                            }
                            if !game.tools.isEmpty {
                                Menu("Tools") {
                                    ForEach(game.tools, id: \.self) { tool in Button(tool) { game.runTool(tool) } }
                                }.fixedSize().help("Close the game first, then open a companion program.")
                            }
                            Button { NSWorkspace.shared.activateFileViewerSelecting([game.url]) } label: {
                                Label("Show in Finder", systemImage: "folder").labelStyle(.iconOnly)
                            }.help("Show in Finder")
                            Button { NSWorkspace.shared.open(game.url) } label: { Label("Play", systemImage: "play.fill") }
                                .buttonStyle(PrimaryAction())
                                .keyboardShortcut(job.finished && game.url.path == job.appURL.path ? .defaultAction : nil)
                        }
                        .padding(.horizontal, 15).padding(.vertical, 11)
                        .background(.background, in: RoundedRectangle(cornerRadius: 14))
                    }
                }
            }
        }
    }

    private func tip(_ symbol: String, _ tint: Color, _ title: String, _ detail: String) -> some View {
        HStack(spacing: 14) {
            Image(systemName: symbol).font(.system(size: 18, weight: .medium))
                .frame(width: 38, height: 38).foregroundStyle(tint)
                .background(tint.opacity(0.11), in: RoundedRectangle(cornerRadius: 11)).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.headline)
                Text(detail).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }.accessibilityElement(children: .combine)
    }

    private var logView: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 1) {
                    ForEach(Array(job.log.enumerated()), id: \.offset) { i, line in
                        Text(line).font(.system(.caption, design: .monospaced)).textSelection(.enabled).id(i)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(8)
            }
            .frame(minHeight: 140, maxHeight: 220)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color(nsColor: .textBackgroundColor)))
            .onChange(of: job.log.count) { _, n in proxy.scrollTo(n - 1, anchor: .bottom) }
        }
    }

    private func pickIcon() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg, .ico, .icns]
        panel.prompt = "Use Icon"
        if panel.runModal() == .OK { job.icon = panel.url }
    }

    private func pickFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Choose"
        panel.message = "Choose the folder with the game’s .exe and data files, or a complete setup.exe and .bin set."
        if panel.runModal() == .OK, let url = panel.url { job.choose(url) }
    }
}

private struct PrimaryAction: ButtonStyle {
    var large = false
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: large ? 15 : 13, weight: .semibold))
            .foregroundStyle(.white)
            .padding(.horizontal, large ? 18 : 14)
            .frame(height: large ? 38 : 32)
            .background((configuration.isPressed ? ink : ocean).opacity(enabled ? 1 : 0.45), in: Capsule())
            .contentShape(Capsule())
    }
}

private extension View {
    func panel() -> some View {
        self.frame(maxWidth: .infinity, alignment: .leading)
            .padding(18)
            .background(.background, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(.primary.opacity(0.10)))
    }
}

@main
struct SiyaFoxApp: App {
    var body: some Scene {
        WindowGroup("SiyaFox") { ContentView() }
            .defaultSize(width: 740, height: 580)
            .windowResizability(.contentMinSize)
    }
}
