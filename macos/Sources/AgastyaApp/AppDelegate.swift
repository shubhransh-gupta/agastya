import AppKit
import SwiftUI

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem!
    private var floatingPanel: NSPanel!
    private let brain = BrainClient()
    private let voice = VoiceManager()
    private var lastEscTime: Date?

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = statusItem.button {
            button.title = "🧘🏽‍♂️"
            button.action = #selector(togglePanel)
            button.target = self
        }

        let orbSize: CGFloat = 104
        let screenFrame = NSScreen.main?.visibleFrame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
        let origin = CGPoint(
            x: screenFrame.maxX - orbSize - 28,
            y: screenFrame.maxY - orbSize - 28
        )

        floatingPanel = NSPanel(
            contentRect: CGRect(origin: origin, size: CGSize(width: orbSize, height: orbSize)),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        floatingPanel.isOpaque = false
        floatingPanel.backgroundColor = .clear
        floatingPanel.hasShadow = false
        floatingPanel.isFloatingPanel = true
        floatingPanel.level = .floating
        floatingPanel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        floatingPanel.isMovableByWindowBackground = false
        floatingPanel.contentViewController = NSHostingController(
            rootView: HUDView(brain: brain, voice: voice, panel: floatingPanel)
        )
        floatingPanel.orderFrontRegardless()

        brain.connect()
        installGlobalHotkeys()
    }

    func applicationWillTerminate(_ notification: Notification) {
        brain.stopOwnedBrain()
    }

    @objc private func togglePanel() {
        if floatingPanel.isVisible {
            floatingPanel.orderOut(nil)
        } else {
            floatingPanel.orderFrontRegardless()
        }
    }

    private func installGlobalHotkeys() {
        NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { [weak self] event in
            // Esc x2 -> immediate kill switch
            if event.keyCode == 53 {
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    let now = Date()
                    if let prev = self.lastEscTime, now.timeIntervalSince(prev) < 0.6 {
                        self.brain.stopTask()
                        self.lastEscTime = nil
                    } else {
                        self.lastEscTime = now
                    }
                }
            }
            // Option + Space -> toggle hands-free voice listening
            if event.keyCode == 49 && event.modifierFlags.contains(.option) {
                Task { @MainActor [weak self] in
                    self?.voice.toggleListening()
                }
            }
        }
    }
}
