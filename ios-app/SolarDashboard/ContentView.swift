import SwiftUI

struct ContentView: View {
    var body: some View {
        TabView {
            NowView()
                .tabItem { Label("Now", systemImage: "sun.max.fill") }

            SummaryView()
                .tabItem { Label("Summary", systemImage: "chart.bar.fill") }

            PanelsView()
                .tabItem { Label("Panels", systemImage: "square.grid.3x3.fill") }

            SettingsView()
                .tabItem { Label("Settings", systemImage: "gearshape.fill") }
        }
    }
}

#Preview {
    ContentView().environmentObject(NetworkManager())
}
