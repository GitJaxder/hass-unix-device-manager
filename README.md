# Unix Device Manager for Home Assistant

Monitor and update Linux/unix hosts from Home Assistant over SSH. Nothing needs to be installed on the remote device.

## Features

- **Sensors**
  - **OS version**, read from `/etc/os-release`.
  - **Updates available**: the count of pending updates, with the package names in a `packages` attribute (capped at 50).
  - **IP address** (diagnostic).
  - **Reboot Required** (binary sensor): `True` when the host needs a reboot to finish applying updates, `False` otherwise. Its `packages` attribute lists the updates the reboot is for, and `reasons` says which check fired. It checks, in order, the distro's marker file (`/run/reboot-required` on Debian/Ubuntu, `/run/reboot-needed` on openSUSE), `needs-restarting -r` on Fedora/RHEL-family hosts (from `dnf-utils`/`yum-utils`), and whether a newer kernel than the running one is installed (or the running kernel was removed, as on Arch and Alpine). Where only the kernel check can tell, `packages` names the new kernel. openSUSE's marker file doesn't say which packages, so `packages` is empty there. It is re-checked with the update check, after **Update OS**, and within a minute of the host coming back from a reboot. A host where none of the checks work (for example a container with no kernel modules) gets no sensor.
  - **Hardware**: CPU usage, CPU temperature, memory usage, disk usage and free space (root filesystem), and last boot time. Memory used, swap usage and 1/5/15-minute load averages are available but disabled by default. These poll every 60 seconds, separately from the update check, and keep reporting while an upgrade runs. A sensor the host can't report (for example temperature on a VM with no thermal zone) is not created.
- **Repairs**: a host that needs a reboot also shows up under **Settings → System → Repairs** as "*host* needs a reboot", listing the updates waiting on it. Opening it shows a confirmation and a **Submit** button that reboots the host (the same command as the Reboot button, and it works even while that button is disabled). It is refused while an update or repository refresh is running. The repair goes away once the host is back and no longer needs a reboot; ignoring it in Repairs hides it until the host needs a reboot again.
- **Device info**: manufacturer, model, OS version (shown as the device's software version), architecture (hardware version) and MAC address. Hardware details come from firmware data on x86 and VMs, or the device tree on Raspberry Pi and other ARM boards.
- **OS updates** (update entity): shows as available in **Settings → Updates** when packages are pending, lists them in the release notes, and installs them with a progress spinner while the upgrade runs.
- **Buttons**: **Update repositories**, **Update OS** and **Reboot**. Sensors refresh after the first two run. While one is running, pressing any of the buttons again (or installing from the update entity) is refused with a message instead of queueing another run, and an OS upgrade started from the button also shows as in progress on the update entity.
  - **Reboot** is **disabled by default**, since a press restarts the host immediately with no confirmation. Enable it per device under the device's entities (it's listed under Configuration). It is refused while an update or repository refresh is running, so it can't cut an upgrade short. The host's entities go unavailable while it restarts and update once it is back.
- **Package managers**: apt, dnf, yum, apk, pacman (via `checkupdates` from `pacman-contrib`) and zypper, auto-detected.
- **Options**: update check interval (default 60 minutes, 5 to 1440) and hardware sensor interval (default 60 seconds, 10 to 3600).

## Installation

### HACS (custom repository)

1. In HACS, open the menu (⋮) and choose **Custom repositories**.
2. Add `https://github.com/GitJaxder/hass-unix-device-manager` with category **Integration**.
3. Download **Unix Device Manager** and restart Home Assistant.

### Manual

Copy `custom_components/unix_manager` into your Home Assistant `custom_components` directory and restart.

Then go to **Settings → Devices & services → Add integration → Unix Device Manager**.

Requires a current Home Assistant release (the code uses Python 3.12+ syntax). Brand images ship in `brand/`, which Home Assistant 2026.3 and newer will display.

## Preparing a remote device

Step 1 is done once, on the Home Assistant host. Steps 2 to 5 are done on each device you add, logged in as your usual admin account (one that can use `sudo`). Commands that need root are prefixed with `sudo`, so you'll be asked for your password; don't run them as root (`sudo su`), or files end up in root's home instead of `hass-mgr`'s.

**1. Generate a key on the Home Assistant host** (once; every device uses the same key). No passphrase; passphrase-protected keys are not supported yet:

```bash
mkdir -p /config/ssh && chmod 700 /config/ssh
ssh-keygen -t ed25519 -f /config/ssh/hass_mgr -N "" -C "ha-unix-manager"
chmod 600 /config/ssh/hass_mgr
cat /config/ssh/hass_mgr.pub
```

Copy the single line that `cat` prints; you'll paste it in step 4.

**2. Create the user on the device** (Debian/Ubuntu example; use your distro's equivalent):

```bash
sudo adduser --disabled-password --gecos "" hass-mgr
```

**3. Give the user passwordless sudo** (only needed for the buttons; listing updates and checking whether a reboot is needed do not need root):

```bash
echo 'hass-mgr ALL=(root) NOPASSWD: ALL' | sudo tee /etc/sudoers.d/hass-mgr
sudo chmod 440 /etc/sudoers.d/hass-mgr
sudo visudo -c
```

**4. Log in as `hass-mgr` and install the public key.** The account has no password, so switch to it with `sudo`:

```bash
sudo -iu hass-mgr
```

Check that `whoami` prints `hass-mgr`, then run these as `hass-mgr`, pasting the line from step 1 in place of the example key:

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
echo 'ssh-ed25519 AAAA... ha-unix-manager' >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
exit
```

The key must end up in `/home/hass-mgr/.ssh/authorized_keys`. If it lands in `/root/.ssh` or your admin account's home, Home Assistant gets `Permission denied (publickey)`.

**5. Test from the Home Assistant host:**

```bash
ssh -i /config/ssh/hass_mgr hass-mgr@<host> 'sudo -n true && echo ok'
```

In the integration's setup form, enter the host, port, username, and the key file path (for example `/config/ssh/hass_mgr`). A password can be used instead, or as well.

The next step shows the host's SSH key fingerprint. Compare it with the output of `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the device (the form names the right file for the key type) before submitting. No credentials are sent until you confirm.

### Optional: restrict the key

Prefix the key's line in `/home/hass-mgr/.ssh/authorized_keys` so it only works from your Home Assistant machine:

```
from="192.168.1.0/24",no-port-forwarding,no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA... ha-unix-manager
```

Use an IP or CIDR range, not a hostname. If logins start failing, check `journalctl -u ssh` on the remote device: a mismatch logs "Authentication tried for ... with correct key but not from a permitted host" along with the address sshd saw.

## Notes and limitations

- **Update OS** (the button or the update entity) upgrades every pending package in one run (for example `apt-get upgrade --with-new-pkgs`), not a distribution release upgrade. On apt systems, upgrades that need a new dependency (such as a new kernel) are included, packages are never removed, and the **Updates available** count only includes what the upgrade will actually install, so Ubuntu phased updates that apt is still holding back aren't counted. The button waits for it to finish, up to an hour, and reports failures in the UI. It never reboots the host; if the upgrade needs one, **Reboot Required** turns `True` and you can reboot with the button or an automation.
- Refresh and upgrade commands run under `nohup`, so a dropped SSH connection cannot kill a package manager mid-transaction. Only one operation runs per host at a time.
- **Host keys are pinned.** The key confirmed at setup is the only one accepted. If it changes (for example after reinstalling the OS), the integration stops connecting and Home Assistant asks you to re-authenticate, showing the new fingerprint to accept. Entries created before v0.3.0 pin the key they see on their first connection after the upgrade and log its fingerprint.
- `NOPASSWD: ALL` is powerful, and the apt upgrade runs through `env`, so a narrower sudoers rule is not much safer in practice. Protect the account and key accordingly.
- Passphrase-protected keys are not supported.
- macOS and the BSDs are not supported. Hardware sensors read `/proc` and `/sys`, so they are Linux-only as well.
- Each hardware poll opens a new SSH connection, which shows up in the host's auth log once per interval.

## Roadmap

- More platforms (FreeBSD `pkg`, macOS `softwareupdate`)

## License

GPL-3.0, see [LICENSE](LICENSE).
