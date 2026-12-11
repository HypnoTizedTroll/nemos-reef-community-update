"""Free packs in the game's own Treasures Cave - part of KL's local package (2026-12-11).

OPT-IN: it runs only when the environment has NEMO_FIX_FREESHOP exactly '1'. Otherwise apply() returns False and the
game's shop works as today. The server part (NEMO_SRV_FREESHOP in server/nemo_server.py) sends the packs, decides the
daily limit and gives the pack; it sends nothing unless this switch is on too, because the plain game stops when its
shop holds a pack (it asks the phone for a price, which the desktop build does not answer).

What it does: it stands in for the phone's Google store, for the game's own shop only (diagnosis/2026-12-11_free-shop,
STUDY.md). The game's own Java calls on that store are answered here (NativePlatform.jni_call, after the Disney fix):
  SdrActivity.getGoogleIab()         -> a store object of this file ("nemo free shop")
  SdrActivity.getLocalizedPrice(F)   -> "" (the Family Pack card's struck-through value stays empty)
  SdrActivity.isMarketVersionSupported(), store yes/no questions -> yes
  store downloadAvailableInfo(ids)   -> between frames: each id's details with the button text FREE, or
                                        TAKEN_BUTTON when today's free claim is used
  store purchase(id, ...)            -> between frames: the store's "done" (purchaseUpdated, state 0), so the game
                                        sends its own claim to the server, then the details again (the buttons
                                        now say TAKEN_BUTTON); when today's claim is used, the store's
                                        "cancelled" (purchaseResponse 1) and one message box with TAKEN_TEXT
  any other call on that store object -> 0 or an empty string
Every other call goes to the game's own code. Answers that call the game (the store's details and answers) run
between two frames (desktop_message_boxes.deliver_reply, where the game's own message-box replies run), never inside
a JNI call. No money, no link, no advert: nothing leaves the PC except the game's own request to the local server.

The Family Pack card's red FREE badge: the game's BuyItem::refresh shows it on every Family card (libsdr.so
0x9587f8: r1 = 1, then setVisible of the badge). Once today's free pack is taken, one code hook on the next
instruction (0x9587fa) makes that r1 0, so the badge is hidden; it shows again on the next day. The hook is added
between frames after checks of the game's code (BADGE_CODE) and of the fast engine's hook code (as
nemo_local_questarrow.py); any doubt or error leaves the badge as the game draws it and the free packs go on.

The store ids come from the server: nemo.free.<pack>.<YYYYMMDD>.<claims left that day>. A claim made in this run
counts at once; an id stamped on another day than today's is not taken unless a claim was made today in this run.
Counters for the session report: summary(). Runs on Python 3.12 to 3.14; standard library only.
"""
import os
import sys
import time

VERSION = "KL local package 2026-12-11 / free shop 2"
SWITCH = "NEMO_FIX_FREESHOP"
IAB = "net/livingmobile/sdr/shop/GoogleIabV3"
ACTIVITY = "net/livingmobile/sdr/app/SdrActivity"
PURCHASE = "net/livingmobile/sdr/shop/Purchase"
BACKEND = "nemo free shop"
SKU = "nemo.free."
NATIVE = "Java_net_livingmobile_sdr_shop_GoogleIabV3_"
FREE_BUTTON = "FREE"
TAKEN_BUTTON = "Tomorrow!"      # short on the card (longer is drawn too small, study run h1); TAKEN_TEXT in the box
TAKEN_TITLE = "Treasures Cave"
TAKEN_TEXT = "Today's free pack is taken. Come back tomorrow!"
SLOTS = {35: "object", 38: "boolean", 50: "int", 62: "void"}    # Call<Type>MethodV in the JNI function table
CALL_LIMIT = 2_000_000_000      # as the game's own frame call (run_client.launch)
CALL_TIMEOUT_US = 120_000_000
MAX_NOTES = 20
_MARK = "_nemo_freeshop"
READY = "NEMO_FREESHOP_STORE"    # tells the server (started after this, play.py) that the store is answered here
BADGE_AT = 0x9587fa              # BuyItem::refresh, Family card: r1 = 1 for the badge's setVisible at 0x9587fc
# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so)
BADGE_CODE = ((0x958080, 3240, "55e01454d250cf3a3d5b6fefbb8845401f898254461a2196c7274c14d945bf52"),)  # BuyItem::refresh


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"          # off / switched off / on / refused / failed
        self.reason = None
        self.asked = []             # id lists waiting for their details
        self.known = []             # the ids the game asked about last
        self.shown_day = None       # the local day the cards' buttons were last written for
        self.pending = []           # store ids tapped, waiting for the store's answer
        self.claimed = {}           # {YYYYMMDD: claims passed to the game in this run}
        self.box = None             # the limit message box this file shows
        self.counts = {"store_calls": 0, "details_given": 0, "claims_passed": 0, "claims_stopped": 0,
                       "boxes_shown": 0, "waits": 0, "errors": 0, "badges_hidden": 0}
        self.last = None
        self.badge = "waiting"      # the badge hook: waiting / on / refused / failed
        self.badge_why = None
        self.machine = self.handle = self.r1 = None


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("free shop: " + str(text))
            S.noted += 1
    except Exception:
        pass


def today():
    return time.strftime("%Y%m%d", time.localtime(time.time()))


def parse(sku):
    """(pack, YYYYMMDD, claims left) of one of the server's store ids, or None."""
    if not isinstance(sku, str) or not sku.startswith(SKU):
        return None
    parts = sku[len(SKU):].split(".")
    if len(parts) != 3 or not parts[0] or len(parts[1]) != 8 or not parts[1].isdigit() or not parts[2].isdigit():
        return None
    return parts[0], parts[1], int(parts[2])


def taken(sku, day=None):
    """True when today's free claim is used: the id says so (less the claims of this run), or the id is from another
    day and this run already passed a claim today. Ids that are not the server's are never taken."""
    found = parse(sku)
    if found is None:
        return False
    day = day or today()
    done = S.claimed.get(day, 0)
    if found[1] == day:
        return found[2] - done <= 0
    return done > 0


# ---------------------------------------------------------------- the store's Java side (inside jni_call)

def _kinds(descriptor):
    inner, out, i = descriptor[1:descriptor.index(")")], [], 0
    while i < len(inner):
        start = i
        while inner[i] == "[":
            i += 1
        if inner[i] == "L":
            i = inner.index(";", i)
        out.append(inner[start:i + 1])
        i += 1
    return out


def _text(runtime, handle):
    if not handle:
        return None
    ref = runtime.ref(handle)
    if ref.get("kind") == "string":
        return ref.get("value")
    if ref.get("kind") == "object_array":
        out = []
        for element in ref.get("elements", []):
            if isinstance(element, int) and element:
                element = runtime.ref(element)
            out.append(element.get("value") if isinstance(element, dict) else element)
        return out
    return ref.get("class")


def _make_jni_call(original, calls_base, read_va_list):
    def jni_call(self, machine, address, size, context):
        slot = (address - calls_base) // 4
        if slot not in SLOTS or S.state not in ("on", "failed"):     # after a failure the shop still gets answers
            return original(self, machine, address, size, context)
        try:
            env, receiver, method_id, va_list = self.imported_args()
            method = self.methods.get(method_id)
            if method is None or method.get("static") or env != self.env_pointer():
                return original(self, machine, address, size, context)
            ref = self.ref(receiver)
            cls, name, desc = method.get("class"), method.get("method"), method.get("descriptor")
            value = None
            if ref.get("class") == ACTIVITY and cls == ACTIVITY:
                if slot == 35 and name == "getGoogleIab" and desc == "()L%s;" % IAB:
                    value = self.reference(IAB, scope="local", backend=BACKEND)
                elif slot == 35 and name == "getLocalizedPrice" and desc == "(F)Ljava/lang/String;":
                    value = self.java_string("")
                elif slot == 38 and name == "isMarketVersionSupported" and desc == "()Z":
                    value = 1
            elif ref.get("class") == IAB and ref.get("backend") == BACKEND:
                value = 1 if slot == 38 else self.java_string("") if slot == 35 else 0
                if slot == 62 and name in ("downloadAvailableInfo", "purchase"):
                    args = read_va_list(machine, va_list, desc)
                    shown = [_text(self, v) if k[0] in "L[" else v for k, v in zip(_kinds(desc), args)]
                    if name == "downloadAvailableInfo" and shown and isinstance(shown[0], list):
                        S.known = [x for x in shown[0] if isinstance(x, str)]
                        S.asked.append(list(S.known))
                    elif name == "purchase" and shown and isinstance(shown[0], str):
                        S.pending.append(shown[0])
            if value is None:
                return original(self, machine, address, size, context)
        except Exception as error:      # the game's own code meets the call again and answers as it always did
            S.counts["errors"] += 1
            S.last = "call error: %s: %s" % (type(error).__name__, error)
            return original(self, machine, address, size, context)
        S.counts["store_calls"] += 1
        self.events.append({"operation": "FreeShop", "slot": slot, "class": cls, "method": name})
        return self.return_value(value)

    setattr(jni_call, _MARK, True)
    jni_call.__wrapped__ = original
    return jni_call


# ---------------------------------------------------------------- between frames (deliver_reply)

def _call(runtime, base, name, *args):
    address = base + runtime.elf.symbol(NATIVE + name)["address"]
    return runtime.call_address(address, *args, instruction_limit=CALL_LIMIT, timeout_us=CALL_TIMEOUT_US)


def _details(runtime, base, env, iab, ids):
    _call(runtime, base, "beginProductInfos", env, iab)
    for sku in ids:
        button = TAKEN_BUTTON if taken(sku) else FREE_BUTTON
        title, desc, price, currency = (runtime.java_string(x) for x in ("", "", button, ""))
        _call(runtime, base, "addProductInfo", env, iab, runtime.java_string(sku), title, desc, price, 0, 0, currency)
    _call(runtime, base, "endProductInfos", env, iab)
    S.shown_day = today()
    S.counts["details_given"] += len(ids)


def _answer(runtime, base, env, iab, sku):
    product = runtime.java_string(sku)
    if taken(sku):
        _call(runtime, base, "purchaseResponse", env, iab, product, 1)        # cancelled: nothing reaches the server
        from message_box_contract import PendingMessageBox
        box = PendingMessageBox(TAKEN_TITLE, TAKEN_TEXT, 1, 0, 0, labels=("OK",))
        runtime.message_box, runtime.message_box_delivered, S.box = box, None, box
        runtime.platform_logs.append({"service": "message_box", "operation": "create", "title": box.title,
                                      "text": box.text, "buttons": list(box.labels)})
        S.counts["claims_stopped"] += 1
        S.counts["boxes_shown"] += 1
        S.last = "stopped " + sku
        return
    if parse(sku) is not None:
        day = today()
        S.claimed[day] = S.claimed.get(day, 0) + 1
    data = runtime.java_string('{"productId": "%s"}' % sku.replace('"', ""))
    purchase = runtime.reference(PURCHASE, scope="local")
    _call(runtime, base, "purchaseUpdated", env, iab, product, 0, data, runtime.java_string(""), purchase)
    S.asked.append(list(S.known))       # the cards' buttons say taken from now on (the game asks only once)
    S.counts["claims_passed"] += 1
    S.last = "passed " + sku


# ---------------------------------------------------------------- the Family Pack badge (one code hook)

def _mixed_taken():
    return any(found and found[0] == "mixed" and taken(sku) for sku, found in ((s, parse(s)) for s in S.known))


def _on_badge(machine, address, size, data):
    """Code hook in BuyItem::refresh, Family card only: hide the badge once today's pack is taken. Never raises."""
    if S.badge != "on":
        return
    try:
        if _mixed_taken():
            machine.reg_write(S.r1, 0)
            S.counts["badges_hidden"] += 1
    except Exception as error:
        S.badge, S.badge_why = "failed", "%s: %s" % (type(error).__name__, error)    # taken off at the next frame


def _engine_problem(machine):
    if os.environ.get("NEMO_CPU_BACKEND", "unicorn") != "dynarmic":
        return None
    from nemo_local_questarrow import shape_problem     # the same engine shapes, recorded once
    warm = getattr(sys.modules.get("experimental_jit"), "WarmJit", None)
    if warm is None:
        return "the fast engine is chosen but experimental_jit.WarmJit is not loaded"
    dispatch = warm.__dict__.get("dispatch_inner")
    if getattr(dispatch, "__nemo_switch__", None) == "NEMO_FIX_JIT":
        dispatch = getattr(dispatch, "__wrapped__", None)
    return (shape_problem("experimental_jit:record_hooks.<locals>.add", getattr(type(machine), "hook_add", None))
            or shape_problem("experimental_jit:WarmJit.dispatch_inner", dispatch))


def _badge_install(machine, base):
    import hashlib
    for name in ("hook_add", "hook_del", "mem_read", "reg_write"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    for start, length, digest in BADGE_CODE:
        if hashlib.sha256(bytes(machine.mem_read(base + start, length))).hexdigest() != digest:
            return "the game's code at %#x is not the code this file was written for" % start
    problem = _engine_problem(machine)
    if problem:
        return problem
    import unicorn
    from unicorn import arm_const
    S.r1, S.machine = arm_const.UC_ARM_REG_R1, machine
    S.handle = machine.hook_add(unicorn.UC_HOOK_CODE, _on_badge, begin=base + BADGE_AT, end=base + BADGE_AT)
    if os.environ.get("NEMO_CPU_BACKEND") == "dynarmic" and S.handle not in getattr(machine, "_jit_hook_records", {}):
        return "the fast engine would not see the hook (its hook recorder is not in place)"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()     # code translated before the hook existed is translated again with it
    return None


def _unhook():
    machine, handle = S.machine, S.handle
    S.handle = None
    if machine is not None and handle is not None:
        try:
            machine.hook_del(handle)
        except Exception as error:
            _note("the badge hook could not be taken off: %s: %s" % (type(error).__name__, error))


def _badge_step(inputs, base):
    """Between frames: add the badge hook once, or take it off after a failure. Its problems never stop the shop."""
    if S.badge == "failed":
        if S.handle is not None:
            _unhook()
            _note("the Family Pack badge step switched itself off: %s" % S.badge_why)
        return
    if S.badge != "waiting":
        return
    try:
        inputs.require_idle()
    except RuntimeError:
        return
    try:
        problem = _badge_install(inputs.runtime.machine, base)
    except Exception as error:
        problem = "%s: %s" % (type(error).__name__, error)
    if problem:
        _unhook()
        S.badge, S.badge_why = "refused", problem
        _note("the Family Pack badge stays as the game draws it: " + problem)
    else:
        S.badge = "on"


def serve(inputs, base):
    """The store's details and answers that are waiting, when the game is between frames and shows no box."""
    runtime = inputs.runtime
    if S.known and S.shown_day not in (None, today()) and not S.asked:
        S.asked.append(list(S.known))   # past midnight: the game asks only once a run, so the buttons say FREE again
    if runtime.message_box is not None or not (S.asked or S.pending):
        return
    try:
        inputs.require_idle()
    except RuntimeError:
        S.counts["waits"] += 1
        return
    env = runtime.env_pointer()
    iab = runtime.reference(IAB, scope="local", backend=BACKEND)
    if S.asked:
        _details(runtime, base, env, iab, S.asked.pop(0))
    elif S.pending:
        _answer(runtime, base, env, iab, S.pending.pop(0))


def _make_deliver(original, base):
    def deliver_reply(inputs):
        result = original(inputs)
        try:
            runtime = inputs.runtime
            if S.box is not None and runtime.message_box is S.box and runtime.message_box_delivered is S.box:
                runtime.message_box, S.box = None, None     # this file's box: no game code waits for its reply
            if S.state == "on":
                _badge_step(inputs, base)
                serve(inputs, base)
        except Exception as error:
            S.counts["errors"] += 1
            S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
            _note("switched itself off after an error; the shop's free packs stop for this run: " + S.reason)
        return result
    deliver_reply.__wrapped__ = original
    setattr(deliver_reply, _MARK, True)
    return deliver_reply


# ---------------------------------------------------------------- apply / summary

def apply(notes=None):
    """Wrap NativePlatform.jni_call and desktop_message_boxes.deliver_reply if NEMO_FIX_FREESHOP is exactly '1'.
    True when on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if not S.applied:
            os.environ.pop(READY, None)
        if os.environ.get(SWITCH) != "1":
            if not S.applied:
                S.state = "switched off"
            return False
        if S.applied:
            return S.state == "on"
        S.applied = True
        native = sys.modules.get("native_platform")
        if native is None:
            import native_platform as native
        boxes = sys.modules.get("desktop_message_boxes")
        if boxes is None:
            import desktop_message_boxes as boxes
        owner = native.NativePlatform
        current = vars(owner).get("jni_call")
        deliver = vars(boxes).get("deliver_reply")
        if not (callable(current) and callable(deliver)):
            raise LookupError("NativePlatform.jni_call or desktop_message_boxes.deliver_reply is missing")
        if getattr(current, _MARK, False) or getattr(deliver, _MARK, False):
            raise LookupError("already wrapped by this file")
        read_va_list, base, calls_base = native.read_va_list, native.BASE, native.ENV_CALLS
        owner.jni_call = _make_jni_call(current, calls_base, read_va_list)
        boxes.deliver_reply = _make_deliver(deliver, base)
        S.state = "on"
        os.environ[READY] = "1"
        _note("on: the game's Treasures Cave gets the server's free packs (%s)" % VERSION)
        return True
    except Exception as error:
        S.state, S.reason = "refused", "%s: %s" % (type(error).__name__, error)
        _note("stays off: " + S.reason)
        return False


def restore():
    """Put the game's own functions back (offline tests)."""
    native, boxes = sys.modules.get("native_platform"), sys.modules.get("desktop_message_boxes")
    if native is not None and getattr(vars(native.NativePlatform).get("jni_call"), _MARK, False):
        native.NativePlatform.jni_call = vars(native.NativePlatform)["jni_call"].__wrapped__
    if boxes is not None and getattr(vars(boxes).get("deliver_reply"), _MARK, False):
        boxes.deliver_reply = boxes.deliver_reply.__wrapped__
    os.environ.pop(READY, None)
    _unhook()
    S.__init__()


def summary():
    """The free_shop entry of the session report."""
    return {"version": VERSION, "state": S.state, "why": S.reason, "counts": dict(S.counts), "badge": S.badge,
            "badge_why": S.badge_why,
            "claims_today": S.claimed.get(today(), 0), "waiting": len(S.asked) + len(S.pending), "last": S.last}
