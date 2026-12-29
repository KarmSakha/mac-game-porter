import Foundation
@testable import PorterUI

@main
struct PorterUITests {
    @MainActor static func main() async throws {
        var meter = ExtractionMeter()
        var sample = ExtractionSample(runID: "first", phase: "writing", updated: 100, elapsed: 4,
                                      written: 540e6, total: 2200e6, resumed: 500e6, preparing: false,
                                      archiveIndex: 1, archiveCount: 3)
        meter.ingest(sample, now: 100)
        precondition(meter.rate == 10e6 && meter.remaining == nil)
        sample.elapsed = 20
        sample.updated = 116
        sample.written = 700e6
        meter.ingest(sample, now: 116)
        precondition(meter.remaining == 150 && meter.estimate == "About 3 min left")
        precondition(meter.speed == "10.0 MB/s" && meter.amount == "0.70 of 2.20 GB")
        sample.archiveIndex = 2
        sample.elapsed = 25
        sample.updated = 121
        sample.written = 750e6
        meter.ingest(sample, now: 121)
        precondition(meter.rate == 10e6 && meter.fraction! > 0.34)
        meter.ingest(sample, now: 155)
        precondition(meter.waiting && meter.rate == nil && meter.remaining == nil)
        sample.runID = "second"
        sample.elapsed = 1
        sample.updated = 156
        sample.written = 500e6
        meter.ingest(sample, now: 156)
        precondition(!meter.waiting && meter.rate == nil && meter.remaining == nil)
        let job = PortJob()
        let game = porterHome.appendingPathComponent("My_Game")
        let installer = porterHome.appendingPathComponent("Installer")
        let args = porterHome.appendingPathComponent("arguments")
        for folder in [game, installer] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        }
        try Data().write(to: game.appendingPathComponent("Player.EXE"))
        try Data().write(to: installer.appendingPathComponent("setup.exe"))

        func settle() async throws {
            for _ in 0..<500 {
                if !job.checking && !job.running { return }
                try await Task.sleep(nanoseconds: 10_000_000)
            }
            fatalError("Port job timed out")
        }

        job.choose(game)
        job.choose(installer)
        try await settle()
        precondition(!job.validSource)
        job.start()
        precondition(!job.running)
        try Data().write(to: installer.appendingPathComponent("files.bin"))
        job.choose(installer)
        try await settle()
        guard case .repack(1) = job.kind else { fatalError("Expected a complete installer") }

        job.choose(game)
        try await settle()
        precondition(job.validSource && job.name == "My Game")
        for invalid in ["", "  ", ".", "..", "Bad/Name", "Bad:Name"] {
            job.name = invalid
            precondition(job.nameError != nil)
        }
        job.name = " Stop Here "
        job.start()
        try await settle()
        precondition(job.failed && !job.finished)
        precondition(job.phase.contains("unpacking tool is missing"))
        job.name = "Build Later"
        job.start()
        try await settle()
        precondition(job.failed && job.phase.contains("extra game files"))
        job.name = "My Game"
        job.makeDMG = true
        job.useStaging = true
        job.icon = game.appendingPathComponent("My Icon.png")
        job.start()
        job.choose(installer)
        for _ in 0..<250 {
            if job.meter.rate != nil { break }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        precondition(job.meter.rate == 5e6 && job.meter.remaining == 180)
        try await settle()
        precondition(job.finished && !job.failed && job.source == game)
        precondition(job.meter.sample == nil)
        let received = try String(contentsOf: args, encoding: .utf8).components(separatedBy: "\n")
        precondition(received == ["install", game.path, "--name", "My Game", "--dmg", "--icon",
                                  game.appendingPathComponent("My Icon.png").path, "--game-runtime", "staging", ""])
        job.reset()
        precondition(!job.validSource && !job.finished && job.log.isEmpty)
        precondition(!job.useStaging && !job.makeDMG && job.icon == nil && job.name.isEmpty)
        print("Picker, validation, retry, options, reset, speed, progress and remaining time passed")
    }
}
