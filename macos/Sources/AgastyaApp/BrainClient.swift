import Foundation
import SwiftUI

struct StepLogEntry: Identifiable, Sendable {
    let id = UUID()
    let step: Int
    let actionType: String
    let outcome: String
    let reason: String
}

struct PendingConfirmation: Identifiable, Sendable {
    let id = UUID()
    let actionType: String
    let reason: String
    let riskLevel: String
}

@MainActor
final class BrainClient: ObservableObject {
    @Published var isConnected = false
    @Published var statusText = "Connecting to Agastya Brain..."
    @Published var providerName = "gemini"
    @Published var isRunning = false
    @Published var logs: [StepLogEntry] = []
    @Published var pendingConfirmation: PendingConfirmation?
    @Published var promptText = ""
    @Published var selectedMode = "drive"
    @Published var handsFreeMode = true

    private var wsTask: URLSessionWebSocketTask?
    private var ownedBrainProcess: Process?
    private let url = URL(string: "ws://127.0.0.1:8765")!

    func connect() {
        ensureBrainRunning()
        wsTask?.cancel()
        let task = URLSession.shared.webSocketTask(with: url)
        wsTask = task
        task.resume()
        isConnected = true
        statusText = "Connected"
        receiveLoop(for: task)
    }

    func stopOwnedBrain() {
        if let proc = ownedBrainProcess, proc.isRunning {
            proc.terminate()
        }
        ownedBrainProcess = nil
    }

    private func ensureBrainRunning() {
        if ownedBrainProcess?.isRunning == true { return }
        let bundleRes = Bundle.main.resourceURL
        let candidates: [URL] = [
            bundleRes?.appendingPathComponent("brain/.venv/bin/agastya"),
            URL(fileURLWithPath: FileManager.default.currentDirectoryPath).appendingPathComponent(".venv/bin/agastya"),
        ].compactMap { $0 }

        guard let exe = candidates.first(where: { FileManager.default.isExecutableFile(atPath: $0.path) }) else {
            return
        }

        let proc = Process()
        proc.executableURL = exe
        proc.arguments = ["serve"]
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice
        do {
            try proc.run()
            ownedBrainProcess = proc
            Thread.sleep(forTimeInterval: 0.45)
        } catch {
            ownedBrainProcess = nil
        }
    }

    func sendGoal(_ goal: String, mode: String) {
        let trimmed = goal.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        logs.removeAll()
        isRunning = true
        sendJSON([
            "type": "start_task",
            "goal": trimmed,
            "mode": mode
        ])
    }

    func stopTask() {
        isRunning = false
        pendingConfirmation = nil
        sendJSON(["type": "stop"])
    }

    func respondConfirmation(approved: Bool) {
        pendingConfirmation = nil
        sendJSON([
            "type": "confirm_response",
            "approved": approved
        ])
    }

    func switchProvider(_ provider: String) {
        providerName = provider
        sendJSON([
            "type": "update_config",
            "provider": provider
        ])
    }

    private func sendJSON(_ dict: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: dict),
              let text = String(data: data, encoding: .utf8) else { return }
        wsTask?.send(.string(text)) { _ in }
    }

    private func receiveLoop(for task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            Task { @MainActor [weak self] in
                guard let self else { return }
                switch result {
                case .success(let message):
                    if case .string(let text) = message {
                        self.handleIncoming(text)
                    }
                    self.receiveLoop(for: task)
                case .failure:
                    self.isConnected = false
                    self.isRunning = false
                    self.statusText = "Disconnected (start `agastya serve`)"
                    try? await Task.sleep(for: .seconds(2))
                    if self.wsTask === task {
                        self.connect()
                    }
                }
            }
        }
    }

    private func handleIncoming(_ text: String) {
        guard let data = text.data(using: .utf8),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let type = json["type"] as? String else { return }

        switch type {
        case "hello":
            providerName = (json["provider"] as? String) ?? "gemini"
            statusText = "Ready (\(providerName))"

        case "status":
            let st = (json["status"] as? String) ?? "idle"
            statusText = (json["message"] as? String) ?? st
            if st == "done" || st == "idle" || st == "error" {
                isRunning = false
            }

        case "request_screen":
            if let screen = ScreenCapture.captureMainDisplay() {
                sendJSON([
                    "type": "screen_state",
                    "screen": [
                        "image_base64": screen.imageBase64,
                        "width": screen.width,
                        "height": screen.height,
                        "active_app": screen.activeApp,
                        "active_window": screen.activeWindow,
                        "mime_type": "image/jpeg"
                    ]
                ])
            }

        case "execute_action":
            let mode = (json["mode"] as? String) ?? "dry_run"
            let actDict = (json["action"] as? [String: Any]) ?? [:]
            let payload = ActionPayload(
                type: (actDict["type"] as? String) ?? "wait",
                x: actDict["x"] as? Double,
                y: actDict["y"] as? Double,
                normalized: (actDict["normalized"] as? Bool) ?? true,
                text: actDict["text"] as? String,
                keys: (actDict["keys"] as? [String]) ?? [],
                dx: (actDict["dx"] as? Double) ?? 0,
                dy: (actDict["dy"] as? Double) ?? 0,
                seconds: (actDict["seconds"] as? Double) ?? 0.5,
                reason: (actDict["reason"] as? String) ?? "",
                submit: (actDict["submit"] as? Bool) ?? false
            )
            let outcome = InputExecutor.execute(action: payload, mode: mode)
            sendJSON([
                "type": "action_result",
                "outcome": outcome
            ])

        case "confirm_request":
            let actDict = (json["action"] as? [String: Any]) ?? [:]
            pendingConfirmation = PendingConfirmation(
                actionType: (actDict["type"] as? String) ?? "action",
                reason: (json["reason"] as? String) ?? "Sensitive action",
                riskLevel: (json["risk_level"] as? String) ?? "high"
            )

        case "step":
            let stepNum = (json["step"] as? Int) ?? 0
            let actDict = (json["action"] as? [String: Any]) ?? [:]
            let entry = StepLogEntry(
                step: stepNum,
                actionType: (actDict["type"] as? String) ?? "",
                outcome: (json["outcome"] as? String) ?? "",
                reason: (actDict["reason"] as? String) ?? ""
            )
            logs.append(entry)

        default:
            break
        }
    }
}
