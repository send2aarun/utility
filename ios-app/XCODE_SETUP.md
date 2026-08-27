# Building the iPhone app in Xcode

You have a Mac Mini M4 — that's all you need, plus a free Apple ID (no paid
Developer Program required for personal installs to your own two phones).

## 1. Create the project

1. Open Xcode → **File → New → Project**.
2. Choose **iOS → App**, click Next.
3. Product Name: `SolarDashboard`. Interface: **SwiftUI**. Language: **Swift**.
   Uncheck "Use Core Data" and "Include Tests".
4. Save it anywhere on your Mac.

## 2. Replace the generated files with the ones in this folder

Xcode creates `SolarDashboardApp.swift` and `ContentView.swift` for you —
delete their contents and either paste in this folder's versions, or
drag-and-drop the files from `ios-app/SolarDashboard/` in Finder straight
into the Xcode project navigator (check "Copy items if needed").

You should end up with these files in the project:
- `SolarDashboardApp.swift`
- `ContentView.swift`
- `Models.swift`
- `NetworkManager.swift`
- `Views/NowView.swift`
- `Views/SummaryView.swift`
- `Views/PanelsView.swift`
- `Views/SettingsView.swift`

(Create a `Views` group/folder in Xcode via right-click → New Group, drag
those 4 files into it.)

## 3. Allow local-network HTTP (your backend won't have HTTPS)

Since your backend runs on your home network without a certificate, add an
App Transport Security exception:

1. Select the project in the navigator → your target → **Info** tab.
2. Add a row: `App Transport Security Settings` (Dictionary) →
   inside it add `Allow Arbitrary Loads` = `YES`.

(This is fine for a private home app. If you want it done properly later,
you can put the backend behind Tailscale or a reverse proxy with HTTPS — see
the main README's "Remote access" section.)

## 4. Set your signing team (free Apple ID)

1. Select the project → target → **Signing & Capabilities**.
2. Under **Team**, choose "Add an Account…", sign in with your Apple ID.
3. Xcode will auto-generate a free personal team and a signing certificate.
4. Change the **Bundle Identifier** to something unique, e.g.
   `com.aarun.solardashboard`.

## 5. Install on your iPhone (and your spouse's)

1. Plug your iPhone into the Mac Mini with a cable (first time only).
2. On the iPhone: Settings → Privacy & Security → enable Developer Mode if
   prompted, then trust the Mac.
3. In Xcode, pick your iPhone as the run destination (top bar) and hit ▶.
4. The app installs and launches. On the phone: Settings → General → VPN &
   Device Management → trust your developer certificate the first time.

**Free-account caveat:** apps installed this way stop working after **7
days** unless resigned. Reconnect the phone to Xcode and hit ▶ again to
refresh it — takes 10 seconds. If that's annoying, Apple's $99/year Developer
Program removes the 7-day limit and lets you install over WiFi via TestFlight
instead of a cable (you declined this for now, totally fine to revisit later).

For your spouse's phone: repeat step 5 with their phone connected to the same
Mac Mini — no extra Apple Developer setup needed, same free team covers both
of your devices (a free account can sign up to a handful of devices).

## 6. Point the app at your backend

Open the app → **Settings tab** → enter:
- Backend URL: `http://<your-Synology-LAN-IP>:8000` (e.g. `http://192.168.1.50:8000`)
- API Key: the same string you set in `backend/docker-compose.yml`

Tap **Test Connection**. Once it works, do the same on your spouse's phone.
