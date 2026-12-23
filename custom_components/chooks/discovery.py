"""MQTT projection. Stable tag-based IDs, display labels follow alias."""
import json

FIELDS = {
    "name": ("text", "Name", {"max":64, "icon":"mdi:tag-text", "enabled_by_default":False}),
    "scans": ("sensor", "Visits", {"icon":"mdi:counter", "state_class":"total"}),
    "first_seen": ("sensor", "First seen", {"device_class":"timestamp"}),
    "last_seen": ("sensor", "Last seen", {"device_class":"timestamp"}),
    "last_bay": ("sensor", "Last bay", {"icon":"mdi:home-outline"}),
    "days_seen": ("sensor", "Days attended", {"icon":"mdi:calendar-check"}),
    "days_elapsed": ("sensor", "Days registered", {"icon":"mdi:calendar"}),
    "attendance": ("sensor", "Attendance", {"unit_of_measurement":"%", "state_class":"measurement", "suggested_display_precision":1}),
    "status": ("sensor", "Status", {"device_class":"enum", "options":["green","yellow","red"]}),
    "delete": ("button", "Delete", {"icon":"mdi:delete", "entity_category":"config", "enabled_by_default":False}),
}


def config_topic(tag, field):
    component = FIELDS[field][0]
    return f"homeassistant/{component}/chooks_{tag}_{field}/config"


def state_topic(tag, field):
    return f"chooks/chicken/{tag}/{field}"


def config_messages(hen):
    tag = hen["tag"]
    for field, (component, title, extra) in FIELDS.items():
        uid = f"chooks_{tag}_{field}"
        config = {"name": f"{hen['name']} {title}", "unique_id":uid,
                  "default_entity_id":f"{component}.{uid}",
                  "device":{"identifiers":["chooks_rfid"],"name":"Chooks","model":"RFID Chicken Registry"},
                  "qos":1, **extra}
        if field != "delete":
            config["state_topic"] = state_topic(tag, field)
        if field == "name":
            config["command_topic"] = f"chooks/command/{tag}/rename"
        if field == "delete":
            config.update(command_topic=f"chooks/command/{tag}/delete", payload_press="DELETE")
        yield config_topic(tag, field), json.dumps(config, ensure_ascii=False)


def state_messages(hen):
    for field in FIELDS:
        if field != "delete":
            yield state_topic(hen["tag"], field), str(hen[field])


def removal_messages(tag):
    for field in FIELDS:
        yield config_topic(tag, field), ""
        if field != "delete":
            yield state_topic(tag, field), ""


def total_messages(hens):
    hens = list(hens)
    for field, label, value in (("registered_chooks", "Registered Chooks", len(hens)),
                                ("total_visits", "Total Visits", sum(hen["scans"] for hen in hens))):
        uid = f"chooks_registry_{field}"
        topic = f"chooks/registry/{field}"
        config = {"name":label, "unique_id":uid, "default_entity_id":f"sensor.{uid}",
                  "state_topic":topic, "qos":1, "icon":"mdi:counter",
                  "device":{"identifiers":["chooks_rfid"],"name":"Chooks","model":"RFID Chicken Registry"}}
        yield f"homeassistant/sensor/{uid}/config", json.dumps(config)
        yield topic, str(value)
