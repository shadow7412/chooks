"""Reader discovery and narrowly scoped, version-matched Device Builder updates."""
import asyncio
import json
import re
from uuid import uuid4

import aiohttp
from packaging.version import Version, InvalidVersion
import yaml
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from datetime import timedelta
from .firmware_identity import TARGET_MARKER, RELEASE_MARKERS

PROJECT = "shadow7412.chooks"
PACKAGE_URL = "https://github.com/shadow7412/chooks.git"
PACKAGE_PATH = "firmware/packages/chooks.yaml"
ACTIVE = {"preparing", "submitting_compile", "compiling", "ready", "submitting_upload", "uploading", "verifying", "uncertain"}
TERMINAL = {"failed", "cancelled", "canceled", "error"}
READER = re.compile(r"chooks[- ]bay[- ]([1-9][0-9]*)", re.IGNORECASE)


class UpdateError(Exception):
    """Only safe, non-secret messages pass through to the admin panel."""


class UploadHeld(UpdateError):
    """Final local gate stopped the upload before sending its command."""


def readers(hass):
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    rows = []
    for entry in hass.config_entries.async_entries("esphome"):
        candidates = dr.async_entries_for_config_entry(devices, entry.entry_id)
        for device in candidates:
            runtime = getattr(entry, "runtime_data", None)
            info = getattr(runtime, "device_info", None)
            match = next((READER.fullmatch(name) for name in (
                device.name, getattr(info, "name", None) if len(candidates)==1 else None,
                entry.data.get("device_name") if len(candidates)==1 else None,
                entry.title if len(candidates)==1 else None) if isinstance(name, str) and READER.fullmatch(name)), None)
            if not match:
                continue
            bay = int(match[1])
            diagnostics, actions = {}, {}
            present = False
            for entity in er.async_entries_for_device(entities, device.id):
                if entity.platform != "esphome":
                    continue
                state = hass.states.get(entity.entity_id)
                available = bool(state and state.state not in ("unavailable", "unknown"))
                present |= available
                label = (entity.original_name or "").lower()
                for key, search in (("signal", "wifi signal"), ("pending", "pending scans"),
                                    ("frequency", "antenna frequency"), ("uptime", "uptime"),
                                    ("version", "chooks version")):
                    if label == search or label.endswith(" " + search):
                        diagnostics[key] = state.state if available else None
                if entity.domain == "update":
                    actions["update"] = entity.entity_id
                if entity.domain == "button" and label.endswith("measure antenna frequency"):
                    actions["measure"] = entity.entity_id
            native_name = getattr(info, "name", None)
            marker = getattr(info, "project_name", None)
            project_version = getattr(info, "project_version", None)
            if marker != PROJECT or project_version != diagnostics.get("version"):
                diagnostics["version"] = None
            service = f"chooks_bay_{bay}_chooks_emulate_scan"
            online = present and bool(getattr(runtime, "available", present))
            if native_name == f"chooks-bay-{bay}" and marker == PROJECT and hass.services.has_service("esphome", service):
                actions["emulate"] = service
            rows.append({"id": device.id, "bay": bay,
                         "name": device.name_by_user or device.name or entry.title,
                         "online": online, "diagnostics": diagnostics, "actions": actions,
                         "allow_actions": bool(entry.options.get("allow_service_calls"))})
    # Duplicate bay IDs cannot safely choose a device for an OTA or emulated scan.
    for row in rows:
        if sum(other["bay"]==row["bay"] for other in rows)>1:
            row["diagnostics"]["version"]=None
            row["actions"].pop("emulate",None)
    return sorted(rows, key=lambda row: row["bay"])


def version(value):
    try:
        return Version(value) if isinstance(value, str) else None
    except InvalidVersion:
        return None


def fingerprint(marker):
    match = re.fullmatch(r"[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?\+fw\.([a-f0-9]{64})", marker if isinstance(marker,str) else "")
    return match[1] if match else None


def same_firmware(left, right):
    digest = fingerprint(left)
    return bool(left and (left == right or (digest and digest == fingerprint(right))))


def release_ref(marker):
    parsed = version(marker)
    return parsed.public if parsed else None


def known_pin(ref, marker):
    registered = RELEASE_MARKERS.get(ref)
    return registered == marker if registered else not fingerprint(marker) and ref == marker


def eligibility(row, target):
    current = version(row["diagnostics"].get("version"))
    desired = version(target)
    if not current:
        return "Unknown Chooks firmware version: bootstrap once in Device Builder"
    if same_firmware(row["diagnostics"].get("version"), target):
        return "Up to date"
    if Version(current.public) > Version(desired.public):
        return "Newer firmware installed; automatic downgrade is not allowed"
    if Version(current.public) == Version(desired.public):
        return "Unexpected firmware identity for this revision; inspect Device Builder"
    if not row["online"]:
        return "Reader offline"
    if not row["allow_actions"]:
        return "Enable Home Assistant actions in ESPHome settings"
    try:
        if float(row["diagnostics"].get("pending")) == 0:
            return None
    except (ValueError, TypeError):
        pass
    return "Waiting for an empty scan queue"


def _mapping(node):
    if not isinstance(node, yaml.MappingNode):
        raise UpdateError("Device configuration has an unsupported structure")
    result = {}
    for key, value in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.value in result:
            raise UpdateError("Device configuration contains ambiguous keys")
        result[key.value] = value
    return result


def package_edit(raw, bay, target, current):
    """Parse only syntax (not !secret values), edit exactly one verified tag."""
    try:
        if any(isinstance(token,(yaml.AliasToken,yaml.AnchorToken)) for token in yaml.scan(raw)):
            raise UpdateError("Anchored or aliased configs require a manual update")
        root = _mapping(yaml.compose(raw, Loader=yaml.SafeLoader))
        subs = _mapping(root["substitutions"])
        packages = _mapping(root["packages"])
        scanner = _mapping(packages["scanner"])
        url, ref, files = scanner["url"], scanner["ref"], scanner["files"]
        if (subs["bay_number"].value != str(bay)
                or url.value != PACKAGE_URL or not isinstance(files, yaml.SequenceNode)
                or [x.value for x in files.value] != [PACKAGE_PATH]
                or not isinstance(ref, yaml.ScalarNode)
                or not ref.value.startswith("v") or not version(ref.value[1:])
                or not (known_pin(ref.value[1:], current) or known_pin(ref.value[1:], target))):
            raise UpdateError("Package source, bay or release pin does not match this Chooks reader")
        # Alias nodes carry the original mark. Refuse any edit outside the verified scanner mapping.
        start, end = ref.start_mark.index, ref.end_mark.index
        line_start = raw.rfind("\n", 0, start) + 1
        line_end = raw.find("\n", end)
        if line_end < 0:
            line_end = len(raw)
        old = raw[line_start:line_end]
        if not re.fullmatch(r" +ref:\s+['\"]?v[0-9A-Za-z.]+['\"]?\s*(?:#.*)?", old):
            raise UpdateError("Package ref must be a simple release pin on its own line")
        token = raw[start:end]
        if token.strip("'\"") != ref.value or raw.count(old) != 1:
            raise UpdateError("Package pin is not uniquely editable")
        new = raw[line_start:start] + ("v" + release_ref(target)) + raw[end:line_end]
        return None if ref.value[1:] == release_ref(target) else (old, new)
    except UpdateError:
        raise
    except (yaml.YAMLError, KeyError, AttributeError, TypeError, IndexError) as exc:
        raise UpdateError("Cannot verify Chooks package configuration") from None


class Builder:
    """Use only Home Assistant's configured dashboard, never a caller-supplied URL."""
    def __init__(self, hass):
        try:
            from homeassistant.components.esphome.dashboard import async_get_dashboard
        except ImportError:
            raise UpdateError("ESPHome Device Builder integration is not available") from None
        dashboard = async_get_dashboard(hass)
        if dashboard is None:
            raise UpdateError("No ESPHome Device Builder configured in Home Assistant")
        self.url = dashboard.url.rstrip("/") + "/api/mcp"
        self.ws_url = dashboard.url.rstrip("/") + "/ws"
        self.session = async_get_clientsession(hass)

    async def call(self, name, arguments):
        payload = {"jsonrpc": "2.0", "id": uuid4().hex, "method": "tools/call",
                   "params": {"name": name, "arguments": arguments}}
        try:
            # Device Builder validate may wait 30s for a slot, then up to 60s for output.
            async with self.session.post(self.url, json=payload, allow_redirects=False,
                    headers={"Accept":"application/json, text/event-stream"},
                    timeout=aiohttp.ClientTimeout(total=120 if name == "validate_config" else 15)) as response:
                if response.status in (401, 403, 404):
                    raise UpdateError("Device Builder MCP unavailable or requires authentication; update manually")
                response.raise_for_status()
                body = await response.json()
            if body.get("id") != payload["id"] or body.get("error"):
                raise UpdateError("Device Builder rejected the request; inspect Device Builder")
            result = body["result"]
            if result.get("isError"):
                raise UpdateError("Device Builder refused the request; inspect Device Builder")
            if "structuredContent" in result:
                return result["structuredContent"]
            return json.loads(result["content"][0]["text"])
        except UpdateError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
            raise UpdateError("Device Builder request not verified; inspect Device Builder") from None

    async def websocket(self, command, args, guard=None):
        ident = uuid4().hex
        try:
            async with asyncio.timeout(15):
                async with self.session.ws_connect(self.ws_url) as ws:
                    info = await ws.receive_json()
                    if info.get("requires_auth") is not False:
                        raise UpdateError("Device Builder WebSocket requires authentication; update manually")
                    if guard is not None and not guard():
                        raise UploadHeld("Reader update no longer authorised or ready")
                    await ws.send_json({"command":command,"message_id":ident,"args":args})
                    while True:
                        result = await ws.receive_json()
                        if result.get("message_id") == ident:
                            if "error_code" in result or "result" not in result:
                                raise UpdateError("Device Builder refused command; inspect Device Builder")
                            return result["result"]
        except UpdateError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
            raise UpdateError("Device Builder command not verified; inspect Device Builder") from None

    async def device(self, row):
        result = await self.call("list_devices", {})
        items = result if isinstance(result, list) else result.get("devices", [])
        name = "chooks-bay-" + str(row["bay"])
        candidates = [item for item in items if item.get("name") == name]
        if len(candidates) != 1:
            raise UpdateError("Device Builder does not contain exactly one matching reader")
        config = candidates[0].get("configuration")
        if not isinstance(config, str) or not re.fullmatch(r"(?:devices/)?[A-Za-z0-9_./-]+\.yaml", config) or ".." in config.split("/"):
            raise UpdateError("Invalid Device Builder configuration identity")
        return candidates[0]

    async def jobs(self, config):
        return await self.websocket("firmware/get_jobs", {"configuration":config})

    async def assert_idle(self, device):
        if device.get("queued_update"):
            raise UpdateError("Device Builder has a deferred update; inspect it before managing this reader")
        jobs = await self.jobs(device["configuration"])
        if any(j.get("status") in ("queued","running") for j in jobs):
            raise UpdateError("Device Builder already has a job for this reader")
        return jobs

    async def restore_pin(self, config, edit, original_raw, original_digest, written_digest):
        """Only reverse our exact tagged edit, never a concurrent editor save."""
        try:
            latest = await self.call("get_config", {"configuration":config,"with_hash":True})
            expected = original_raw.replace(*edit, 1)
            if (latest.get("sha256") != written_digest or
                    latest.get("yaml","").rstrip("\n") != expected.rstrip("\n")):
                return False
            reverted = await self.call("edit_config", {"configuration":config,"expected_hash":written_digest,
                "edits":[{"old_text":edit[1],"new_text":edit[0]}]})
            return reverted.get("sha256") == original_digest
        except (UpdateError, AttributeError, TypeError):
            return False

    async def prepare(self, row, target):
        device = await self.device(row)
        await self.assert_idle(device)
        config = device["configuration"]
        result = await self.call("get_config", {"configuration": config, "with_hash": True})
        raw, original_digest = result.get("yaml"), result.get("sha256")
        if not isinstance(raw, str) or not isinstance(original_digest, str) or not re.fullmatch("[a-f0-9]{64}", original_digest):
            raise UpdateError("Device Builder did not return a verifiable configuration")
        edit = package_edit(raw, row["bay"], target, row["diagnostics"]["version"])
        digest = original_digest
        if edit:
            try:
                result = await self.call("edit_config", {"configuration": config, "expected_hash": original_digest,
                    "edits": [{"old_text": edit[0], "new_text": edit[1]}]})
                digest = result.get("sha256")
            except (UpdateError, AttributeError) as exc:
                raise UpdateError("Package edit not verified; inspect Device Builder before retrying") from None
            if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
                raise UpdateError("Package edit not verified; inspect Device Builder before retrying")
        try:
            if not (await self.call("validate_config", {"configuration":config,"tail_lines":0})).get("success"):
                raise UpdateError("Updated package failed validation")
            latest = await self.call("get_config", {"configuration":config,"with_hash":True})
            if latest.get("sha256") != digest or package_edit(latest.get("yaml"), row["bay"], target, row["diagnostics"]["version"]) is not None:
                raise UpdateError("Configuration changed during validation")
        except (UpdateError, AttributeError, TypeError) as exc:
            reason = str(exc) if isinstance(exc,UpdateError) else "Device Builder validation not verified"
            if edit:
                restored = await self.restore_pin(config,edit,raw,original_digest,digest)
                reason += "; original pin restored" if restored else "; original pin could not be safely restored; inspect Device Builder before retrying"
            raise UpdateError(reason) from None
        return config, digest

    async def compile(self, config):
        return await self.call("compile", {"configuration":config})

    async def verify_build(self, row, config):
        # Same original configuration bytes, matching exact release pin, same reader
        # and latest successful compile; no other outstanding or deferred builder job.
        device = await self.device(row)
        if device["configuration"] != config["configuration"]:
            raise UpdateError("Device Builder reader identity changed")
        jobs = await self.assert_idle(device)
        compile_jobs = [j for j in jobs if j.get("job_type") in ("compile","install","analyze_memory","clean","reset_build_env")]
        stamp = max((j.get("created_at","") for j in compile_jobs),default="")
        newest = [j for j in compile_jobs if j.get("created_at","") == stamp]
        latest = newest[0] if len(newest)==1 else {}
        if latest.get("job_id") != config["compile_job"] or latest.get("status") != "completed" or latest.get("exit_code") != 0:
            raise UpdateError("Build artifacts no longer match this update's compile job")
        actual = await self.call("get_config", {"configuration":config["configuration"],"with_hash":True})
        if actual.get("sha256") != config["config_hash"]:
            raise UpdateError("Configuration changed after compile")
        if package_edit(actual.get("yaml"), row["bay"], config["target"], row["diagnostics"]["version"]) is not None:
            raise UpdateError("Unexpected release pin after compile")
        build_hash = device.get("expected_config_hash")
        if not isinstance(build_hash,str) or not re.fullmatch("[0-9a-fA-F]{8}",build_hash):
            raise UpdateError("Builder cannot verify the compiled configuration hash")
        if config.get("build_hash") and config["build_hash"] != build_hash:
            raise UpdateError("Compiled configuration hash changed")
        return build_hash

    async def upload(self, config, guard):
        # Unlike install, this does not queue another compile or defer a flash
        # until a disconnected reader comes back.
        return await self.websocket("firmware/upload", {"configuration":config,"port":"OTA"}, guard=guard)

    async def job(self, ident):
        return await self.call("get_job", {"job_id":ident,"tail_lines":0})


def restore_settings(data):
    """Legacy device flags never implicitly grant integration-wide authority."""
    if not isinstance(data, dict):
        return False, {}, False
    if isinstance(data.get("readers"),dict) and type(data.get("automatic_updates")) is bool:
        entries = data["readers"]
        automatic_updates = data["automatic_updates"]
        migrated = False
    else:
        entries = data
        automatic_updates = False
        migrated = True
    cleaned = {ident:{key:val for key,val in entry.items() if key != "auto"}
               for ident,entry in entries.items() if isinstance(entry,dict)}
    return automatic_updates, cleaned, migrated or cleaned != entries


class ReaderManager:
    def __init__(self, hass):
        self.hass = hass
        self.storage = Store(hass, 1, "chooks.reader_management")
        self.entries = {}
        self.target = ""
        self.lock = asyncio.Lock()
        self.unsub = None
        self.closed = False
        self.automatic_updates = False
        self.auto_stop = False

    async def start(self):
        self.target = TARGET_MARKER
        self.automatic_updates, self.entries, migrated = restore_settings(await self.storage.async_load())
        if migrated:
            await self.save()
        self.unsub = async_track_time_interval(self.hass, self.tick, timedelta(seconds=30))

    def close(self):
        self.closed = True
        if self.unsub:
            self.unsub()

    def rows(self):
        result = readers(self.hass)
        for row in result:
            settings = self.entries.get(row["id"], {})
            row["firmware"] = {"target":self.target, "current":row["diagnostics"].get("version"),
                "status":settings.get("status","idle"),
                "message":settings.get("message") or eligibility(row,self.target) or "Ready to update",
                "eligible":eligibility(row,self.target) is None}
        return result

    async def save(self):
        await self.storage.async_save({"automatic_updates":self.automatic_updates,"readers":self.entries})

    def upload_allowed(self, config):
        return bool(config.get("manual") or (self.automatic_updates and not self.auto_stop))

    async def configure_policy(self, enabled):
        # Latch opt-out immediately, including while a different reader's
        # build verification owns the manager lock.
        if not enabled:
            self.auto_stop = True
        async with self.lock:
            self.automatic_updates = enabled
            try:
                await self.save()
            except Exception:
                # An unverified policy write must never initiate an OTA.
                self.automatic_updates = False
                self.auto_stop = True
                raise
            self.auto_stop = False

    async def configure(self, ident, update=False, recover=False):
        async with self.lock:
            row = next((row for row in readers(self.hass) if row["id"] == ident),None)
            if not row:
                raise UpdateError("Reader not found")
            config = self.entries.setdefault(ident,{})
            if recover:
                if config.get("status") not in ACTIVE:
                    raise UpdateError("No active update to reconcile")
                builder = Builder(self.hass)
                await builder.assert_idle(await builder.device(row))
                config.update(status="failed",message="No active or deferred jobs; explicit retry is now permitted",requested=False)
            if update:
                if config.get("status") in ACTIVE:
                    raise UpdateError("An earlier update is still active or uncertain; inspect Device Builder")
                if blocker := eligibility(row,self.target):
                    raise UpdateError(blocker)
                config["requested"] = True
                config["status"] = "idle"
                config["message"] = ""
            await self.save()

    async def tick(self, _now=None):
        if self.closed or self.lock.locked():
            return
        async with self.lock:
            rows = {row["id"]: row for row in readers(self.hass)}
            for ident, config in self.entries.items():
                if config.get("status") not in ACTIVE:
                    continue
                await self.reconcile(rows.get(ident), config)
                return  # only one update at a time, including verification
            for ident, row in rows.items():
                config = self.entries.get(ident, {})
                if not (config.get("requested") or (self.automatic_updates and not self.auto_stop)):
                    continue
                if config.get("status") == "failed" and same_firmware(config.get("target"),self.target) and not config.get("requested"):
                    continue
                if eligibility(row,self.target) is None:
                    await self.begin(row,self.entries.setdefault(ident,{}))
                    return

    async def begin(self,row,config):
        config.update(status="preparing", target=self.target, manual=bool(config.get("requested")), requested=False, message="Validating release package",
                      configuration=None, config_hash=None, build_hash=None, compile_job=None, upload_job=None)
        await self.save()
        try:
            builder = Builder(self.hass)
            filename, digest = await builder.prepare(row,self.target)
            if self.closed:
                raise UpdateError("Integration unloaded after preparation")
            if not self.upload_allowed(config):
                config.update(status="cancelled",message="Automatic update disabled; nothing uploaded")
                await self.save()
                return
            config.update(status="submitting_compile",configuration=filename,config_hash=digest,
                          message="Submitting compile only")
            await self.save()
            result = await builder.compile(filename)
            if not result.get("job_id"):
                raise UpdateError("Compile job ID not verified; inspect Device Builder")
            config.update(status="compiling",compile_job=result["job_id"],message="Compiling matching release")
        except UpdateError as exc:
            config.update(status="failed",message=str(exc))
        await self.save()

    async def reconcile(self,row,config):
        before = dict(config)
        status = config["status"]
        if status in ("preparing","submitting_compile"):
            config.update(status="failed", message="Preparation or compile submission interrupted; inspect Device Builder and retry")
        elif status == "submitting_upload":
            config.update(status="uncertain", message="Upload submission interrupted; inspect Device Builder")
        elif status in ("compiling","uploading"):
            try:
                builder = Builder(self.hass)
                key = "compile_job" if status == "compiling" else "upload_job"
                job = await builder.job(config[key])
                if job.get("configuration") != config["configuration"]:
                    raise UpdateError("Device Builder job identity not verified")
                state = job.get("status")
                if state in TERMINAL or (state == "completed" and job.get("exit_code") != 0):
                    config.update(status="failed",message="Device Builder job failed; inspect it before retrying")
                elif state == "completed" and status == "compiling":
                    if not config.get("manual") and (not self.automatic_updates or self.auto_stop):
                        config.update(status="cancelled",message="Automatic update disabled; compiled but nothing uploaded")
                    else:
                        config.update(status="ready",message="Build completed; waiting for reader queue to drain")
                elif state == "completed":
                    config.update(status="verifying",message="Upload completed; waiting for exact version on reconnect")
                elif state in ("queued","running"):
                    config["message"] = ("Compile: " if status=="compiling" else "Upload: ") + state
                    if status=="uploading" and state=="queued" and (not row or eligibility(row,config["target"]) is not None or not self.upload_allowed(config)):
                        await builder.call("cancel_job",{"job_id":config["upload_job"]})
                        config["message"]="Reader became unsafe to update; cancellation requested"
                else:
                    raise UpdateError("Device Builder job status not verified")
            except UpdateError as exc:
                config["message"] = str(exc)
        elif status == "ready":
            if config["target"] != self.target:
                config.update(status="failed",message="Integration release changed during compile; review before retry")
            elif row is None:
                config["message"]="Reader not found"
            elif not self.upload_allowed(config):
                config.update(status="cancelled",message="Automatic update disabled; compiled but nothing uploaded")
            elif blocker := eligibility(row,config["target"]):
                config["message"]=blocker
            else:
                try:
                    builder = Builder(self.hass)
                    build_hash = await builder.verify_build(row,config)
                    config["build_hash"]=build_hash
                    # Recheck live HA sensor after builder validation. The remaining
                    # race is between the check and the actual OTA start.
                    latest = next((r for r in readers(self.hass) if r["id"] == row["id"]),None)
                    if not self.upload_allowed(config):
                        config.update(status="cancelled",message="Automatic update disabled; compiled but nothing uploaded")
                    elif not latest or eligibility(latest,config["target"]) is not None:
                        config["message"]="Reader offline or scan queue not empty; waiting"
                    else:
                        config.update(status="submitting_upload",message="Submitting OTA upload only")
                        await self.save()
                        latest = next((r for r in readers(self.hass) if r["id"] == row["id"]),None)
                        if not self.upload_allowed(config):
                            config.update(status="cancelled",message="Automatic update disabled; compiled but nothing uploaded")
                            await self.save()
                            return
                        if self.closed or not latest or eligibility(latest,config["target"]) is not None:
                            config.update(status="ready",message="Reader no longer available with empty queue; waiting")
                            await self.save()
                            return
                        def still_ready():
                            current = next((r for r in readers(self.hass) if r["id"] == row["id"]),None)
                            return not self.closed and self.upload_allowed(config) and current is not None and eligibility(current,config["target"]) is None
                        result = await builder.upload(config["configuration"], guard=still_ready)
                        if not result.get("job_id") or result.get("configuration") != config["configuration"]:
                            raise UpdateError("Upload job not verified")
                        config.update(status="uploading",upload_job=result["job_id"],message="Uploading compiled binary")
                except UploadHeld:
                    if self.upload_allowed(config):
                        config.update(status="ready",message="Reader no longer ready; nothing uploaded")
                    else:
                        config.update(status="cancelled",message="Automatic update disabled; compiled but nothing uploaded")
                except UpdateError as exc:
                    config.update(status="uncertain" if config["status"]=="submitting_upload" else "failed",message=str(exc))
        if config["status"] in ("verifying","uncertain","ready") and row and row["online"]:
            if row["diagnostics"].get("version") == config["target"]:
                config.update(status="complete",message="Verified reader version after reconnect")
            elif config["status"] == "verifying":
                config["message"] = "Upload reported success, but target version is not yet verified"
        if before != config:
            await self.save()
