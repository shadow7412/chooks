# Chooks 🐔

RFID chicken attendance monitoring for Home Assistant. A small HA custom integration owns the data; an ESPHome reader is replaceable hardware. No broker, additional server or database add-on is required.

## Choose a release

The current stable release, **v0.2.1**, uses the encrypted ESPHome native API. Install the matching integration and reader package release. Older v0.1.0 installations use MQTT and must upgrade both parts together; if remaining on v0.1.0, use that exact firmware tag rather than `main`. Do not mix transports.

Chooks has been validated with software tests, an installed Home Assistant instance, and reader firmware compilation and OTA. Physical RFID detection distance and antenna tuning depend on your hardware and installation. Test a physical scan after setting up each reader; diagnostic emulation checks the software transport, not the antenna.

## Install (Home Assistant OS)

1. In **Settings → Marketplace → Add from link**, enter `https://github.com/shadow7412/chooks`, select Integration if prompted, then install Chooks. Connect GitHub in Marketplace if prompted. Alternatively, copy `custom_components/chooks/` into the HA configuration directory so `manifest.json` is at `/config/custom_components/chooks/manifest.json` and restart HA. Then **Settings → Devices & services → Add integration → Chooks**.
2. In ESPHome Device Builder, create one configuration per reader using the Git-backed example below. Alternatively, copy `firmware/chooks.yaml` and `firmware/packages/chooks.yaml` locally, preserving the directory structure. Preserve existing Wi-Fi and API/OTA credentials.
3. Flash the reader, add its ESPHome device in Home Assistant, open the device's ESPHome integration configuration, and enable **Allow the device to perform Home Assistant actions**. Scan a tag; it should appear in Chooks.
4. Add the bundled Chooks attendance card below.

### Dashboard and management

After installing and setting up Chooks, add **Chooks attendance** from the dashboard card picker (or use `type: custom:chooks-attendance`). It shows attendance, last seen, last bay and overdue states, with one **Manage** link for administrators. The Chooks management panel (via **Manage** on the card, or directly at `/chooks`; intentionally hidden from the sidebar) manages names, optional editable printed identifiers and visit history, with separate confirmations for retirement and permanent deletion. The **Back** button returns to the originating dashboard or your default Home Assistant dashboard when opened directly.

**v0.2.1 hotfix:** Adds management-panel Back navigation; reader firmware is unchanged.

The Readers tab shows the native ESPHome devices, connectivity, signal, pending scans, antenna diagnostics, and the installed and target Chooks firmware revisions and short fingerprints (independent of the integration version). Integration-only releases keep the same firmware fingerprint and do not trigger reader builds or reboots. Legacy version-aware readers update once to fingerprint-aware firmware through the existing safe updater. For older readers without a version marker, manually bootstrap once in Device Builder. Thereafter use **Update to matching release** or explicitly enable **Automatically update all Chooks readers** once for this integration. It applies to current and future positively identified Chooks readers, not other ESPHome devices. The setting defaults to off; upgrading from per-reader automatic update settings requires a new explicit integration-wide opt-in because it expands the policy to additional readers. The updater uses the Home Assistant-configured ESPHome Device Builder, validates the exact public Chooks package pin, and compiles without flashing, then verifies the matching build/configuration and checks for a connected reader with an empty queue immediately before separate OTA upload. Only the package ref changes; local secrets and other settings are left intact. It never downgrades or retries a failed flash automatically. If package validation fails, Chooks restores the prior release pin only while the exact file hash still matches its edit; otherwise it asks you to inspect the file. Turning off automatic updating prevents a pending auto-initiated upload (but does not cancel an explicitly requested manual update, and an upload already running may finish). A scan could still arrive after the final queue check but before the actual reboot; enable automatic updates only where that small residual risk is acceptable. For an unavailable Device Builder MCP endpoint, custom/private/local packages, uncertain submissions, or interrupted jobs, inspect Device Builder and manually update if necessary. **Emulate scan** sends an RFID-format tag (including a synthetic one, e.g. `999_000000000001`) to the selected reader through its native ESPHome API. The same firmware queue and acknowledgment path is used; it does not test the physical RFID antenna. Diagnostic mode is the default and leaves flock and attendance untouched. Chooks retains exact-event receipt IDs and outcomes independently of attendance, with no chicken identity, tag or observation timestamp in the receipt; this lets acknowledgments remain verifiable even if their observation was ignored by a retirement cutoff or subsequently deleted. An unresolved status displays the request ID for troubleshooting. Explicitly select **Record as visit** to exercise new-tag registration and attendance using a marked emulated observation. Reports and visit history label recorded emulation; a visit containing both physical and emulated observations shows both sources. Reports provides a date-filtered visit log and a daily attendance grid; both include retired chickens and export CSV.

The printed identifier is stored separately from the immutable scanned RFID. The optional birthday is a real calendar date (YYYY-MM-DD, no future or invented dates); set or clear it in Manage alongside the chicken name and printed tag, then Save. Existing chickens have no birthday until you set one. Retirement preserves the birthday in history/CSV, and reusing RFID starts a new lifetime with no birthday. Both reports include a Birthday column. No external lookup is performed in this version. The panel uses Home Assistant's authenticated WebSocket connection; edits, history and deletion require administrator privileges. Administration lives in the panel. If you use YAML-mode Lovelace resources, add `url: /chooks/frontend/attendance.js` with `type: module` to your configured resources list; the integration registers storage-mode resources automatically.

The 0.2 release upgrades a v1 or v2 Chooks SQLite database in place, keeping existing observations and aliases. Back up the Home Assistant configuration before installing it; if reverting to an older release that cannot open the newer SQLite schema, restore the pre-upgrade Chooks database. The native-API release requires both the integration and matching reader firmware; do not mix it with older MQTT-based firmware.

### Git-backed reader setup (recommended)

1. The public GitHub package does not require Git credentials. The ESPHome builder needs network access to GitHub. If using your own private GitLab fork, use a project deploy token scoped to `read_repository`, stored in local secrets; do not commit credentials.
2. In your ESPHome installation's local `secrets.yaml`, add the values from `firmware/secrets.example.yaml`. Generate an API key using `openssl rand -base64 32` for a new reader, and use a random OTA password. Preserve existing credentials when updating an installed reader so OTA continues to work.
3. Make a device YAML at the top level of the ESPHome config directory. Set the unique integer bay number and, if needed, the reachable OTA address for the hardware. All readers reference the same shared package:

```yaml
substitutions:
  bay_number: 1
  # use_address: 192.0.2.120  # replace with the reader's reachable address
  wifi_ssid: !secret wifi_ssid
  wifi_password: !secret wifi_password
  api_key: !secret chooks_api_key
  ota_password: !secret chooks_ota_password

packages:
  scanner:
    url: https://github.com/shadow7412/chooks.git
    ref: v0.2.1  # matching native-API release; select the installed integration release
    refresh: 1min
    files: [firmware/packages/chooks.yaml]
```

For a private GitLab fork, replace the package URL and add `username: !secret chooks_git_user` and `password: !secret chooks_git_token` under `scanner`.

4. Select **Install → On the network** for an existing reachable reader or the appropriate first-install method for new hardware. Check reader logs and verify a tag scan in HA.

**Upgrading an existing reader to bay-number configuration:** before the next package build, replace the old `reader_id` and `bay_id` substitutions with a unique integer `bay_number` (for example, `1` for `bay_1`). Leave the existing `use_address` and local secrets unchanged for the first OTA update. The reader's hostname becomes `chooks-bay-1` and its reader identity becomes `chooks_bay_1`; its bay label remains `bay_1`, so no chicken-history migration is required. Once the updated reader is reachable under its new hostname, you may remove the explicit `use_address` if mDNS works.

**Future updates:** when a new stable firmware release is available, change the package ref to its tested release tag, allow the Git refresh interval (one minute here) to elapse, then select **Update** or **Install → On the network** in Device Builder. The builder fetches the package on validation/build when its cached copy is due for a refresh; no local firmware YAML copying is needed. Selecting multiple readers allows updating them together, with independently compiled firmware and OTA targets. Stable installations should stay on release tags: `main` can contain beta work and a Git push alone does not flash devices. For a deliberate development track, `ref: main` follows the mirror after its refresh interval. For immediate Git refresh on every validation/build, set `refresh: 0s` (more Git fetches). See [ESPHome packages](https://esphome.io/components/packages/) and [GitLab deploy tokens](https://docs.gitlab.com/user/project/deploy_tokens/).

**Replacing older MQTT-based firmware:** upgrade the integration and the reader together, then enable ESPHome Home Assistant actions on each reader. Remove old Chooks MQTT entities via Home Assistant if present; leave unrelated MQTT devices and retained messages alone. This version includes no MQTT migration machinery.

Marketplace checks custom repositories for updates periodically. A new integration release, not just a firmware commit, makes an update available; restart Home Assistant when prompted.

## Multiple readers

The scanner logic lives only in `firmware/packages/chooks.yaml` in this repository (`packages/chooks.yaml` when copied locally). Each device has a tiny YAML file with its own `substitutions` and a Git-backed or local package include. Copy `chooks-bay-2.example.yaml` as a starting point for additional readers. For example:

```yaml
substitutions:
  bay_number: 2
  # use_address: 192.0.2.2  # replace with the reader's reachable IP if needed
  wifi_ssid: !secret wifi_ssid
  wifi_password: !secret wifi_password
  api_key: !secret chooks_api_key
  ota_password: !secret chooks_ota_password
  # Optional per-device credentials/settings:
  # api_key: !secret chooks_bay_2_api_key
  # ota_password: !secret chooks_bay_2_ota_password
  # uart_rx_pin: GPIO16
  # diagnostic_interval: 600s

packages:
  scanner: !include packages/chooks.yaml
```

- `bay_number` is the required positive integer for each ESP32, unique across readers. A value of `2` derives the hostname `chooks-bay-2`, friendly name `Chooks Bay 2`, reader identity `chooks_bay_2`, and bay label `bay_2`. There is no independent reader ID to configure. Hostnames use hyphens because underscores are not valid DNS hostname characters. Each bay has one reader.
- `use_address` selects the address ESPHome uses for OTA and logs; it does **not** assign an IP address. The example `chooks.yaml` uses the shared default; uncomment and set `use_address` if your installation requires an explicit address. The shared default uses `chooks-bay-${bay_number}.local`. Keep the existing reachable IP (or old hostname) for the first OTA update when renaming a reader; after the update, you can use the new hostname if mDNS works. If mDNS is unavailable across networks, set the reader's reachable IP instead.
- All deployment-specific defaults (identity, address, ESP32 board/framework, LED/UART pins and serial parameters, diagnostic timing, debounce, ACK retries and queue capacity) are grouped under `substitutions` in the shared package. Override only the values that differ in each device YAML. Supply network credentials via local reader substitutions using `!secret`; separate API keys and OTA passwords per reader are recommended. The service contract and RFID parsing format are deliberately fixed to match the HA integration and supported reader.
- To build several targets with their own overrides in one command, use `esphome compile firmware/chooks.yaml firmware/chooks-bay-2.example.yaml` (or the equivalent paths in your ESPHome installation). It builds a separate binary per target; changing substitutions requires rebuilding. Select the desired device when uploading. Do not assign the same bay number to multiple devices.
- Keep `sample_interval_ms` comfortably below the 60-second visit gap: larger intervals can split continuous presence into separate visits. Increasing `queue_capacity` consumes RAM.

## Data and behaviour

- One SQLite database `/config/chooks/chooks.db` is the source of truth. Native HA sensor states are a projection, not authoritative history. Replacing an ESP32 does not erase data.
- Each chicken has a lifetime ID; tags can be reused once a chicken retires. A new tag automatically gets its RFID as its alias; edit the alias in the management panel. Native sensor labels update on rename with unchanged chicken-lifetime unique IDs.
- Recorded observations have a stable event ID, UTC timestamp, RFID, reader ID, bay. SQLite rejects duplicate event IDs. By default, each reader samples at most once per tag per 5 seconds; visits are sequences of detections for the same tag and bay separated by less than 60 seconds. Late buffered observations are sorted by timestamp and can combine two previously separate visits. `scans` is the visit count, not RF packet count.
- Attendance = distinct local calendar dates with at least one stored observation / calendar days from first detection through today inclusive. Uses HA's time zone (e.g. Australia/Melbourne), including detections crossing midnight. The status and attendance refresh every minute, even without detections: green <24 hours, yellow 24 hours to <7 days, red ≥7 days. An unknown/unavailable timestamp is shown grey on the supplied card.
- Each chicken has visits, first/last seen, last bay, days attended, days registered, attendance and status; the management panel edits the name/printed tag and retires chickens. Shared aggregate sensors show registered chickens and total visits. The panel retires a chicken, retaining its identity and entire visit history in reports while freeing the RFID for a new chicken. Old queued sightings from before retirement cannot re-register it. A new detection registers a separate identity. Permanent deletion removes the chosen chicken and its visit history; it does not affect another chicken that has reused the tag. The Retired tab allows permanent deletion of archived records. Existing HA Recorder history is not deliberately purged by Chooks.
- The `visits` SQL view groups observations into arrival/last-detected timestamps by tag and bay. It is not a reliable dwell duration if the tag leaves RF range intermittently. Raw sampled observations are preserved for future analytics.

## Protocol

For bay 1, the reader calls `chooks.record_visit` via encrypted ESPHome native API:

```yaml
event_id: chooks_bay_1_123456_789012_1
tag: "999_000000000001"
reader: chooks_bay_1
bay: bay_1
timestamp: 1797915600
```

The integration returns the same event ID only after SQLite commits or recognises a replay. The reader removes the oldest pending scan only when the acknowledgement matches precisely, and retries unacknowledged scans, including after reconnect. Each device must be permitted to call Home Assistant actions; only enable this on trusted readers. ESPHome 2025.10 or newer supports responses; CI tests 2026.12.2.

## Backups and durability

Include the **Home Assistant configuration** in automatic backups. `backup.py` uses the HA pre/post backup platform hooks to hold the same asyncio lock used for database access. SQLite uses rollback journaling and closes each transaction/connection before the pre-backup hook returns, so its config-folder file should be stable while being copied. The reader retries unacknowledged observations after backup. Do not reload/unload Chooks during a backup. Test a backup and restore in a non-production instance before relying on it. Sensor states are recreated from SQLite on startup.

## Hardware and current limitations

- ESP32-WROOM-32D: GPIO16 RX, GPIO17 TX, MAX3232 (3.3 V), RFIDRW-E-232 Rev C reader (separate 9 V supply, common ground). Known working UART 9600 baud, 8 data bits, no parity, 2 stop bits; GPIO2 LED. `Measure Antenna Frequency` sends `MOF` and updates the kHz diagnostic sensor. Antenna tuning and range are separate hardware work.
- The scanner buffers at most 512 observations by default **in RAM**; a power failure/reboot before HA acknowledges them loses those observations. The reader logs queue overflow and unsynchronised time instead of silently inventing dates. Hardware replacement preserves all committed database records, not unacknowledged RAM events. Wi-Fi remains connected for this first version; energy optimisation and durable local buffering are future work. API/Wi-Fi disconnect reboot timers are disabled to protect the in-memory queue.
- The first version retains every sampled observation and computes summary queries on demand. Long-running installations with continuous detection will need measurement and potentially archival/compaction; no automatic deletion of history.
- Retiring/re-registering within the same second may require waiting a second (retirement cutoff uses integer Unix seconds).
- Each reader must have a unique bay number.

## Tests

```sh
python -m unittest discover -s tests -v
```

CI checks pure Python storage, actual HA action schema and native sensor behaviour and ESPHome configuration validation and source generation for both per-reader targets. A full local ESPHome 2026.12.2 firmware compile passed before the shared-package refactor; both new targets validate and generate independent C++ source. Run `esphome config firmware/chooks.yaml firmware/chooks-bay-2.example.yaml` after adding test secrets. Live HA integration setup, native API delivery, backup/restore and on-device tests are required before deployment.

### Firmware identity and releases

Run `python tools/firmware_identity.py --release 0.2.1` (substitute the new integration release)
to prepare a release. This single command updates the HA manifest, recalculates the SHA-256
over repository-owned shared package files and the pinned ESPHome build requirement, and
changes the native ESPHome project marker only when those inputs changed. It also records
the release tag as an alias for the firmware marker. The marker itself is excluded from
the digest; local reader configurations, substitutions and secrets are not read. CI checks
the generated files and generates both reader targets against the full marker.

Only tag/publish the tested commit after CI passes; never move an existing release tag.
For an integration-only release the existing firmware revision stays unchanged, so readers
already running it skip OTA even if HA has moved to a newer version. Newly provisioned
readers can still use the current release tag. Known equivalent tags remain valid inputs
for subsequent updates, but the updater always compiles the canonical firmware release tag. The full marker is verified internally; the UI displays a short
digest alongside the firmware revision.

The digest identifies shared source inputs, not a binary hash: per-device substitutions
and the installed Device Builder's own ESPHome toolchain can affect the binary. The
repository pins the tested ESPHome version in `firmware/requirements.txt`, requires at
least that version in the package, and pins Arduino framework 4.0.0 by default; alternate
framework users must supply a matching `framework_version` substitution (e.g. 6.1.1 for
ESP-IDF). Changing these per-reader overrides intentionally requires a manual build.
