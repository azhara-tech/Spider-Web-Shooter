import time
import network
import urequests as requests
import json
from umqtt.simple import MQTTClient

BASE = "http://moonhub.moonpreneur.com/LMSService/api"
SECURITY_KEY = "IOI2R-RO1WTR-PMQWRT-PRS70-L2TPN"
TOKEN_PATH = "/Account/getUserToken"
IP_ADDRESS = "127.0.0.1"
FIRMWARE = "moonio-1.1"

def use_environment(base, security_key, token_path=None):
    """Point this module at a different environment. Call before connecting."""
    global BASE, SECURITY_KEY, TOKEN_PATH
    BASE = base.rstrip("/")
    SECURITY_KEY = security_key
    if token_path:
        TOKEN_PATH = token_path

def url(path):
    """Absolute URL for an API path, e.g. url("/IOT/UserProfile")."""
    return BASE + path

_UNRESERVED = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"

def _quote(value):
    """`value` as it can sit in a query string: every byte but A-Z a-z 0-9 - . _ ~ as %XX.

    urequests writes the URL into the request line as it is, so a space in a token
    (an unedited "Put the device token here") split that line, and the server
    answered 400 before its token check could say what was wrong.
    """
    out = ""
    for b in str(value).encode():
        c = chr(b)
        out += c if c in _UNRESERVED else "%%%02X" % b
    return out

_verbose = False

def verbose(on=True):
    """Show (True) or hide (False) the per-call trace lines. Errors always print."""
    global _verbose
    _verbose = bool(on)

def _trace(message):
    """print(), but only while moon.verbose(True) is in force."""
    if _verbose:
        print(message)

_failing = {}
REPEAT_EVERY = 60

def _error(key, message):
    """Report a failure against `key`. Identical repeats fold; nothing is dropped."""
    entry = _failing.get(key)
    if entry is not None and entry[0] == message:
        entry[1] += 1
        if entry[1] % REPEAT_EVERY == 0:
            print("%s  (still failing, x%d)" % (message, entry[1]))
        return
    _failing[key] = [message, 1]
    print(message)

def _ok(key):
    """Note that `key` worked. Closes its run of folded failures, and says so."""
    entry = _failing.get(key)
    if entry is not None:
        del _failing[key]
        print("Recovered after %d failure(s): %s" % (entry[1], entry[0]))

_tokens = {"user": None, "device": None}

def setup(user_token, device_token):
    """Remember your two tokens once, so no later call has to repeat them."""
    _tokens["user"] = user_token
    _tokens["device"] = device_token

def _pair(device_token, user_token):
    """The tokens for a call: the ones passed in, else the stored pair."""
    device_token = device_token or _tokens["device"]
    user_token = user_token or _tokens["user"]
    if not device_token or not user_token:
        raise ValueError(
            "No tokens. Call moon.setup(user_token, device_token) first, "
            "or pass them to this call."
        )
    return device_token, user_token

def _headers(user_token, device_token):
    """Auth for the two endpoints a running program uses.

    Note what is NOT here: no bearer, no e-mail address. GetComponentStatus and
    UpdateComponentStatus authenticate on this token PAIR alone.
    """
    return {
        "Content-Type": "application/json",
        "user-token": user_token,
        "device-token": device_token,
    }

def _refused(key, reason):
    """Report a call the cloud turned down. Only its token check turns one down, so
    the tokens are what to check: mistyped, another device's, or the two swapped.

    The LMS answers such a call with HTTP 200 and the reason as `result`. The IoT
    service split out of it answers 401 instead, and its envelope drops the reason,
    which was the same "Permission denied".
    """
    _error(key, "%s: LMS refused the call: %s, check tokens."
                % (key, reason or "(no message)"))

def _rows(data, key="lms"):
    """The `result` array from an LMS reply, or None if the call really failed."""
    result = data.get("result")
    if isinstance(result, str):
        _refused(key, result.strip('"'))
        return None
    if result is None or (isinstance(result, list) and not result):
        _error(key, "%s: no rows. The call itself SUCCEEDED, so the id is what to "
                    "check — run discover_ids.py and compare it against the cards "
                    "on this device." % key)
        return None
    if isinstance(result, list):
        return result
    _error(key, "%s: unexpected reply — result was %s, expected a list. (%s)"
                % (key, str(result), data.get("message") or ""))
    return None

def _accepted(data, key):
    """True when a WRITE was accepted. Rows are not required; a refusal still fails."""
    result = data.get("result")
    if isinstance(result, str):
        _refused(key, result.strip('"'))
        return False
    if data.get("isError"):
        _error(key, "%s: LMS reported an error: %s"
                    % (key, data.get("message") or "(no message)"))
        return False
    return True

def _value_of(text, desc):
    """What the card is showing, from the two fields that might be carrying it."""
    value = str(text if text is not None else "")
    if value:
        return value
    return str(desc if desc is not None else "")

def _saved_network():
    """The network this board was set up for, or (None, None)."""
    try:
        import wifi_config
    except ImportError:
        return None, None
    return getattr(wifi_config, "SSID", None), getattr(wifi_config, "PASSWORD", "")

def connect(ssid=None, password=None):
    """Join the network. Raises ConnectionError if it cannot."""
    if ssid is None:
        ssid, password = _saved_network()

    if not ssid:
        if getattr(network, "SIMULATED", False):
            ssid, password = "MoonTinker", ""
        else:
            raise OSError(
                "No Wi-Fi saved on this board. Use the Wi-Fi button in the toolbar "
                "to set one up — it only needs doing once per board."
            )

    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    retries = 5
    while not wlan.isconnected() and retries > 0:
        print("Connecting to WiFi '%s'..." % ssid)
        wlan.connect(ssid, password)
        time.sleep(2)
        retries -= 1

    if not wlan.isconnected():
        print("Failed to connect to WiFi.")
        raise ConnectionError("Unable to connect to WiFi.")

    print("WiFi connected:", wlan.ifconfig())

_client = None
_topic_root = ""
_subscribed = set()
_state = {}          
_last_ping = 0

def _now_ms():
    """Milliseconds, from whatever clock this board has.
    An ESP8266 without NTP counts from its own boot, so this is NOT a real unix
    timestamp — and that is fine. ts is only ever compared with other messages on the
    SAME topic from the SAME publisher.
    """
    return int(time.time() * 1000)

def _split_broker_url(broker_url):
    """Splits mqtts://host:8883/path into (host, port, ssl).
    The service hands out a URL because that is what a browser needs; umqtt.simple
    wants the three pieces. In the simulator this is undone again — a Web Worker has
    no raw TCP, so it connects over WebSocket regardless — which is exactly why this
    sketch is allowed to stay this simple.
    """
    ssl = False
    rest = broker_url
    if "://" in broker_url:
        scheme, rest = broker_url.split("://", 1)
        ssl = scheme in ("mqtts", "wss", "ssl")

    host = rest.split("/", 1)[0]
    port = 0
    if ":" in host:
        host, port_text = host.split(":", 1)
        try:
            port = int(port_text)
        except ValueError:
            port = 0
    if port == 0:
        port = 8883 if ssl else 1883
    return host, port, ssl

def credentials(device_token=None, user_token=None):
    """Ask the service where the broker is and for a token to reach it.

    Raises OSError when MQTT is not available, which is the signal to stay on HTTP.
    The board never derives a topic and never holds a broker password: it asks, with
    the token pair it already has, and gets a JWT that expires in an hour.
    """
    device_token, user_token = _pair(device_token, user_token)
    response = requests.get(url("/IOT/GetMqttCredentials") + "?client_kind=dev",
                            headers=_headers(user_token, device_token))
    try:
        if response.status_code != 200:
            raise OSError("GetMqttCredentials -> %s: %s"
                          % (response.status_code, response.text))
        rows = _rows(response.json(), "GetMqttCredentials")
        if rows is None:
            raise OSError("GetMqttCredentials returned no credentials")

        row = rows[0]
        if not row.get("enabled"):
            raise OSError("MQTT is switched off for this service")
        return row
    finally:
        response.close()

def _on_message(topic, msg):
    """Called by check()/idle() for every message.

    BOTH arguments are bytes, exactly as on hardware — which is why this decodes
    rather than comparing a str to a bytes.
    """
    try:
        topic_text = topic.decode()
        payload = json.loads(msg.decode())
    except Exception as e:
        print("MQTT: unreadable message:", e)
        return

    parts = topic_text.split("/")
    if len(parts) < 2 or parts[-1] != "state":
        return
    try:
        component_id = int(parts[-2])
    except ValueError:
        return

    is_on = payload.get("st") is True
    value = _value_of(payload.get("txt"), payload.get("desc"))
    _state[component_id] = (is_on, value)
    _trace("MQTT: component %d -> %s (%s)" % (component_id, is_on, value))


def _connect_broker(device_token=None, user_token=None):
    """Connect, register the last will, announce this board. Idempotent."""
    global _client, _topic_root, _last_ping

    if _client is not None:
        return _client

    row = credentials(device_token, user_token)
    host, port, ssl = _split_broker_url(row.get("broker_url", ""))
    _topic_root = row.get("topic_root", "")
    if not _topic_root:
        raise OSError("GetMqttCredentials returned no topic_root")
    
    _client = MQTTClient(
        row.get("client_id", ""),
        host,
        port=port,
        user=row.get("username", "jwt"),
        password=row.get("password", ""),
        keepalive=60,
        ssl=ssl,
    )
    _client.set_callback(_on_message)

    _client.set_last_will(
        _topic_root + "/status",
        json.dumps({"online": False, "src": "lwt"}),
        retain=True,
        qos=1,
    )

    try:
        _client.connect(clean_session=False)
    except Exception:
        _client = None
        raise

    _last_ping = time.time()
    _client.publish(
        _topic_root + "/status",
        json.dumps({"online": True, "src": "dev", "ts": _now_ms(), "fw": FIRMWARE}),
        retain=True,
        qos=1,
    )
    print("MQTT: connected to %s:%d as %s" % (host, port, row.get("client_id", "")))
    return _client

def listen(*component_ids, **kw):
    """Switch this program to the fast lane. Returns True when it worked.

        moon.listen(component_id)
        moon.listen(led_id, fan_id)      # as many cards as you like

    Never raises. On failure it prints why and returns False, and every later status()
    falls back to the HTTP request it would have made anyway — so a broker that is
    down costs you latency, not a working program.

    The subscribe is where retain earns its keep: the broker replays the last command
    on the topic immediately, so if somebody switched the LED on while this board was
    unplugged, it comes up ON rather than waiting for the next tap. That is the most
    common objection to moving off polling, answered by the protocol.
    """
    device_token = kw.get("device_token")
    user_token = kw.get("user_token")
    try:
        _connect_broker(device_token, user_token)
        for component_id in component_ids:
            if component_id in _subscribed:
                continue
            topic = "%s/c/%d/state" % (_topic_root, component_id)
            _client.subscribe(topic, qos=1)
            _subscribed.add(component_id)
            print("MQTT: subscribed to", topic)
        return True
    except Exception as e:
        print("MQTT unavailable, staying on HTTP:", e)
        print("      (not fatal — status() still works, one request per call)")
        return False

def listening(component_id=None):
    """True when the fast lane is up (and, if asked, subscribed to this card)."""
    if _client is None:
        return False
    if component_id is None:
        return True
    return component_id in _subscribed

def check(wait=False):
    """Collect whatever has arrived. Returns immediately unless wait=True."""
    if _client is None:
        return 0
    if wait:
        return _client.wait_msg()
    return _client.check_msg()

def ping(every=30):
    """Keepalive. umqtt.simple will NOT do this for you, and a missed keepalive is a
    disconnect that looks exactly like a Wi-Fi fault. Call it inside your loop; it
    only sends when `every` seconds have passed.
    """
    global _last_ping
    if _client is None:
        return
    if time.time() - _last_ping < every:
        return
    _last_ping = time.time()
    _client.ping()


def idle(seconds=1):
    """Wait for the next thing to happen — the loop's one pause, either lane.

    On the fast lane this blocks on the socket, so a tap arrives the moment it is sent
    and nothing is sent while nothing changes. On HTTP it is just a sleep, and
    `seconds` is your poll interval.

    Use this instead of time.sleep() and the same loop runs on both lanes.

    NEVER pass 0 on the HTTP lane: that is not "a short wait", it is no wait at all,
    and the program will re-issue a request the instant the previous one returns.
    That is why this floors it at one second rather than trusting the argument.
    """
    if _client is None:
        time.sleep(seconds if seconds and seconds > 0 else 1)
        return
    check(wait=True)
    ping()

def stop():
    """Close the connection. The broker then publishes this board's last will, so the
    app shows it offline straight away rather than after a keepalive timeout.
    """
    global _client, _topic_root, _subscribed, _state
    if _client is None:
        return
    try:
        _client.disconnect()
    except Exception as e:
        print("MQTT: disconnect failed:", e)
    _client = None
    _topic_root = ""
    _subscribed = set()
    _state = {}

def status(component_id, device_token=None, user_token=None):
    """Read one component. Returns (is_on, value) — ALWAYS a 2-tuple."""
    if listening(component_id):
        try:
            check(wait=False)
            ping()
        except Exception as e:
            _error("mqtt:%s" % component_id, "MQTT: read failed: %s" % e)
        return _state.get(component_id, (False, ""))

    device_token, user_token = _pair(device_token, user_token)
    key = "status:%s" % component_id
    request_url = (url("/IOTDevice/GetComponentStatus")
                   + "?device_component_id=%s&device_token=%s"
                   % (_quote(component_id), _quote(device_token)))

    retries = 3
    while retries > 0:
        try:
            response = requests.get(request_url, headers=_headers(user_token, device_token))
            try:
                _trace("Status %s -> %s: %s" % (component_id, response.status_code, response.text))

                if response.status_code == 401:
                    _refused(key, "Permission denied")
                    return False, ""

                if response.status_code != 200:
                    _error(key, "Failed to read component %s -> %s: %s"
                                % (component_id, response.status_code, response.text))
                    return False, ""

                rows = _rows(response.json(), key)
                if rows is None:
                    return False, ""

                row = rows[0]
                is_on = str(row.get("device_status", "")).lower() == "true"
                _ok(key)
                return is_on, _value_of(row.get("component_text"), row.get("component_desc"))
            finally:
                response.close()
        except Exception as e:
            _error(key, "HTTP Request Error on %s: %s" % (component_id, e))
            retries -= 1
            if retries > 0:
                time.sleep(2)

    return False, ""

def send(component_id, value, component_desc="Text", on=True,
         device_token=None, user_token=None):
    """Write one value to a component. Returns True when it went.

    `value` is sent as text — that is what the API's component_text field is. Send a
    plain number for a text box; comma-join several (as the published DHT sketch does
    with "temp,humidity,threshold") when one card shows more than one figure.

    `component_desc` is a type tag the app matches on, so it depends on the card. A
    Text card displays whatever you send it, so a bare number works. A Sensor slot is
    typed — Sen1 DHT, Sen3 gas, Sen4 soil, Sen5 ultrasonic — and expects that sensor's
    format. Aim a bare number at a Text card.

    On the fast lane this publishes to the card's /value topic, retained — so a phone
    app opened two minutes from now draws the current reading immediately instead of
    an empty card. QoS 0, because a lost sample is replaced a second later and an ack
    per reading would cost this chip a round trip and the RAM to hold the message.
    """
    if listening():
        try:
            _client.publish(
                "%s/c/%d/value" % (_topic_root, component_id),
                json.dumps({
                    "st": bool(on),
                    "txt": str(value),
                    "desc": component_desc,
                    "src": "dev",
                    "ts": _now_ms(),
                }),
                retain=True,
                qos=0,
            )
            ping()
            return True
        except Exception as e:
            _error("mqtt-send:%s" % component_id,
                   "MQTT: send failed, trying HTTP: %s" % e)

    device_token, user_token = _pair(device_token, user_token)
    payload = {
        "device_component_id": component_id,
        "device_token": device_token,
        "status": on,
        "component_desc": component_desc,
        "component_text": str(value),
    }

    key = "send:%s" % component_id

    retries = 3
    while retries > 0:
        try:
            response = requests.post(
                url("/IOTDevice/UpdateComponentStatus"),
                json=payload, headers=_headers(user_token, device_token))
            try:
                _trace("Update -> %s: %s" % (response.status_code, response.text))
                if response.status_code == 200:
                    sent = _accepted(response.json(), key)
                    if sent:
                        _ok(key)
                    return sent
                if response.status_code == 401:
                    _refused(key, "Permission denied")
                    return False
                _error(key, "Failed to send value to %s -> %s: %s"
                            % (component_id, response.status_code, response.text))
                return False
            finally:
                response.close()
        except Exception as e:
            _error(key, "Error sending value to %s: %s" % (component_id, e))
            retries -= 1
            if retries > 0:
                time.sleep(2)

    return False

def read_back(component_id, device_token=None, user_token=None):
    """Read a component straight back, to see what the cloud actually stored."""
    device_token, user_token = _pair(device_token, user_token)
    request_url = (url("/IOTDevice/GetComponentStatus")
                   + "?device_component_id=%s&device_token=%s"
                   % (_quote(component_id), _quote(device_token)))
    try:
        response = requests.get(request_url, headers=_headers(user_token, device_token))
        print("Read back -> %s: %s" % (response.status_code, response.text))
        response.close()
    except Exception as e:
        print("Error reading back:", e)

_bearers = {}

def login(username, password, security_key=None):
    """Exchange a login for a bearer token. Returns None if the login failed."""
    if username in _bearers:
        return _bearers[username]

    payload = {
        "userName": username,
        "password": password,
        "ipAddress": IP_ADDRESS,
        "rememberMe": True,
    }
    print("Logging in as", username)
    try:
        response = requests.post(url(TOKEN_PATH), json=payload, headers={
            "Content-Type": "application/json",
            "Security-key": security_key or SECURITY_KEY,
        })
        print("Token response status:", response.status_code)
        if response.status_code != 200:
            print("Error in token API call:", response.status_code, response.text)
            return None
        rows = _rows(response.json(), "getUserToken")
        if rows is None:
            return None
        token = rows[0].get("token")
        if not token:
            print("Login succeeded but carried no token.")
            return None
        _bearers[username] = token
        print("Bearer token received (%d chars)" % len(str(token)))
        return token
    except Exception as e:
        print("Error fetching token:", e)
        return None

def validate(bearer_token, device_token, user_email):
    """Tell the LMS this device is being used. Returns True when it accepted."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + str(bearer_token),
        "security-key": SECURITY_KEY,
    }
    payload = {"device_token": device_token, "user_email": user_email}

    retries = 3
    while retries > 0:
        try:
            response = requests.post(
                url("/IOT/ValidateDeviceDetails"), json=payload, headers=headers)
            print("Validate ->", response.status_code)
            if response.status_code == 200:
                print("Validation successful")
                return True
            print("Failed validation:", response.status_code, response.text)
            retries -= 1
        except Exception as e:
            print("Validation error:", e)
            retries -= 1
            if retries > 0:
                time.sleep(2)

    return False
