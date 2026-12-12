// Small native host for each generated app. Wine gets its own process and writable prefix.
import AppKit
import Carbon.HIToolbox

final class GameLauncher: NSObject, NSApplicationDelegate {
    private let bundle = Bundle.main
    private let game = Process()
    private var target = ""
    private var closing = false
    private var hotKey: EventHotKeyRef?
    private var title: String { bundle.infoDictionary?["CFBundleName"] as? String ?? "Game" }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSMenu()
        let menu = NSMenu()
        let item = NSMenuItem()
        item.submenu = menu
        bar.addItem(item)
        menu.addItem(withTitle: "Quit \(title)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        NSApp.mainMenu = bar

        guard let main = bundle.infoDictionary?["PorterGame"] as? String,
              let tools = bundle.infoDictionary?["PorterTools"] as? [String] else {
            fail("Missing game configuration. Port the game again.")
            return
        }
        var args = Array(CommandLine.arguments.dropFirst())
        target = main
        if args.first == "--exe" {
            guard args.count >= 2, ([main] + tools).contains(args[1]) else {
                fail("Choose an executable from this game’s Tools menu.")
                return
            }
            target = args[1]
            args.removeFirst(2)
        } else if args.first == "--choose-exe" || (!tools.isEmpty && NSEvent.modifierFlags.contains(.option)) {
            if args.first == "--choose-exe" { args.removeFirst() }
            let alert = NSAlert()
            alert.messageText = "Open \(title)"
            alert.informativeText = "Choose a program to run with this game’s settings and saves."
            let picker = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 340, height: 28))
            picker.addItems(withTitles: [main] + tools)
            alert.accessoryView = picker
            alert.addButton(withTitle: "Open")
            alert.addButton(withTitle: "Cancel")
            NSApp.activate()
            guard alert.runModal() == .alertFirstButtonReturn else { NSApp.terminate(nil); return }
            target = ([main] + tools)[picker.indexOfSelectedItem]
        }

        game.terminationHandler = { process in
            DispatchQueue.main.async {
                if process.terminationStatus != 0 && !self.closing {
                    self.fail("\(self.target) exited with code \(process.terminationStatus). Check last-run.log for details.")
                } else {
                    NSApp.terminate(nil)
                }
            }
        }
        do {
            try launch(game, "play", args)
            observeGameFocus()
        } catch { fail(error.localizedDescription) }
    }

    private func launch(_ process: Process, _ action: String, _ args: [String] = []) throws {
        process.executableURL = URL(fileURLWithPath: "/bin/zsh")
        process.arguments = [bundle.resourceURL!.appendingPathComponent("launcher.sh").path, action, target] + args
        try process.run()
    }

    private func fail(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "Couldn’t run \(title)"
        alert.informativeText = message
        alert.addButton(withTitle: "Close")
        alert.addButton(withTitle: "Show Logs")
        NSApp.activate()
        if alert.runModal() == .alertSecondButtonReturn {
            NSWorkspace.shared.open(FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Application Support/\(title)"))
        }
        NSApp.terminate(nil)
    }

    // Wine owns the foreground window. Claim Command-Q only while our child is active.
    private func observeGameFocus() {
        var event = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
            DispatchQueue.main.async {
                guard let host = NSApp.delegate as? GameLauncher, host.gameIsFrontmost else { return }
                NSApp.terminate(nil)
            }
            return noErr
        }, 1, &event, nil, nil)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(updateShortcut),
            name: NSWorkspace.didActivateApplicationNotification, object: nil)
        updateShortcut()
    }

    private var gameIsFrontmost: Bool {
        game.isRunning && NSWorkspace.shared.frontmostApplication?.processIdentifier == game.processIdentifier
    }

    @objc private func updateShortcut() {
        if gameIsFrontmost && hotKey == nil {
            RegisterEventHotKey(UInt32(kVK_ANSI_Q), UInt32(cmdKey), EventHotKeyID(signature: 0x4d475051, id: 1),
                                GetApplicationEventTarget(), 0, &hotKey)
        } else if !gameIsFrontmost, let key = hotKey {
            UnregisterEventHotKey(key)
            hotKey = nil
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard game.isRunning else { return .terminateNow }
        guard !closing else { return .terminateCancel }
        closing = true
        // Wine taskkill without /F requests a window close. Give the game time to save.
        try? launch(Process(), "quit")
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) { self.offerForceQuit() }
        return .terminateCancel
    }

    private func offerForceQuit() {
        guard game.isRunning else { return }
        let alert = NSAlert()
        alert.messageText = "\(title) is still running"
        alert.informativeText = "Check for a save prompt in the game. Force Quit closes all programs in this game’s Wine session and can lose unsaved progress."
        alert.addButton(withTitle: "Keep Playing")
        alert.addButton(withTitle: "Force Quit")
        NSApp.activate()
        let response = alert.runModal()
        guard game.isRunning else { return }
        if response == .alertSecondButtonReturn {
            try? launch(Process(), "force")
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                if self.game.isRunning { self.game.terminate() }
                self.closing = false
            }
        } else { closing = false }
    }
}

let app = NSApplication.shared
let delegate = GameLauncher()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
