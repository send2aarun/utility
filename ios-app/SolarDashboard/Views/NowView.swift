import SwiftUI

struct NowView: View {
    @EnvironmentObject var network: NetworkManager
    @State private var timer: Timer?

    var body: some View {
        NavigationView {
            ScrollView {
                VStack(spacing: 24) {
                    if let error = network.errorMessage {
                        Text(error)
                            .foregroundColor(.red)
                            .font(.footnote)
                            .padding()
                    }

                    VStack(spacing: 4) {
                        Text("Producing right now")
                            .font(.headline)
                            .foregroundColor(.secondary)
                        Text(wattsString(network.summary?.current_watts))
                            .font(.system(size: 56, weight: .bold, design: .rounded))
                            .foregroundColor(.orange)
                    }
                    .padding(.top, 20)

                    if let updated = network.summary?.last_updated {
                        Text("Last updated \(relativeTime(updated))")
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }

                    Divider().padding(.horizontal, 40)

                    VStack(spacing: 12) {
                        statRow("Today", kwh: network.summary?.today_kwh)
                        statRow("This Week", kwh: network.summary?.week_kwh)
                        statRow("This Month", kwh: network.summary?.month_kwh)
                        statRow("This Year", kwh: network.summary?.year_kwh)
                        statRow("Since Install", kwh: network.summary?.lifetime_kwh)
                    }
                    .padding(.horizontal)
                }
            }
            .navigationTitle("Solar")
            .refreshable { await network.refreshAll() }
        }
        .task {
            await network.refreshAll()
            timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { _ in
                Task { await network.refreshAll() }
            }
        }
        .onDisappear { timer?.invalidate() }
    }

    private func statRow(_ label: String, kwh: Double?) -> some View {
        HStack {
            Text(label)
                .font(.body)
            Spacer()
            Text(kwhString(kwh))
                .font(.body.monospacedDigit())
                .fontWeight(.semibold)
        }
        .padding(.vertical, 6)
    }
}

func wattsString(_ watts: Double?) -> String {
    guard let watts else { return "-- W" }
    if watts >= 1000 {
        return String(format: "%.2f kW", watts / 1000)
    }
    return String(format: "%.0f W", watts)
}

func kwhString(_ kwh: Double?) -> String {
    guard let kwh else { return "--" }
    return String(format: "%.1f kWh", kwh)
}

func relativeTime(_ isoString: String) -> String {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    var date = formatter.date(from: isoString)
    if date == nil {
        formatter.formatOptions = [.withInternetDateTime]
        date = formatter.date(from: isoString)
    }
    guard let date else { return isoString }
    let rf = RelativeDateTimeFormatter()
    rf.unitsStyle = .short
    return rf.localizedString(for: date, relativeTo: Date())
}

#Preview {
    NowView().environmentObject(NetworkManager())
}
