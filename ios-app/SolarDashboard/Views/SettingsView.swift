import SwiftUI

struct SettingsView: View {
    @EnvironmentObject var network: NetworkManager
    @State private var testResult: String?

    var body: some View {
        NavigationView {
            Form {
                Section(header: Text("Backend"), footer: Text("This is your Synology's address on your home WiFi, e.g. http://192.168.1.50:8000. Both must be on the same WiFi network unless you set up remote access (see README).")) {
                    TextField("Backend URL", text: $network.baseURL)
                        .autocapitalization(.none)
                        .disableAutocorrection(true)
                        .keyboardType(.URL)
                    SecureField("API Key", text: $network.apiKey)
                        .autocapitalization(.none)
                        .disableAutocorrection(true)
                }

                Section {
                    Button("Test Connection") {
                        Task {
                            await network.fetchSummary()
                            testResult = network.errorMessage ?? "Connected successfully."
                        }
                    }
                    if let testResult {
                        Text(testResult)
                            .foregroundColor(testResult.contains("success") ? .green : .red)
                    }
                }

                Section("About") {
                    Text("Solar Dashboard - built for personal use, pulling data directly from your PVS6 and PG&E, no subscription.")
                        .font(.footnote)
                        .foregroundColor(.secondary)
                }
            }
            .navigationTitle("Settings")
        }
    }
}

#Preview {
    SettingsView().environmentObject(NetworkManager())
}
