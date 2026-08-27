import Foundation
import Combine

/// Talks to your home-run Solar Dashboard backend (FastAPI on the Synology).
///
/// Settings are stored in UserDefaults so you can change them in the Settings
/// tab without rebuilding the app - handy since your Synology's LAN IP or the
/// API key might change.
final class NetworkManager: ObservableObject {
    @Published var summary: Summary?
    @Published var panels: [PanelSummary] = []
    @Published var pge: PGESummary?
    @Published var errorMessage: String?
    @Published var lastRefreshed: Date?

    @Published var baseURL: String {
        didSet { UserDefaults.standard.set(baseURL, forKey: "baseURL") }
    }
    @Published var apiKey: String {
        didSet { UserDefaults.standard.set(apiKey, forKey: "apiKey") }
    }

    init() {
        self.baseURL = UserDefaults.standard.string(forKey: "baseURL") ?? "http://192.168.1.50:8000"
        self.apiKey = UserDefaults.standard.string(forKey: "apiKey") ?? ""
    }

    private func request(_ path: String) -> URLRequest? {
        guard let url = URL(string: baseURL + path) else { return nil }
        var req = URLRequest(url: url)
        req.setValue(apiKey, forHTTPHeaderField: "x-api-key")
        req.timeoutInterval = 10
        return req
    }

    @MainActor
    func refreshAll() async {
        async let s: Void = fetchSummary()
        async let p: Void = fetchPanels()
        async let g: Void = fetchPGE()
        _ = await (s, p, g)
        lastRefreshed = Date()
    }

    @MainActor
    func fetchSummary() async {
        guard let req = request("/summary") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            summary = try JSONDecoder().decode(Summary.self, from: data)
            errorMessage = nil
        } catch {
            errorMessage = "Couldn't reach backend: \(error.localizedDescription)"
        }
    }

    @MainActor
    func fetchPanels() async {
        guard let req = request("/panels") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            panels = try JSONDecoder().decode([PanelSummary].self, from: data)
        } catch {
            // Non-fatal - summary tab still works if this fails.
        }
    }

    @MainActor
    func fetchPGE() async {
        guard let req = request("/pge/summary") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            pge = try JSONDecoder().decode(PGESummary.self, from: data)
        } catch {
            // Non-fatal - PG&E data is optional until you've imported a CSV.
        }
    }
}
