import SwiftUI

@main
struct SolarDashboardApp: App {
    @StateObject private var network = NetworkManager()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(network)
        }
    }
}
