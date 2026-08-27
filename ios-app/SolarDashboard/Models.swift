import Foundation

struct Summary: Decodable {
    let current_watts: Double?
    let last_updated: String?
    let today_kwh: Double?
    let week_kwh: Double?
    let month_kwh: Double?
    let year_kwh: Double?
    let lifetime_kwh: Double?
}

struct PanelSummary: Decodable, Identifiable {
    var id: String { serial }
    let serial: String
    let label: String
    let current_watts: Double?
    let last_updated: String?
    let today_kwh: Double?
    let week_kwh: Double?
    let month_kwh: Double?
    let year_kwh: Double?
    let lifetime_kwh: Double?
}

struct PGEPeriod: Decodable {
    let kwh_used: Double
    let cost_dollars: Double
}

struct PGESummary: Decodable {
    let today: PGEPeriod
    let week: PGEPeriod
    let month: PGEPeriod
    let year: PGEPeriod
}
