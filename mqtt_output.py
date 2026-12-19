"""MQTT telemetry; never subscribes to any topic."""
import json
import logging
import threading

import paho.mqtt.client as mqtt

LOG = logging.getLogger(__name__)
BASE = "switchbot_ble_bridge"
SENSORS = {
    "lock_status": ("Lock Status", {}),
    "lock_battery": ("Lock Battery", {"device_class": "battery", "unit_of_measurement": "%"}),
    "keypad_battery": ("Keypad Battery", {"device_class": "battery", "unit_of_measurement": "%"}),
    "last_user": ("Last User", {}),
    "identification_latency": ("Identification Latency", {"unit_of_measurement": "ms"}),
}
EVENTS = {
    "keypad_activity": ("Keypad Activity", "keypad_activity"),
    "arrival_detected": ("Arrival Detected", "keypad_unlock"),
    "arrival_identified": ("Arrival Identified", "fingerprint_unlock"),
}


class Output:
    def __init__(self, config):
        self.cache = {}
        self.guard = threading.RLock()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=BASE)
        self.client.username_pw_set(config["username"], config["password"])
        if config.get("tls"):
            self.client.tls_set(ca_certs=config.get("ca_certs"))
        self.client.will_set(BASE + "/availability", "offline", qos=1, retain=True)
        self.client.on_connect = self.connected
        self.client.connect_async(config["host"], config.get("port", 1883), 30)

    def publish(self, topic, payload, retain=True):
        info = self.client.publish(topic, payload, qos=1, retain=retain)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            LOG.warning("MQTT publish not immediately accepted: %s", info.rc)
        return info

    def connected(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            LOG.warning("MQTT connection refused")
            return
        with self.guard:
            common = {"availability_topic": BASE + "/availability",
                      "device": {"identifiers": [BASE], "name": "SwitchBot BLE Bridge",
                                 "manufacturer": "SwitchBot", "model": "Lock Ultra + Keypad Touch"}}
            for key, (name, extra) in SENSORS.items():
                config = dict(common, name=name, unique_id=BASE+"_"+key,
                              state_topic=BASE+"/state/"+key, **extra)
                self.publish(f"homeassistant/sensor/{BASE}/{key}/config", json.dumps(config))
            for key, (name, event_type) in EVENTS.items():
                config = dict(common, name=name, unique_id=BASE+"_"+key,
                              state_topic=BASE+"/event/"+key, event_types=[event_type])
                if key == "arrival_detected":
                    config["device_class"] = "doorbell"
                self.publish(f"homeassistant/event/{BASE}/{key}/config", json.dumps(config))
            for key, value in self.cache.items():
                self.publish(BASE+"/state/"+key, str(value))
            self.publish(BASE+"/availability", "online")

    def emit(self, key, value):
        with self.guard:
            if key in SENSORS:
                self.cache[key] = value
                if self.client.is_connected():
                    self.publish(BASE+"/state/"+key, str(value))
            elif key in EVENTS:
                if not self.client.is_connected():
                    raise RuntimeError("MQTT unavailable for event")
                info = self.publish(BASE+"/event/"+key, json.dumps(value), retain=False)
                if info.rc != mqtt.MQTT_ERR_SUCCESS:
                    raise RuntimeError("MQTT event publish rejected")

    def confirmed_event(self, key, value):
        if not self.client.is_connected():
            raise RuntimeError("MQTT unavailable")
        info = self.publish(BASE+"/event/"+key, json.dumps(value), retain=False)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError("MQTT publish rejected")
        info.wait_for_publish(timeout=5)
        if not info.is_published():
            raise RuntimeError("MQTT acknowledgment timeout")

    def start(self):
        self.client.loop_start()

    def close(self):
        if self.client.is_connected():
            info = self.publish(BASE+"/availability", "offline")
            info.wait_for_publish(timeout=3)
        self.client.disconnect()
        self.client.loop_stop()
