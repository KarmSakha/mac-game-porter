import Foundation
@testable import PorterUI

@main
struct PorterUITests {
    @MainActor static func main() async throws {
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
        job.name = "My Game"
        job.makeDMG = true
        job.useStaging = true
        job.icon = game.appendingPathComponent("My Icon.png")
        job.start()
        job.choose(installer)
        try await settle()
        precondition(job.finished && !job.failed && job.source == game)
        let received = try String(contentsOf: args, encoding: .utf8).components(separatedBy: "\n")
        precondition(received == ["install", game.path, "--name", "My Game", "--dmg", "--icon",
                                  game.appendingPathComponent("My Icon.png").path, "--game-runtime", "staging", ""])
        job.reset()
        precondition(!job.validSource && !job.finished && job.log.isEmpty)
        precondition(!job.useStaging && !job.makeDMG && job.icon == nil && job.name.isEmpty)
        print("Picker, validation, retry, options and reset passed")
    }
}
