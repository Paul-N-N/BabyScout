from lib import utils
from lib.https import CertificateError  # importing it turns on certificate checks
import urequests as requests
import ujson as json
import uos as os
import time


# Request timeouts (seconds).
# CONNECT_TIMEOUT: the short "is BabyBuddy up?" probe in the boot/wait loop.
#   Kept short so the LED can re-blink + retry quickly instead of hanging on a
#   slow Cloudflare 502.
# ACTION_TIMEOUT: a real recording (button press). A live BabyBuddy call is
#   well under a second, so 15 s only matters when the network is stalled -
#   and capping it makes a stuck request fail fast + clearly instead of
#   hanging the whole device forever (the action retry + FAILED screen in
#   app.py is the last-resort net).
CONNECT_TIMEOUT = 5
ACTION_TIMEOUT = 15


# Short reasons (max 16 chars) that callers also act on.
TOO_LONG = "Timer too long"
OVERLAP = "Overlaps entry"

# How long a request whose reply was lost is remembered, so that repeating it
# (the automatic retry, or a caregiver pressing again after FAILED) first
# checks whether it had arrived.
UNCONFIRMED_MS = 60000


class ApiError(ValueError):
    """
    BabyBuddy (or something in front of it) answered, but not usefully.

    code: the HTTP status, so callers can tell 4xx (don't retry) from 5xx.
    A subclass on purpose: MicroPython cannot set attributes on built-in
    exceptions (ValueError().code = 400 raises AttributeError), CPython can.
    """
    def __init__(self, message, code=None, reason=None):
        super().__init__(message)
        self.code = code
        self.reason = reason


class ConnectError(OSError):
    """BabyBuddy could not be reached; reason is the short text for the OLED."""
    def __init__(self, message, reason):
        super().__init__(message)
        self.reason = reason


class NotConfirmed(Exception):
    """A request may or may not have been recorded; repeating it is not safe."""
    reason = "Check BabyBuddy"


def _may_have_arrived(error):
    """
    False only when the request certainly did not take effect: BabyBuddy
    rejected it (4xx), or it was never sent (no DNS, no route, refused, or a
    server that failed the certificate check).
    """
    if isinstance(error, CertificateError):
        return False
    code = getattr(error, "code", None)
    if code is not None:
        return not 400 <= code < 500
    if isinstance(error, OSError) and error.args and isinstance(error.args[0], int):
        number = error.args[0]
        return not (-255 <= number < 0 or number in (111, 113))
    return True


def _response_reason(status, body):
    """Short cause (max 16 chars, one OLED line) for an unusable response."""
    body = body or b""
    # Cloudflare Access answers for BabyBuddy: a sign-in page (HTTP 200 after
    # the redirect) or, with only a Service Auth policy, a 403 page.
    if b"Cloudflare Access" in body or b"cloudflareaccess.com" in body:
        return "Access blocked"
    if status is None or status < 400:
        return "Bad response"
    if status >= 500:
        return "BabyBuddy down"
    if status == 400 and b"Duration too long" in body:
        return TOO_LONG
    if status == 400 and b"intersects" in body:
        return OVERLAP
    # Only BabyBuddy's own JSON says anything about the token; an HTML 403
    # comes from something in front of it (e.g. a WAF).
    if status in (401, 403) and body[:1] == b"{":
        return "Bad BB token"
    return "Rejected (" + str(status) + ")"


def error_reason(error):
    """Short cause (max 16 chars, one OLED line) for any request exception."""
    reason = getattr(error, "reason", None)
    if isinstance(reason, str):
        return reason
    if isinstance(error, OSError):
        number = error.args[0] if error.args else None
        if isinstance(number, int):
            # lwIP reports DNS failures as small negatives (-2 = name not
            # found) and mbedTLS its own errors as large ones (e.g. -30592).
            if number < -255:
                return "TLS error"
            if number < 0 or number == 113:  # 113 = EHOSTUNREACH
                return "No DNS/network"
        return "No reply"
    if isinstance(error, IndexError):
        return "No children"  # next_child() on an empty BabyBuddy
    if isinstance(error, (ValueError, KeyError)):
        return "Bad response"
    return "Internal error"


class Scout:
    """
    Object for handling interactions with BabyBuddy Instance

    params:

        base_url(str): url that points to the babybuddy api e.g. 192.168.1.20:32000/api/
    """
    # Returns the epoch time, or None while the clock is not set (see main loop).
    clock = None

    def __init__(self, base_url, timeout=CONNECT_TIMEOUT):
        self._init_state()
        # Normalise the trailing slash once: send_api_request() builds URLs as
        # base_url + path + "/", so a BASE_URL without it would 404.
        if base_url and not base_url.endswith("/"):
            base_url += "/"
        self.base_url = base_url
        self.children = []
        self.init_children(timeout=timeout)
        self.child_index = None

    def _init_state(self):
        self._pending = None  # (key, ticks, detail) of an unconfirmed request
        self._started = {}  # timer id -> how it was started on this device
        self._last_change = None  # id of the last diaper we saw recorded

    def _take_pending(self, key):
        """Detail of a recent unconfirmed request like this one, or None."""
        pending = self._pending
        self._pending = None
        if pending is None or pending[0] != key:
            return None
        age = time.ticks_diff(time.ticks_ms(), pending[1])
        return pending[2] if 0 <= age < UNCONFIRMED_MS else None

    def _set_pending(self, key, detail):
        self._pending = (key, time.ticks_ms(), detail)

    def init_children(self, timeout=CONNECT_TIMEOUT):
        """
        Since children can be assigned numbers that may not be sequential, find and store them for later.
        Creates a list of children ids

        timeout(float): seconds before this "is BabyBuddy up?" probe gives up.
            Kept short so the wait loop re-blinks + retries quickly instead of
            hanging on a slow 502 from the Cloudflare tunnel.
        """
        path = "children"
        children = send_api_request(self.base_url, path, timeout=timeout)["results"]
        for child in children:
            self.children.append(child["id"])

    def send_data(self, child_id, activity, data=None):
        """
        Method for sending api request for specific activities for a specific child

        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
            activity(str): String identifier of the activity being performed
            data(dict): Dictionary containing extra information e.g. timers etc.

        """
        # Copy so the caller's dict is never mutated (the old default {} was
        # shared between calls and got a "child" key added on every request).
        payload = dict(data) if data else {}
        payload["child"] = child_id
        return send_api_request(self.base_url, activity, data=payload)

    def resolve_timers(self, child_id, activity, data=None, label=None):
        """
        Toggle a timed activity (feedings, sleep, ...):
          - no timer running  -> START one (first press).
          - timer(s) running  -> END them, which records the activity with its
                                elapsed time. ALL matching timers are stopped:
                                duplicates left behind by the phone app would
                                otherwise need one press each.

        BabyBuddy's timers do not say HOW the baby is fed, so a feeding started
        on this device is saved with the button that started it, whichever
        feeding button stops it. (Not remembered across a restart.)

        Robustness:
          * 'Duration too long' means the timer can never be recorded, so it is
            cleared. Any other rejection (e.g. it overlaps another entry) keeps
            the timer: deleting it would lose the session.
          * A lost reply is AMBIGUOUS: the request may have been applied. The
            timer list is re-read, now or (if that fails too) on the next
            press, so a repeated toggle cannot start a timer right after a
            successful stop, or stop one right after a successful start.

        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
            activity(str): String identifier of the activity being performed
            data(dict): Dictionary containing any additional data that needs to be sent during the event
            label(str): Human-friendly name used in the log messages (defaults to the activity)

        returns dict: {"label": <name>, "started": True|False, "id": <timer id>}
            so the caller can show "started" vs "ended <duration>" and keep
            tracking the running timer (see refresh_timer_state).
        """
        name = label or activity
        key = (child_id, activity)
        detail = self._take_pending(key)
        try:
            matching = self._matching(child_id, activity)
        except Exception:
            if detail is not None:
                self._set_pending(key, detail)
            raise
        if detail == "start" and matching:
            return self._note_started(matching[0], name, data)
        if detail not in (None, "start"):
            running = [timer["id"] for timer in matching]
            if not [timer_id for timer_id in detail if timer_id in running]:
                return self._ended(detail[0], name)

        if matching:
            return self._stop_timers(key, matching, data, name)
        try:
            timer = self.set_timer(child_id, activity)
        except Exception as e:
            if not _may_have_arrived(e):
                raise
            self._set_pending(key, "start")
            try:
                matching = self._matching(child_id, activity)
            except Exception:
                raise e
            self._pending = None
            if not matching:
                raise e
            timer = matching[0]
        return self._note_started(timer, name, data)

    def _matching(self, child_id, activity):
        """Running timers for this activity, oldest first."""
        timers = [
            timer for timer in self.list_timers(child_id)
            if timer.get("name") == activity
        ]
        timers.sort(key=lambda timer: utils.iso_to_epoch(timer.get("start")) or 0)
        return timers

    def _note_started(self, timer, name, data):
        self._started[timer["id"]] = {
            "label": name, "data": data, "ticks": time.ticks_ms()}
        utils.log("Started " + name + " - press again to stop & record it.")
        return {"label": name, "started": True, "id": timer["id"]}

    def _ended(self, timer_id, name):
        started = self._started.pop(timer_id, None)
        if started:
            name = started["label"]
        utils.log("Recorded " + name + ".")
        return {"label": name, "started": False, "id": timer_id}

    def _stop_timers(self, key, matching, data, name):
        """Stop + record each timer. Raises only if none could be recorded."""
        activity = key[1]
        ids = [timer["id"] for timer in matching]
        recorded = None  # id of the first timer recorded ...
        since = None  # ... and when it started
        rejected = None
        for timer in matching:
            timer_id = timer["id"]
            started = self._started.get(timer_id)
            # Only a feeding depends on the start button. Pumping must use the
            # volume set when it is stopped.
            chosen = started["data"] if started and activity == "feedings" else data
            payload = dict(chosen) if chosen else {}
            payload["timer"] = timer_id
            try:
                send_api_request(self.base_url, activity, data=payload)
            except Exception as e:
                if _may_have_arrived(e):
                    # Was it applied before the reply was lost?
                    self._set_pending(key, ids)
                    try:
                        running = [t["id"] for t in self._matching(*key)]
                    except Exception:
                        raise e
                    self._pending = None
                    if timer_id in running:
                        raise e
                else:
                    reason = getattr(e, "reason", None)
                    # Oldest first, so a duplicate overlapping the entry just
                    # recorded lies inside it: nothing is lost by clearing it.
                    duplicate = reason == OVERLAP and since is not None
                    if reason == TOO_LONG or duplicate:
                        self._clear_rejected(timer_id, name, reason)
                    if not duplicate:
                        rejected = e
                    continue
            if recorded is None:
                recorded = timer_id
                since = utils.iso_to_epoch(timer.get("start"))
            ids = [i for i in ids if i != timer_id]
        if recorded is None:
            raise rejected
        return self._ended(recorded, name)

    def _clear_rejected(self, timer_id, name, reason):
        try:
            self.clear_timer(timer_id)
            utils.log("Cleared a " + name + " timer (" + reason + ").")
        except Exception as e:
            utils.log("Could not clear a " + name + " timer (" + reason +
                      "), clear it in BabyBuddy: " + str(e))

    def timers_shown(self):
        """
        The display now shows BabyBuddy's real timers, so the next press is a
        fresh decision, not a repeat of an unconfirmed one.
        """
        if self._pending and len(self._pending[0]) == 2:  # (child, activity)
            self._pending = None

    def started_here(self, timer_id):
        """{"label", "ticks"} of a timer started on this device, or None."""
        return self._started.get(timer_id)

    def set_timer(self, child_id, activity):
        """
        Call that instantiates a new timer

        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
            activity(str): String identifier of the activity being performed
        """
        path = "timers"
        timer = send_api_request(
            self.base_url, path=path, data={"child": child_id, "name": activity}
        )
        return timer

    def list_timers(self, child_id):
        """
        Return ALL active timers for this child, any activity type.
        Used to notice timers started or ended elsewhere (e.g. the BabyBuddy
        app on a phone) so the Pico's display can still reflect them.

        params:
            child_id(int): child whose timers to list
        """
        timer_response = send_api_request(self.base_url, path="timers")
        timers = [
            t for t in timer_response.get("results", [])
            if t.get("child") == child_id
        ]
        # Forget timers that ended elsewhere.
        running = [t.get("id") for t in timers]
        for timer_id in list(self._started):
            if timer_id not in running:
                del self._started[timer_id]
        return timers

    def clear_timer(self, timer_id):
        """
        Cancel (delete) a running timer WITHOUT recording it. Used to discard a
        stale timer (one left running so long that BabyBuddy rejects it as
        'Duration too long') so it can't keep failing on every press.
        """
        send_api_request(
            self.base_url, "timers/" + str(timer_id), method="delete", timeout=CONNECT_TIMEOUT
        )

    def sleep(self, child_id):
        """
        Toggle a sleep timer (first press starts, second stops + records).
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        return self.resolve_timers(child_id, "sleep", label="Sleep")

    def tummy_time(self, child_id):
        """
        Toggle a tummy-time timer (first press starts, second stops + records).
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        return self.resolve_timers(child_id, "tummy-times", label="Tummy Time")

    def breast_pump(self, child_id, amount=0):
        """
        Log a breast-pump session. BabyBuddy's 'pumping' event is TIMED (needs
        start + end) plus a required 'amount' (pumped volume, ml), so this
        reuses the same sleep / tummy-time start/stop toggle: first press
        STARTS it, second press ENDS + records it. BabyBuddy stamps the real
        times (the Pico has no clock). resolve_timers logs the status itself
        ("Started Breast Pump..." / "Recorded Breast Pump.").

        amount(int): pumped volume in ml - e.g. the value selected on the
            rotary encoder (0 = "pumped, volume not entered").
        """
        return self.resolve_timers(child_id, "pumping", data={"amount": amount}, label="Breast Pump")

    def _record_change(self, child_id, wet, solid):
        """
        Record a diaper change exactly once, even if BabyBuddy's reply is lost.

        After a lost reply the latest changes are checked, now or (if that
        fails too) on the next press, before anything is sent again. Matching
        needs the time, so with no clock NotConfirmed is raised instead.
        """
        key = (child_id, "changes", wet, solid)
        since = self._take_pending(key)
        if since is not None:
            try:
                if self._change_recorded(child_id, wet, solid, since):
                    return
            except Exception:
                self._set_pending(key, since)
                raise
        since = self.clock() if self.clock else None
        try:
            created = self.send_data(child_id, "changes", {"wet": wet, "solid": solid})
        except Exception as e:
            if not _may_have_arrived(e):
                raise
            if since is None:
                raise NotConfirmed("No reply, and no clock to check with: " + str(e))
            self._set_pending(key, since)
            try:
                found = self._change_recorded(child_id, wet, solid, since)
            except Exception:
                raise e
            self._pending = None
            if not found:
                raise e
            return
        if isinstance(created, dict):
            self._last_change = created.get("id")

    def _change_recorded(self, child_id, wet, solid, since):
        """Has BabyBuddy got this change, recorded since that time?"""
        response = send_api_request(self.base_url, "changes",
                                    query="child=" + str(child_id) + "&limit=5")
        for change in response.get("results", []):
            when = utils.iso_to_epoch(change.get("time"))
            if (change.get("wet") == wet and change.get("solid") == solid
                    and change.get("id") != self._last_change
                    # 5 s of slack between the two clocks
                    and when is not None and when >= since - 5):
                self._last_change = change.get("id")
                utils.log("The reply was lost, but the change was recorded.")
                return True
        return False

    def wet_diaper(self, child_id):
        """
        Log wet diaper for a given child
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        self._record_change(child_id, wet=True, solid=False)
        utils.log("Recorded Wet Diaper Change")

    def solid_diaper(self, child_id):
        """
        Log solid diaper for a given child
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        self._record_change(child_id, wet=False, solid=True)
        utils.log("Recorded Solid Diaper Change")

    def wet_solid_diaper(self, child_id):
        """
        Log wet and solif diaper for a given child
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        self._record_change(child_id, wet=True, solid=True)
        utils.log("Recorded Wet & Solid Diaper Change")

    def breast_feed(self, child_id):
        """
        Toggle a feeding timer (first press starts, second stops + records).
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        return self.resolve_timers(
            child_id, "feedings",
            {"type": "breast milk", "method": "both breasts"},
            label="Breast Feed",
        )

    def left_breast(self, child_id):
        """
        Toggle a feeding timer (first press starts, second stops + records).
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        return self.resolve_timers(
            child_id, "feedings",
            {"type": "breast milk", "method": "left breast"},
            label="Left Breast",
        )

    def right_breast(self, child_id):
        """
        Toggle a feeding timer (first press starts, second stops + records).
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        return self.resolve_timers(
            child_id, "feedings",
            {"type": "breast milk", "method": "right breast"},
            label="Right Breast",
        )

    def bottle_feed(self, child_id):
        """
        Toggle a feeding timer (first press starts, second stops + records).
        params:
            child_id(int): ID corresponding to child you wish to perform a specific action for
        """
        return self.resolve_timers(
            child_id, "feedings",
            {"type": "breast milk", "method": "bottle"},
            label="Bottle Feed",
        )

    def next_child(self):
        """
        Method that allows stepping to the next child in list, or returning back to the start
        """
        if len(self.children) == 0:
            raise IndexError("No children setup in BabyBuddy")
        if self.child_index == None:
            self.child_index = 0
            return self.children[0]
        max_index = len(self.children) - 1
        new_index = self.child_index + 1
        if new_index > max_index:
            new_index = 0
        self.child_index = new_index
        return self.children[new_index]

def connect_to_baby_buddy(base_url, retries=5, delay=2):
    """
    Ensure that connectivity can be established to a BabyBuddy instance.
    Retries a bounded number of times to ride out transient failures or a slow
    startup, then raises ConnectError (an OSError) so the caller can retry (rather than looping
    forever here or crashing on a non-JSON response).
    """
    reason = "No reply"
    for attempt in range(1, retries + 1):
        try:
            # Scout's default timeout is 5s (short), so this probe gives up
            # quickly -> the LED can re-blink + retry instead of hanging on a
            # slow Cloudflare 502. (Button actions use ACTION_TIMEOUT.)
            baby_buddy = Scout(base_url)
        except (OSError, ValueError) as e:
            # OSError: host unreachable / connection refused / timeout.
            # ValueError: a response came back but it wasn't valid JSON
            # (e.g. a captive-portal HTML page while BabyBuddy is down).
            reason = error_reason(e)
            utils.log(f"Failed to connect to BabyBuddy (attempt {attempt}/{retries}): {e}")
            time.sleep(delay)
            continue
        utils.log("Connected to BabyBuddy")
        return baby_buddy
    raise ConnectError("Failed to connect to BabyBuddy: " + reason, reason)


def _read_body(response):
    """
    The response body; for HTML only the first 1 KB. HTML is never BabyBuddy's
    API, its start is enough to identify it, and loading all of it can exhaust
    a fragmented heap (the Cloudflare Access sign-in page is 67 KB).
    """
    headers = getattr(response, "headers", None) or {}
    for name in headers:
        if name.lower() == "content-type" and "text/html" in headers[name].lower():
            return response.raw.read(1024)
    return response.content


def _parse_json_response(response, url):
    """
    Parse a BabyBuddy response as JSON. A non-JSON body (an HTML error page, a
    Cloudflare/origin error, a captive-portal or WAF block ...) is reported with
    the HTTP status and a body snippet so the cause is obvious, then ApiError
    is raised (the wait-loop treats it as "not ready yet" and keeps retrying).
    """
    body = _read_body(response)
    status = getattr(response, "status_code", None)

    # HTTP error (Cloudflare or the origin). Classify it so the operator knows
    # whether to keep waiting (5xx) or fix the config (4xx).
    if status is not None and not (200 <= int(status) < 300):
        s = int(status)
        if 500 <= s < 600:
            detail = ("HTTP " + str(s) + " = ORIGIN/SERVER error (BabyBuddy down or the "
                      "Cloudflare tunnel down). TRANSIENT - keep retrying; it will "
                      "connect the moment the origin comes back.")
        elif 400 <= s < 500:
            detail = ("HTTP " + str(s) + " = CLIENT error (400 = the request itself is "
                      "rejected, e.g. a feeding left running too long; 401/403 = bad "
                      "AUTHORIZATION; 404 = wrong BASE_URL path). Retrying is unlikely "
                      "to help.")
        else:
            detail = "HTTP " + str(s) + " (unexpected status) from " + url
        snippet = (body or b"")[:200]
        raise ApiError(detail + " from " + url + " Body[:200]=" + repr(snippet), code=s,
                       reason=_response_reason(s, body))

    # 204 No Content (a successful DELETE) has no body to parse.
    if status == 204:
        return None

    # 2xx (or unknown status) but the body is still not valid JSON.
    try:
        return json.loads(body)
    except (ValueError, TypeError):
        snippet = (body or b"")[:200]
        raise ApiError("HTTP " + str(status) + " from " + url +
                       " but body is not JSON: " + repr(snippet), code=status,
                       reason=_response_reason(status, body))


def send_api_request(base_url, path, headers=None, data=None, timeout=ACTION_TIMEOUT, method=None,
                     query=None):
    """
    Function used to send api requests to BabyBuddy Instance

    params:

        base_url(str): URL that points to BabyBuddy API
        path(str): Or activity to hit the correct api endpoint
        headers(dict): Contains necessary authorization headers
        data(dict): All data necessary to complete a api post request
        timeout(float): seconds before the request gives up. Defaults to
            ACTION_TIMEOUT (button recordings) so a stalled network fails
            fast + clearly; the boot probe passes CONNECT_TIMEOUT.
        method(str): optional "get" | "post" | "delete". When omitted it is
            inferred (POST if there is data, else GET), preserving the original
            behaviour. DELETE is used to clear a stale timer.
        query(str): optional query string, e.g. "limit=5".
    """
    secrets = utils.retrieve_auth_variables(
        utils.join_path(os.getcwd(), "secrets.json")
    )
    if secrets is None:
        raise ValueError(
            "Could not load secrets.json from the filesystem root - "
            "check the file exists and has valid AUTHORIZATION data"
        )
    # Copy the cached dict: per-request headers (User-Agent, Content-Type) must
    # not leak back into the cached secrets object.
    auth_variables = dict(secrets["AUTHORIZATION"])
    # Send a real User-Agent (urequests sends none by default; Cloudflare WAF can
    # block UA-less automated clients with a 403 HTML page).
    auth_variables["User-Agent"] = "BabyBuddy-Scout/1.0 (Raspberry Pi Pico W)"
    if headers:
        auth_variables.update(headers)
    url = base_url + path + "/"
    if query:
        url += "?" + query
    # timeout: bounds how long the Pico waits on the response (forwarded to the
    # socket) so a stalled request fails fast + clearly instead of hanging.
    m = method.lower() if method else ("post" if data else "get")

    body = None
    if m == "post":
        body = json.dumps(data)
        auth_variables["Content-Type"] = "application/json"
    if m == "delete":
        request = requests.delete
    elif m == "post":
        request = requests.post
    else:
        request = requests.get

    if timeout is not None:
        response = request(url=url, headers=auth_variables, data=body, timeout=timeout)
    else:
        response = request(url=url, headers=auth_variables, data=body)

    # Always release the socket: urequests does not close it for us, and a
    # long-running Pico (timer poll every 20 s) would otherwise leak sockets.
    try:
        return _parse_json_response(response, url)
    finally:
        try:
            response.close()
        except Exception:
            pass
