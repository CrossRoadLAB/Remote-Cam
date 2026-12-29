# Remote Cam

**A free Android app for YI Home cameras: alerts saved on your phone, live view, no ads.**

[Italiano](README.it.md) · [Download the APK](../../releases/latest)

<p>
<img src="docs/en/alerts.png" width="24%" alt="Alert list">
<img src="docs/en/live.png" width="24%" alt="Live section">
<img src="docs/en/alert.png" width="24%" alt="An alert with its video">
<img src="docs/en/settings.png" width="24%" alt="Settings">
</p>

*Screenshots use demo images.*

## Why it exists

I own some YI Home cameras and wanted something simple: to look back at my alerts. Between ads and malfunctions, the official app had made exactly that difficult.

Remote Cam puts the feature that matters back at the centre. It works in the background, downloads each alert's photo and video and **saves them on your phone**, so they stay yours and play offline. Live view, notifications and languages followed from there.

## Before you start: you need YI Home

Remote Cam **does not fully replace the official app**. [YI Home](https://play.google.com/store/apps/details?id=com.ants360.yicamera.international) is still required to:

1. **create your YI account**, with an email and password;
2. **register your cameras**: connect them to Wi-Fi and link them to the account;
3. **watch live**: Remote Cam uses the connection library inside YI Home, so it must be installed on the same phone at least the first time.

Then sign in to Remote Cam with the **same email and password** and your cameras appear. It works with any YI account. Signing in with Google, Apple or other services is not supported.

## Features

- **Alerts:** checks every 1, 5, 15 or 30 minutes and saves photos and videos. Filter by day, camera and type; favourites; play new alerts back to back.
- **Live:** full-screen HD or SD video with sound.
- **Notifications:** with the photo, per camera.
- **Gallery:** videos go to `Movies/Remote Cam`, one copy only. Automatic deletion is off until you enable it.
- **18 languages**, following the phone's setting.
- **Updates:** the app tells you about new versions and installs them with one tap.

## Install

1. Download the APK from the [latest release](../../releases/latest) and open it on your phone (Android 8 or later).
2. Allow installation from this source if Android asks.
3. Sign in with your YI Home account and allow notifications and background activity.

On Xiaomi, Redmi and Poco also enable **Autostart** and remove battery restrictions, or the system may stop saving.

## Privacy

The app only talks to YI's servers, your cameras, and GitHub to look for updates. No analytics, no middleman server. Credentials stay on the phone, encrypted with a key protected by Android.

## Limits

- Tested with **YI Home 2K Pro** cameras. Other models on the same account may work but are unverified.
- Each alert's video is the one YI provides; its length depends on the camera and any subscription.
- Cameras with a PIN cannot be watched live.
- It relies on YI's service, which may change or stop accepting other apps at any time.

## Development

The logic is Python running inside the app through [Chaquopy](https://chaquo.com/chaquopy/); the Android shell is Java. Code comments are in Italian.

| Where | What it does |
|---|---|
| `app/src/main/python/yi_api.py` | Sign-in, cameras, alerts, downloads |
| `app/src/main/python/sync.py`, `store.py` | Synchronisation and local archive |
| `app/src/main/python/live.py` | Live view protocol |
| `app/src/main/python/updater.py` | Updates from the releases |
| `app/src/main/python/web/index.html` | Interface |
| `app/src/main/python/lang/` | Translations: line N matches line N of `it.txt` |
| `app/src/main/java/` | Service, notifications, decoders, installation |

Tests, with no phone or cameras needed:

    pip install cryptography pytest
    python -m pytest tests

To build, open the folder in Android Studio. Translation fixes and reports about other models are welcome.

**Publishing an update:** change `appVersion` in `app/build.gradle.kts`, write the changes in `NOVITA.md` and push to `main`. GitHub Actions builds, signs and publishes the APK. It needs the `KEYSTORE_BASE64` and `KEYSTORE_PASSWORD` secrets (alias `remotecam`); forks should use their own key and change `REPO` in `updater.py`.

## Legal notes

Independent, non-profit project, not affiliated with, endorsed or supported by YI Technology, Kami Vision or Xiaomi. Trademarks belong to their owners and are mentioned only to indicate compatibility.

The code is written from scratch for interoperability with cameras the user owns. The repository and APKs contain no libraries, artwork or program code copied from the official app: only the function names and protocol parameters needed to talk to the service and the cameras. Use it only with your own account and cameras, and check YI's terms of service yourself.

If you represent the rights holder and something is wrong, please open an issue.

## Licence

[MIT](LICENSE) · **CrossRoad LAB**
