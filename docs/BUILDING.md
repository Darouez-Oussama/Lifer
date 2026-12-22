# Building Lifer

How to make the Android, Linux and Windows apps yourself, how the CI builds them, and how a release is made.
If you only want to use Lifer, download a ready-made app from the
[Releases page](https://github.com/Darouez-Oussama/Lifer/releases/latest) instead.

- [Prerequisites](#prerequisites)
- [Linux](#linux)
- [Windows](#windows)
- [Android](#android)
- [CI and releases](#ci-and-releases)
- [Moving from the old Momentum app](#moving-from-the-old-momentum-app)

## Prerequisites

- Python **3.10 or newer**.
- The development requirements (Flet, pytest, PyInstaller):

  ```bash
  python3 -m venv .venv
  .venv/bin/pip install -r requirements-dev.txt
  ```

The version number shown in the apps is `version` in `pyproject.toml`.

## Linux

```bash
./build_linux.sh          # → dist/linux/Lifer  (one executable, ~50 MB, no system packages needed)
dist/linux/install.sh     # optional: app menu entry, `lifer` command, background reminders
```

- `dist/linux/Lifer` also runs on its own (double-click or `./Lifer`). Its data is stored in `~/.local/share/Lifer/`.
- `install.sh` needs no sudo. It copies the app to `~/.local/opt/Lifer`, adds a menu entry and the `lifer` command, and
  starts the reminder helper at login. Run it again to update. `uninstall.sh` removes everything except your data.
- `build_linux.sh` uses `flet pack` (PyInstaller). **It deletes `build/` and `dist/linux/`** each time, so do not keep
  anything else in those folders.
- A binary built on an older distribution runs on newer ones, but not the other way round (glibc). CI builds on
  Ubuntu 22.04 for that reason.

**Native Flutter build (alternative):** `flet build linux` makes a non-PyInstaller build. It needs
`sudo apt install -y clang libstdc++-12-dev` first.

## Windows

On a Windows 10/11 PC with [Python 3.10+](https://www.python.org/downloads/) (tick *Add python.exe to PATH*):

```bat
build_windows.bat         :: → dist\windows\Lifer.exe (one file, nothing to install)
```

- `Lifer.exe` runs by double-click. Its data is stored in `%APPDATA%\Lifer`. `packaging/windows/HOW-TO-INSTALL.txt` is copied
  next to it for end users.
- Windows SmartScreen warns the first time because the exe is not code-signed (*More info* → *Run anyway*).
- Background reminders while the app is closed are not available on Windows yet.

**From Linux without Windows:** `packaging/windows/build_on_linux_with_wine.sh` makes the same exe with the official
Windows Python running in a local copy of Wine (no root; it caches things in `~/.cache/lifer-wine`). Wine cannot show
the Flutter window, so an exe made this way can only be checked on real Windows. The CI builds on a real Windows runner.

## Android

```bash
.venv/bin/flet build apk  # → build/apk/lifer.apk
```

- The **first build downloads Flutter, the Android SDK and a JDK** into `~/flutter`, `~/Android` and `~/java` (several GB,
  it takes a while). Later builds are much faster. To free the space, delete those folders; they are downloaded again the
  next time.
- The application id is **`app.lifer.lifer`** (`bundle_id` in `pyproject.toml`). **Never change it:** Android would
  treat the APK as a different app.
- Install it by copying the APK to the device and opening it (allow "install unknown apps"). Google services are not
  needed, so it also works on Huawei devices. `packaging/android/HOW-TO-INSTALL.txt` is the end-user guide that ships with it.

### Signing

Android installs an update over an existing app (and keeps its data) **only if both are signed with the same
key**. Release builds are signed with the Lifer release key:

1. **Create the key once** (choose the passwords yourself):

   ```bash
   keytool -genkeypair -v -keystore ~/.android/lifer-release.jks -alias lifer \
           -keyalg RSA -keysize 2048 -validity 10000
   ```

   **Back up the `.jks` file and both passwords somewhere safe.** If you lose them, installed apps can never be
   updated again; users would have to uninstall (losing local data) and reinstall.

2. **Build a signed APK.** The alias `lifer` is set in `pyproject.toml`. The key store and the passwords come from
   environment variables, so they are never written into the repository:

   ```bash
   export FLET_ANDROID_SIGNING_KEY_STORE=~/.android/lifer-release.jks
   read -rsp "Key store password: " FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD; echo
   export FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD
   .venv/bin/flet build apk
   ```

   (`FLET_ANDROID_SIGNING_KEY_PASSWORD` is only needed if the key's password differs from the store's.)

Without these variables the APK is signed with your local debug key (`~/.android/debug.keystore`). That is fine for
testing, but such an APK cannot update a release install, and a release cannot update it.

## CI and releases

The GitHub Actions workflow [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs on every push to `main`,
on every pull request, and on tags starting with `v`.

| Job | Runs on | What it does |
|---|---|---|
| `test` | Ubuntu, Python 3.10 and 3.12 | `pytest` |
| `build-linux` | Ubuntu 22.04 | `./build_linux.sh` → `Lifer-Linux.zip` |
| `build-windows` | Windows | `build_windows.bat` → `Lifer-Windows.zip` |
| `build-android` | Ubuntu 22.04 | `flet build apk` (signed when the secrets exist) → `Lifer-Android.zip` |
| `release` | Ubuntu | **tags only:** checks the tag against the version and publishes a GitHub Release with the 3 zips |

The three builds start only after the tests pass. Every run keeps its zips as downloadable **artifacts** for 7 days, so
you can try the apps from a pull request before merging.

### One-time setup on GitHub

1. **Secrets** (Settings → Secrets and variables → Actions → *New repository secret*):

   | Secret | Value |
   |---|---|
   | `ANDROID_KEYSTORE_B64` | output of `base64 -w0 ~/.android/lifer-release.jks` |
   | `ANDROID_KEYSTORE_PASSWORD` | the key store password |
   | `ANDROID_KEY_PASSWORD` | the key password (same as above if you did not choose a different one) |

   Without them (for example on pull requests from forks) the APK is built with a debug key: that still proves the
   app builds. A **tag** build refuses to release without them.

2. **Merge protection** (Settings → Rules → Rulesets → *New branch ruleset*). Target **both `main` and `dev`**
   (*Add target → Include by pattern*, once for each). Tick *Restrict deletions*, *Block force pushes*,
   *Require a pull request before merging* (0 approvals on a one-person project) and *Require status checks to pass*
   with `test (3.10)`, `test (3.12)`, `build-linux`, `build-windows` and `build-android`. GitHub then blocks
   merging a pull request until all of them pass. Do not add `release`: it only runs for tags.

3. **Default branch:** set it to `dev` (Settings → General → *Default branch*), so new pull requests target `dev`
   automatically.

### Making a release

Work happens on `dev` (see [CONTRIBUTING.md → Branches](../CONTRIBUTING.md#branches)). `main` only holds released code.

1. On a `chore/release-X.Y.Z` branch from `dev`, set the new `version` in `pyproject.toml` and add an entry to
   [CHANGELOG.md](../CHANGELOG.md). Merge it into `dev` through a pull request.
2. Open a pull request **`dev` → `main`**, wait for CI to pass and merge it.
3. Tag the merge on `main` and push the tag:

   ```bash
   git switch main && git pull
   git tag v1.0.1
   git push origin v1.0.1
   ```

The workflow builds everything again and checks that the tag is `v` + the pyproject version. Then it creates the
GitHub Release with `Lifer-Android.zip`, `Lifer-Linux.zip` and `Lifer-Windows.zip`. If the tag and the version
differ, nothing is released: wait until the run has finished, delete the tag (`git push --delete origin v1.0.1`
and `git tag -d v1.0.1`), fix the version and tag again. **Never delete or move a tag while its run is still going:**
the release job checks the tag out at the end and fails if it is gone.

## Moving from the old Momentum app

Lifer used to be called Momentum. Version 1.0.0 is a fresh start on Android: it has a new application id and a new
signing key, so it installs **next to** Momentum instead of over it.

- **Android:** in Momentum, make sure cloud sync is connected and up to date. Install Lifer, choose *I already use the
  cloud* on the welcome screen, connect the same database and keep the cloud data. Then uninstall Momentum. Without
  cloud sync, local data cannot move between the two apps.
- **Desktop:** Lifer renames an old `momentum.db` in its data folder to `lifer.db` the first time it starts. Nothing
  else is needed.
- **Calendar export:** events now use `@lifer` ids. Before importing a new `.ics`, delete the events of an earlier
  import, or they appear twice.
