"""Constants."""

DOMAIN = "smart_ir_hub"

CONF_PLATFORM = "platform"
CONF_BRAND = "brand"
CONF_CODE = "code"
CONF_EMITTER = "emitter"
CONF_RECEIVER = "receiver"
CONF_TEMPERATURE_SENSOR = "temperature_sensor"
CONF_HUMIDITY_SENSOR = "humidity_sensor"
# Options: {key name: Pronto code} learned from a remote or downloaded.
CONF_LEARNED = "learned"
# The codeset of a downloaded appliance, kept in the entry.
CONF_CODESET = "codeset"
# Optional sensor that tells whether the appliance really runs.
CONF_POWER_SENSOR = "power_sensor"
# A numeric power sensor above this many watts means "on".
POWER_THRESHOLD_W = 5.0
# An appliance with no codeset, only learned keys.
PLATFORM_CUSTOM = "custom"

# A receiver next to the emitter hears our own sends; ignore them this long.
ECHO_WINDOW_S = 1.5
# Pause between two presses of the same transmission sequence.
SEND_GAP_S = 0.5
