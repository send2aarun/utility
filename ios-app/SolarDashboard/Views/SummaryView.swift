import SwiftUI

struct SummaryView: View {
    @EnvironmentObject var network: NetworkManager

    var body: some View {
        NavigationView {
            List {
                Section("Production (solar)") {
                    row("Today", network.summary?.today_kwh)
                    row("This Week", network.summary?.week_kwh)
                    row("This Month", network.summary?.month_kwh)
                    row("This Year", network.summary?.year_kwh)
                    row("Since Install", network.summary?.lifetime_kwh)
                }

                if let pge = network.pge {
                    Section("Grid usage (PG&E)") {
                        pgeRow("Today", pge.today)
                        pgeRow("This Week", pge.week)
                        pgeRow("This Month", pge.month)
                        pgeRow("This Year", pge.year)
                    }
                    Section {
                        Text("PG&E data updates only when you import a new Green Button CSV export - it's not live. See the README for how.")
                            .font(.footnote)
                            .foregroundColor(.secondary)
                    }
                } else {
                    Section("Grid usage (PG&E)") {
                        Text("No PG&E data imported yet.")
                            .foregroundColor(.secondary)
                    }
                }
            }
            .navigationTitle("Summary")
            .refreshable { await network.refreshAll() }
        }
        .task { await network.refreshAll() }
    }

    private func row(_ label: String, _ kwh: Double?) -> some View {
        HStack {
            Text(label)
            Spacer()
            Text(kwhString(kwh)).foregroundColor(.secondary)
        }
    }

    private func pgeRow(_ label: String, _ period: PGEPeriod) -> some View {
        HStack {
            Text(label)
            Spacer()
            Text("\(String(format: "%.1f", period.kwh_used)) kWh")
                .foregroundColor(.secondary)
            Text(String(format: "$%.2f", period.cost_dollars))
                .foregroundColor(.secondary)
        }
    }
}

#Preview {
    SummaryView().environmentObject(NetworkManager())
}
