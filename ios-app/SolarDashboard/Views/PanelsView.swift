import SwiftUI

/// Per-panel (per-microinverter) production - the view SunPower's consumer
/// app never gave homeowners, but the PVS6 exposes locally. Panels are
/// sorted weakest-first so an underperforming panel (shading, fault, etc.)
/// jumps out immediately.
struct PanelsView: View {
    @EnvironmentObject var network: NetworkManager
    @State private var sortedByWorst = true

    var body: some View {
        NavigationView {
            List {
                if network.panels.isEmpty {
                    Text("No panel data yet. Make sure the collector on your Pi is running and has sent at least one reading.")
                        .foregroundColor(.secondary)
                }
                ForEach(network.panels) { panel in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text(panel.label)
                                .font(.headline)
                            Spacer()
                            Text(wattsString(panel.current_watts))
                                .font(.headline.monospacedDigit())
                                .foregroundColor(colorFor(panel))
                        }
                        HStack(spacing: 16) {
                            miniStat("Today", panel.today_kwh)
                            miniStat("Week", panel.week_kwh)
                            miniStat("Month", panel.month_kwh)
                            miniStat("Lifetime", panel.lifetime_kwh)
                        }
                        Text("Serial: \(panel.serial)")
                            .font(.caption2)
                            .foregroundColor(.secondary)
                    }
                    .padding(.vertical, 4)
                }
            }
            .navigationTitle("Panels (\(network.panels.count))")
            .refreshable { await network.fetchPanels() }
        }
        .task { await network.fetchPanels() }
    }

    private func miniStat(_ label: String, _ kwh: Double?) -> some View {
        VStack {
            Text(label).font(.caption2).foregroundColor(.secondary)
            Text(kwhString(kwh)).font(.caption).fontWeight(.medium)
        }
    }

    /// Flags panels producing noticeably less than the fleet average right now -
    /// simple visual cue something might be wrong (shading, fault, dirt, etc).
    private func colorFor(_ panel: PanelSummary) -> Color {
        let watts = network.panels.compactMap { $0.current_watts }
        guard !watts.isEmpty, let this = panel.current_watts else { return .primary }
        let avg = watts.reduce(0, +) / Double(watts.count)
        if avg > 0 && this < avg * 0.7 { return .red }
        return .primary
    }
}

#Preview {
    PanelsView().environmentObject(NetworkManager())
}
