# Portage as a normal program (Windows, Mac, Linux)

One file, nothing else to install. No Docker, no database, no programming language. Everything is inside.

| System | File |
|---|---|
| Windows 10 or 11, 64 bit | `Portage-1.0.0-Windows.exe` |
| Mac with Apple chip (M1 and newer), macOS 15 or newer | `Portage-1.0.0-Mac-AppleSilicon.dmg` |
| Mac with Intel chip, macOS 15 or newer | `Portage-1.0.0-Mac-Intel.dmg` |
| Ubuntu, Debian, Mint | `Portage-1.0.0-Linux.deb` |
| Fedora, Red Hat, openSUSE | `Portage-1.0.0-Linux.rpm` |
| Other Linux | `Portage-1.0.0-Linux.AppImage` |

## Install

**Windows.** Double-click the file and follow the steps. No administrator rights are needed. Windows shows a blue warning, "Windows protected your PC", because the file has no paid signature. Press *More info*, then *Run anyway*.

**Mac.** Open the file and drag Portage into Applications. The first start is refused, because the program is not registered with Apple. Open System Settings, Privacy & Security, scroll down and press *Open Anyway*.

**Ubuntu, Debian, Mint.** Double-click the file, or:

```bash
sudo apt install ./Portage-1.0.0-Linux.deb
```

**Fedora, Red Hat.**

```bash
sudo dnf install ./Portage-1.0.0-Linux.rpm
```

**AppImage.** Allow the file to run (Properties, Permissions), then double-click. On new Ubuntu versions use the .deb file.

## First start

Portage asks for your e-mail and a password with at least 12 characters. This account exists only on this computer. **Write the password down.** Nobody can send you a new one.

## Good to know

- Copying runs only while Portage is open. The computer does not go to sleep by itself during a run. Do not close the lid of a laptop.
- When you close Portage during a run, it goes on at the same place next time.
- For very large projects, or when several people work together, use the [server version](02-Installation.md).
- Redirect addresses for Google and Microsoft consent start with `http://localhost:8097`. The connection page shows the exact address. If another program uses this port, Portage takes the next free one and the address changes.
- To install a new version, install it over the old one. The data stays.

## Data and backup

| System | Folder |
|---|---|
| Windows | `%LOCALAPPDATA%\Portage` |
| Mac | `~/Library/Application Support/Portage` |
| Linux | `~/.local/share/Portage` |

The menu Help, *Open data folder* shows it (on Windows and Linux press Alt for the menu).

**Backup:** close Portage, then copy the whole folder. **Restore:** close Portage, put the folder back.

The folder also holds the key for the stored sign-ins (`secrets.json`). Whoever has the folder can read them. Encrypt the disk (BitLocker, FileVault) and keep the copy in a safe place.

Uninstalling does not delete this folder. Delete it yourself when you do not need the data any more.

## What was tested

| File | Test |
|---|---|
| .deb | Installed on fresh Ubuntu 24.04 and Debian 12, started, closed, removed |
| .rpm | Installed on fresh Fedora 43, started, closed, removed (empty folders stay in `/opt/Portage`) |
| .AppImage | Started on Ubuntu 24.04, closed |
| Linux program | The complete browser test in its window, all engine tests, two hard stops in the middle of a copy: every message arrived exactly once |
| Windows .exe | With Wine on Linux: installed, account created, signed in, mail copied, closed, removed. **Not on a real Windows.** |
| Mac .dmg | Only checked from outside: chip, libraries, checksums of the signatures. **Never started.** |

All tests used stand-in servers, no real Google or Microsoft account. Speed on this computer (8 cores): about 39 messages per second.

## Build the files again

Needs a Linux computer with Docker:

```bash
desktop/build.sh
```
```bash
desktop/test/install-linux.sh
```
```bash
desktop/test/install-windows.sh
```

The files are then in `desktop/dist`.
