# Chooks 🐔

RFID chicken attendance monitoring for Home Assistant. A small HA custom integration owns the data; an ESPHome reader is replaceable hardware. No additional server/database add-on beyond the existing MQTT broker is required.

## Install (Home Assistant OS)

1. Install/start the Mosquitto broker add-on and configure the Home Assistant MQTT integration.
2. In **Settings → Marketplace → Add from link**, enter `https://github.com/shadow7412/chooks`, select Integration if prompted, then install Chooks. Connect GitHub in Marketplace if prompted. Alternatively, copy `custom_components/chooks/` into the HA configuration directory so `manifest.json` is at `/config/custom_components/chooks/manifest.json` and restart HA. Then **Settings → Devices & services → Add integration → Chooks**.
3. In ESPHome Device Builder, create one configuration per reader using the Git-backed example below. Alternatively, copy `firmware/chooks.yaml` and `firmware/packages/chooks.yaml` locally, preserving the directory structure. Preserve existing Wi-Fi and API/OTA credentials.
4. Flash the reader; add its ESPHome device for diagnostics if not already registered. Scan a tag. It should automatically appear in the Chooks MQTT device.
5. On 0.1.0 stable, optionally paste `firmware/dashboard.yaml` into a Markdown dashboard card. On 0.2 beta, use the bundled Chooks attendance card below.

### Dashboard and management (0.2 beta)

After installing and setting up Chooks, add **Chooks attendance** from the dashboard card picker (or use `type: custom:chooks-attendance`). It shows attendance, last seen, last bay and overdue states, with one **Manage** link for administrators. The Chooks sidebar panel manages names, optional editable printed identifiers and visit history, with a confirmation before deleting a chicken.

The printed identifier is stored separately from the immutable scanned RFID. No external lookup is performed in this version. The panel uses Home Assistant's authenticated WebSocket connection; edits, history and deletion require administrator privileges. Old MQTT commands remain compatible; new per-device name/delete controls are disabled by default so administration lives in the panel. If you use YAML-mode Lovelace resources, add `url: /chooks/frontend/attendance.js` with `type: module` to your configured resources list; the integration registers storage-mode resources automatically.

The beta upgrades a v1 Chooks SQLite database in place, keeping existing observations and aliases. Back up the Home Assistant configuration before installing it; if reverting to 0.1.0, restore the pre-beta Chooks database (0.1.0 cannot open the newer schema). The ESPHome scanner protocol is unchanged.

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
  mqtt_broker: !secret mqtt_broker
  mqtt_username: !secret mqtt_username
  mqtt_password: !secret mqtt_password
  api_key: !secret chooks_api_key
  ota_password: !secret chooks_ota_password

packages:
  scanner:
    url: https://github.com/shadow7412/chooks.git
    ref: v0.1.0  # stable firmware; select a tested release tag
    refresh: 1min
    files: [firmware/packages/chooks.yaml]
```

For a private GitLab fork, replace the package URL and add `username: !secret chooks_git_user` and `password: !secret chooks_git_token` under `scanner`.

4. Select **Install → On the network** for an existing reachable reader or the appropriate first-install method for new hardware. Check reader logs and verify a tag scan in HA.

**Upgrading an existing reader to bay-number configuration:** before the next package build, replace the old `reader_id` and `bay_id` substitutions with a unique integer `bay_number` (for example, `1` for `bay_1`). Leave the existing `use_address` and local secrets unchanged for the first OTA update. The reader's hostname becomes `chooks-bay-1` and its MQTT identity becomes `chooks_bay_1`; its bay label remains `bay_1`, so no chicken-history migration is required. Once the updated reader is reachable under its new hostname, you may remove the explicit `use_address` if mDNS works.

**Future updates:** when a new stable firmware release is available, change the package ref to its tested version tag, allow the Git refresh interval (one minute here) to elapse, then select **Update** or **Install → On the network** in Device Builder. The builder fetches the package on validation/build when its cached copy is due for a refresh; no local firmware YAML copying is needed. Selecting multiple readers allows updating them together, with independently compiled firmware and OTA targets. Stable installations should stay on release tags: `main` can contain beta work and a Git push alone does not flash devices. For a deliberate development track, `ref: main` follows the mirror after its refresh interval. For immediate Git refresh on every validation/build, set `refresh: 0s` (more Git fetches). See [ESPHome packages](https://esphome.io/components/packages/) and [GitLab deploy tokens](https://docs.gitlab.com/user/project/deploy_tokens/).

**Replacing the prototype:** this is a clean-start design, no retained-registry or Recorder history migration. Use the original prototype's per-chicken Delete buttons to remove its test entities before replacing that firmware. Turn off the old controller before starting this integration; do not run both registry writers (old discovery topics and IDs are deliberately preserved). Never clear unrelated MQTT topics or retained messages. Existing HA user-customized entity names may override automatic labels. Both scanners and the integration use the default MQTT discovery prefix `homeassistant`.

Marketplace checks custom repositories for updates periodically. A new integration release, not just a firmware commit, makes an update available; restart Home Assistant when prompted.

## Multiple readers

The scanner logic lives only in `firmware/packages/chooks.yaml` in this repository (`packages/chooks.yaml` when copied locally). Each device has a tiny YAML file with its own `substitutions` and a Git-backed or local package include. Copy `chooks-bay-2.example.yaml` as a starting point for additional readers. For example:

```yaml
substitutions:
  bay_number: 2
  # use_address: 192.0.2.2  # replace with the reader's reachable IP if needed
  wifi_ssid: !secret wifi_ssid
  wifi_password: !secret wifi_password
  mqtt_broker: !secret mqtt_broker
  mqtt_username: !secret mqtt_username
  mqtt_password: !secret mqtt_password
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

- `bay_number` is the required positive integer for each ESP32, unique across readers. A value of `2` derives the hostname `chooks-bay-2`, friendly name `Chooks Bay 2`, MQTT reader identity `chooks_bay_2`, and bay label `bay_2`. There is no independent reader ID to configure. Hostnames use hyphens because underscores are not valid DNS hostname characters. Each bay has one reader.
- `use_address` selects the address ESPHome uses for OTA and logs; it does **not** assign an IP address. The example `chooks.yaml` uses the shared default; uncomment and set `use_address` if your installation requires an explicit address. The shared default uses `chooks-bay-${bay_number}.local`. Keep the existing reachable IP (or old hostname) for the first OTA update when renaming a reader; after the update, you can use the new hostname if mDNS works. If mDNS is unavailable across networks, set the reader's reachable IP instead.
- All deployment-specific defaults (identity, address, port, ESP32 board/framework, LED/UART pins and serial parameters, diagnostic timing, debounce, ACK retries and queue capacity) are grouped under `substitutions` in the shared package. Override only the values that differ in each device YAML. Supply network credentials and broker address via local reader substitutions using `!secret`; separate API keys and OTA passwords per reader are recommended. The MQTT topic structure and RFID parsing format are deliberately fixed to match the HA integration and supported reader.
- To build several targets with their own overrides in one command, use `esphome compile firmware/chooks.yaml firmware/chooks-bay-2.example.yaml` (or the equivalent paths in your ESPHome installation). It builds a separate binary per target; changing substitutions requires rebuilding. Select the desired device when uploading. Do not assign the same bay number to multiple devices.
- Keep `sample_interval_ms` comfortably below the 60-second visit gap: larger intervals can split continuous presence into separate visits. Increasing `queue_capacity` consumes RAM.

## Data and behaviour

- One SQLite database `/config/chooks/chooks.db` is the source of truth. MQTT retained discovery and states are a projection, not authoritative history. Replacing an ESP32 does not erase data. 
- Each tag is the immutable identifier. A new tag automatically gets its RFID as its alias; edit the alias in the management panel (or legacy MQTT text entity when enabled). Discovery is republished immediately on rename with unchanged unique IDs and discovery topics. Existing entities retain their IDs and HA history.
- Recorded observations have a stable event ID, UTC timestamp, RFID, reader ID, bay. SQLite rejects duplicate event IDs. By default, each reader samples at most once per tag per 5 seconds; visits are sequences of detections for the same tag and bay separated by less than 60 seconds. Late buffered observations are sorted by timestamp and can combine two previously separate visits. `scans` is the visit count, not RF packet count.
- Attendance = distinct local calendar dates with at least one stored observation / calendar days from first detection through today inclusive. Uses HA's time zone (e.g. Australia/Melbourne), including detections crossing midnight. The status and attendance refresh every minute, even without detections: green <24 hours, yellow 24 hours to <7 days, red ≥7 days. An unknown/unavailable timestamp is shown grey on the supplied card.
- Each chicken has visits, first/last seen, last bay, days attended, days registered, attendance and status; the management panel edits the name/printed tag and deletes records. Legacy MQTT name/delete controls are optional. Shared aggregate sensors show registered chickens and total visits. The Delete button deletes that chicken and its SQLite observation history; old queued sightings from before deletion cannot re-register it. A new detection after deletion registers it from scratch. Existing HA Recorder history is not deliberately purged by Chooks.
- The `visits` SQL view groups observations into arrival/last-detected timestamps by tag and bay. It is not a reliable dwell duration if the tag leaves RF range intermittently. Raw sampled observations are preserved for future analytics.

## Protocol

For bay 1, the reader publishes non-retained QoS 1 JSON to `chooks/readers/chooks_bay_1/scan`:

```json
{"event_id":"chooks_bay_1_123456_789012_1","tag":"999_000000000001","bay":"bay_1","timestamp":1797915600}
```

`timestamp` is Unix seconds UTC captured on the reader. The ID begins with the derived MQTT reader identity and includes a random boot nonce and sequence counter. On durable SQLite commit or recognition of a duplicate/deleted-era event, HA publishes the ID to `chooks/readers/chooks_bay_<bay_number>/ack` (non-retained QoS 1). The scanner retries the oldest pending event until this acknowledgement arrives. MQTT discovery uses per-tag command topics `chooks/command/<tag>/rename` (plain UTF-8 alias) and `chooks/command/<tag>/delete` (payload `DELETE`). Retained scans and commands are ignored. Restrict MQTT broker access to trusted clients; registration is intentionally automatic and the protocol trusts authenticated scanners.

## Backups and durability

Include the **Home Assistant configuration** in automatic backups. `backup.py` uses the HA pre/post backup platform hooks to hold the same asyncio lock used for database access. SQLite uses rollback journaling and closes each transaction/connection before the pre-backup hook returns, so its config-folder file should be stable while being copied. The reader retries unacknowledged observations after backup. Do not reload/unload Chooks during a backup. Test a backup and restore in a non-production instance before relying on it. Retained MQTT state can be recreated from SQLite on start or reconnect; back up Mosquitto as usual for other MQTT clients.

## Hardware and current limitations

- ESP32-WROOM-32D: GPIO16 RX, GPIO17 TX, MAX3232 (3.3 V), RFIDRW-E-232 Rev C reader (separate 9 V supply, common ground). Known working UART 9600 baud, 8 data bits, no parity, 2 stop bits; GPIO2 LED. `Measure Antenna Frequency` sends `MOF` and updates the kHz diagnostic sensor. Antenna tuning and range are separate hardware work.
- The scanner buffers at most 512 observations by default **in RAM**; a power failure/reboot before HA acknowledges them loses those observations. The reader logs queue overflow and unsynchronised time instead of silently inventing dates. Hardware replacement preserves all committed database records, not unacknowledged RAM events. Wi-Fi remains connected for this first version; energy optimisation and durable local buffering are future work. API/MQTT/Wi-Fi disconnect reboot timers are disabled to protect the in-memory queue.
- The first version retains every sampled observation and computes summary queries on demand. Long-running installations with continuous detection will need measurement and potentially archival/compaction; no automatic deletion of history. 
- Deleting/re-registering within the same second may require waiting a second (deletion cutoff uses integer Unix seconds).
- MQTT discovery IDs presume one flock per broker. Each reader must have a unique bay number. Explicit MQTT user-chosen entity IDs can require adapting the supplied Markdown card.

## Tests

```sh
python -m unittest discover -s tests -v
```

CI checks pure Python storage, actual HA discovery schemas, mocked MQTT integration behaviour and ESPHome configuration validation and source generation for both per-reader targets. A full local ESPHome 2026.12.2 firmware compile passed before the shared-package refactor; both new targets validate and generate independent C++ source. Run `esphome config firmware/chooks.yaml firmware/chooks-bay-2.example.yaml` after adding test secrets. Live HA integration setup, MQTT delivery, backup/restore and on-device tests are required before deployment.
