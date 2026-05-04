#!/usr/bin/env python3
"""
fix_dpad.py - RG35XX SP / MuOS - GTA San Andreas controller remapper.

Sits between the physical pad (event1 + event2) and GTA SA. Grabs both
devices and re-emits via uinput with the codes the launcher's GTASA-PROFILE
expects, plus MuOS hotkeys (volume, screenshot, quit).

For full pipeline / why Select+Start can't be fixed here, see ../../CLAUDE.md.
"""
import struct, time, sys, fcntl, select, os


# ============================================================================
# Configuration
# ============================================================================

VERSION = 'v23'

# Physical input devices to grab.
SOURCE1 = '/dev/input/event1'   # gamepad keys
SOURCE2 = '/dev/input/event2'   # D-pad exposed as keyboard arrows

# Virtual device name. The launcher selects its [GTASA-PROFILE] by this
# string. 'Deeplay-keys' is the universal MuOS PortMaster name (see
# reference/control.txt:62). v15 confirmed it shifts the launcher from
# DEFAULT(R36S-fallback) to R36S — the code table is the same, but it's
# a cleaner match.
# If Select/Start still don't fire, the launcher binary itself needs a
# profile addition; renaming alone won't help. Alternates worth trying:
#   b'RG35XX-SP', b'Anbernic-Keys', b'muOS-Keys'
DEVICE_NAME = b'Deeplay-keys'

# Output paths.
LOG_PATH = '/tmp/fix_dpad.log'
ERR_PATH = '/tmp/fix_dpad.err'
OK_PATH  = '/tmp/fix_dpad.ok'

# Physical → game-expected code remap. Targets the launcher's R36S profile
# (logs/gtasa-v15.log:159 → A=304 B=305 Y=307 X=308 L1=310 R1=311 L2=312 R2=313).
KEY_REMAP = {
    # Face buttons
    306: 307,   # Y → BTN_X(307)   game's Y action: jump
    307: 308,   # X → BTN_Y(308)   game's X action: enter vehicle
    # Shoulders
    308: 310,   # L1 → BTN_TL
    309: 311,   # R1 → BTN_TR
    # Triggers
    314: 312,   # L2 → BTN_TL2
    315: 313,   # R2 → BTN_TR2
    # Select / Start: collision-avoidance only. The launcher has no entry
    # for them so they do nothing in-game regardless — these remaps just
    # stop them from emitting 310/311 and accidentally firing L1/R1.
    310: 314,   # Select → BTN_SELECT
    311: 315,   # Start  → BTN_START
}

# Special-key sets (all use physical raw codes).
MENU_BTNS   = {312, 354}   # Function/Menu — block both, either is hotkey modifier
PHYS_START  = 311          # Function + Start  → quit game
PHYS_SELECT = 310          # Function + Select → screenshot
VOL_KEYS    = {114, 115}   # 114 = vol-, 115 = vol+ (handled via amixer)

# Second uinput device — keyboard class (gp=0 kbd=1) so the launcher routes
# these through its keyboard→Android-KEYCODE path rather than the GTASA-PROFILE
# BTN table (which has no entry for Select/Start).
# Confirmed from log:
#   KEY_ESC   (1)  → bit=0x20 in R36S profile → camera toggle (confirmed v21)
#   KEY_ENTER (28) → pause candidate (v23): on real R36S/ArkOS, START likely
#                    emits KEY_ENTER from its secondary keyboard device, which
#                    the launcher would map to the pause CPad bit.
# KEY_ESC (1) in keybit satisfies launcher's "real keyboard" detection check.
# KEY_UP (103) ensures kbd=1 classification.
# Falls back to KEY_REMAP collision-avoidance if kbd uinput open fails.
KBD_NAME  = b'gtasa-kb'
KBD_KEYS  = [1, 28, 103]
KBD_REMAP = {
    310: 1,   # Select → KEY_ESC   (camera toggle, confirmed v21)
    311: 28,  # Start  → KEY_ENTER (pause/menu — testing v23)
}


# ============================================================================
# Linux input / uinput constants
# ============================================================================

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
KEY_UP, KEY_DOWN       = 103, 108
KEY_LEFT, KEY_RIGHT    = 105, 106
ABS_X, ABS_Y           = 0, 1
ABS_HAT0X, ABS_HAT0Y   = 16, 17

EVIOCGRAB      = 0x40044590
EVIOCGID       = 0x80084502
UI_SET_EVBIT   = 0x40045564
UI_SET_KEYBIT  = 0x40045565
UI_SET_ABSBIT  = 0x40045567
UI_DEV_CREATE  = 0x5501
UI_DEV_DESTROY = 0x5502

# input_event struct: sec, usec, type, code, value
ie = struct.Struct('llHHi')


# ============================================================================
# Logging
# ============================================================================

dbg = open(LOG_PATH, 'w', buffering=1)

def log(m):
    dbg.write(time.strftime('%H:%M:%S') + ' ' + m + '\n')

def err(m):
    log('ERROR:' + m)
    open(ERR_PATH, 'w').write(m)
    dbg.close()
    sys.exit(0)

log(f'=== fix_dpad {VERSION} RG35XX SP ===')
log('KEY_REMAP: Y/X/L1/R1/L2/R2/Select/Start. Vol → amixer. Menu(312|354) → hotkey.')


# ============================================================================
# Open + grab physical input devices
# ============================================================================

try:    fd1 = open(SOURCE1, 'rb', buffering=0); log(f'OK {SOURCE1}')
except Exception as e: err(f'ev1:{e}')
try:    fd2 = open(SOURCE2, 'rb', buffering=0); log(f'OK {SOURCE2}')
except Exception as e: fd1.close(); err(f'ev2:{e}')

# Read GUID from event1 — passed through to the virtual device so SDL can
# match the controllerconfig by GUID. (Game runs SDL in EVENTS-only mode,
# so this is informational, not load-bearing — see CLAUDE.md.)
try:
    idbuf = bytearray(8)
    fcntl.ioctl(fd1, EVIOCGID, idbuf)
    bus, vendor, product, version = struct.unpack('4H', idbuf)
    log(f'GUID:{bus:#x},{vendor:#x},{product:#x},{version:#x}')
except Exception as e:
    bus, vendor, product, version = 0x19, 0x0001, 0x0001, 0x0100
    log(f'GUID fail:{e}, using default')

for fd, name in [(fd1, 'ev1'), (fd2, 'ev2')]:
    try: fcntl.ioctl(fd, EVIOCGRAB, 1); log(f'grabbed {name}')
    except Exception as e:
        fd1.close(); fd2.close()
        err(f'grab {name}:{e}')


# ============================================================================
# Create virtual uinput device
# ============================================================================

fdo = None
for path in ['/dev/uinput', '/dev/input/uinput']:
    try:
        fdo = open(path, 'wb', buffering=0)
        log(f'uinput:{path}')
        break
    except: pass
if fdo is None:
    for fd in [fd1, fd2]: fcntl.ioctl(fd, EVIOCGRAB, 0)
    fd1.close(); fd2.close()
    err('no uinput')

for ev in [EV_SYN, EV_KEY, EV_ABS]:
    fcntl.ioctl(fdo, UI_SET_EVBIT, ev)

# Khai báo keys theo đúng thứ tự mã code (1 + vol + BTN_GAMEPAD range + KEY_GOTO).
for k in [1, 114, 115, 304, 305, 306, 307, 308, 309, 310, 311, 312, 313, 314, 315, 354]:
    try: fcntl.ioctl(fdo, UI_SET_KEYBIT, k)
    except: pass
for a in [0, 1, 2, 3, 4, 5, 16, 17]:
    try: fcntl.ioctl(fdo, UI_SET_ABSBIT, a)
    except: pass

ABS_CNT = 64
mx = [0]*ABS_CNT; mn = [0]*ABS_CNT
fz = [0]*ABS_CNT; fl = [0]*ABS_CNT
for i in [0, 1, 2, 3, 4, 5, 16, 17]:
    mx[i] = 1
    mn[i] = -1

fdo.write(struct.pack(
    '80sHHHHI' + 'i'*ABS_CNT*4,
    DEVICE_NAME, bus, vendor, product, version, 0,
    *mx, *mn, *fz, *fl,
))
fcntl.ioctl(fdo, UI_DEV_CREATE)
time.sleep(0.5)
log('virtual device OK')
log('Out codes: A=304 B=305 X=307 Y=308 L1=310 R1=311 L2=312 R2=313 Sel=314 Start=315')


# ============================================================================
# Create keyboard uinput device (Start/Select → Android KEYCODE path)
# ============================================================================

fdo_kbd = None
for path in ['/dev/uinput', '/dev/input/uinput']:
    try:
        fdo_kbd = open(path, 'wb', buffering=0)
        log(f'uinput_kbd:{path}')
        break
    except: pass
if fdo_kbd is None:
    log('WARNING: kbd uinput open failed — Start/Select use collision-avoidance fallback')
else:
    try:
        fcntl.ioctl(fdo_kbd, UI_SET_EVBIT, EV_SYN)
        fcntl.ioctl(fdo_kbd, UI_SET_EVBIT, EV_KEY)
        for k in KBD_KEYS:
            try: fcntl.ioctl(fdo_kbd, UI_SET_KEYBIT, k)
            except: pass
        fdo_kbd.write(struct.pack(
            '80sHHHHI' + 'i'*(ABS_CNT*4),
            KBD_NAME, bus, vendor, product, version, 0,
            *([0] * (ABS_CNT*4))
        ))
        fcntl.ioctl(fdo_kbd, UI_DEV_CREATE)
        time.sleep(0.2)
        log('kbd device OK: Start→KEY_BACK(158) Select→KEY_MENU(139)')
    except Exception as e:
        log(f'WARNING: kbd device setup failed ({e}) — Start/Select use collision-avoidance fallback')
        try: fdo_kbd.close()
        except: pass
        fdo_kbd = None


# ============================================================================
# Output helpers
# ============================================================================

def emit(t, c, v):
    ts = time.time()
    s = int(ts)
    u = int((ts - s) * 1e6)
    fdo.write(ie.pack(s, u, t, c, v))

def syn():     emit(EV_SYN, 0, 0)
def send_x(v): emit(EV_ABS, ABS_X, v); emit(EV_ABS, ABS_HAT0X, v); syn()
def send_y(v): emit(EV_ABS, ABS_Y, v); emit(EV_ABS, ABS_HAT0Y, v); syn()

def emit_kbd(c, v):
    ts = time.time()
    s = int(ts); u = int((ts - s) * 1e6)
    fdo_kbd.write(ie.pack(s, u, EV_KEY, c, v))
    fdo_kbd.write(ie.pack(s, u, EV_SYN, 0, 0))


# ============================================================================
# Hotkey actions
# ============================================================================

def do_screenshot():
    ts = time.strftime('%Y%m%d_%H%M%S')
    os.makedirs('/mnt/mmc/screenshots', exist_ok=True)
    path = f'/mnt/mmc/screenshots/gta_{ts}.png'
    ret = os.system(f'fbgrab {path} 2>/dev/null')
    log(f'screenshot {path} ret={ret}')

def _probe_mixer():
    # Runs once at startup to find the real ALSA control name for this device.
    # v15 daisy-chain silently failed when none of the hardcoded names matched.
    for card in ['0', '1']:
        for ctrl in ['Master', 'PCM', 'Headphone', 'Speaker', 'Digital',
                     'DAC Playback Volume', 'Playback Volume']:
            if os.system(f'amixer -c {card} sget "{ctrl}" >/dev/null 2>&1') == 0:
                log(f'mixer: card={card} ctrl="{ctrl}"')
                return card, ctrl
    log('mixer: no control found — volume keys will not work')
    return None, None

_VOL_CARD, _VOL_CTRL = _probe_mixer()


def do_volume(direction):
    # Volume keys are intercepted by EVIOCGRAB so MuOS's daemon never sees them.
    if _VOL_CTRL is None:
        return
    sign = '+' if direction == 'up' else '-'
    os.system(f'amixer -c {_VOL_CARD} -q sset "{_VOL_CTRL}" 5%{sign} 2>/dev/null')
    log(f'volume {direction}')

def do_quit_game():
    log('HOTKEY: quit game')
    os.system('pkill -TERM gtasa 2>/dev/null; sleep 1; pkill -KILL gtasa 2>/dev/null')


# ============================================================================
# Main event loop
# ============================================================================

btn = {}                                # which physical buttons are held
open(OK_PATH, 'w').write(VERSION)       # heartbeat for the launcher
log('=== Ready ===')
log('In-game layout per r36swiki:')
log('  A=attack B=run/sprint X=enter-vehicle Y=jump')
log('  L1=phone R1=brake/target L2=change-weapon R2=change-weapon')
log('  Select=camera Start=pause')

fds = [fd1, fd2]

try:
    while True:
        readable, _, _ = select.select(fds, [], [])
        for fd in readable:
            raw = fd.read(ie.size)
            if not raw or len(raw) < ie.size:
                continue
            tv1, tv2, et, code, val = ie.unpack(raw)

            # ---- event1: gamepad keys + ABS (analog stick / dpad axis) ----
            if fd == fd1:
                if et == EV_ABS:
                    # Mirror the dpad axis to ABS_HAT0X/Y too.
                    if   code == ABS_HAT0X: send_x(val)
                    elif code == ABS_HAT0Y: send_y(val)
                    else: fdo.write(ie.pack(tv1, tv2, et, code, val))

                elif et == EV_KEY:
                    if val in (0, 1):
                        btn[code] = (val == 1)
                    menu_held = any(btn.get(b, False) for b in MENU_BTNS)
                    log(f'KEY phys={code} val={val} menu={menu_held}')

                    # MuOS hotkeys: Function held + another button.
                    if menu_held and val == 1 and code not in MENU_BTNS:
                        if   code == PHYS_START:  do_quit_game()
                        elif code == PHYS_SELECT: do_screenshot()
                        continue

                    # Block Function key itself from reaching the game.
                    if code in MENU_BTNS:
                        log(f'  BLOCKED Menu({code})')
                        continue

                    # Volume keys → system mixer, don't forward to game.
                    if code in VOL_KEYS:
                        if val == 1:
                            do_volume('up' if code == 115 else 'down')
                        continue

                    # Start/Select → kbd device (Android KEYCODE path).
                    # If fdo_kbd unavailable, falls through to KEY_REMAP which
                    # still has 310→314 / 311→315 for collision avoidance.
                    if code in KBD_REMAP and fdo_kbd is not None:
                        kc = KBD_REMAP[code]
                        log(f'  KBD {code}→{kc}')
                        emit_kbd(kc, val)
                        continue

                    # Standard remap + forward.
                    nc = KEY_REMAP.get(code, code)
                    if nc != code:
                        log(f'  REMAP {code}→{nc}')
                    fdo.write(ie.pack(tv1, tv2, et, nc, val))

                else:
                    fdo.write(ie.pack(tv1, tv2, et, code, val))

            # ---- event2: D-pad as keyboard arrows → ABS axes ----
            elif fd == fd2 and et == EV_KEY:
                if   code == KEY_UP:    send_y(-1 if val == 1 else 0)
                elif code == KEY_DOWN:  send_y( 1 if val == 1 else 0)
                elif code == KEY_LEFT:  send_x(-1 if val == 1 else 0)
                elif code == KEY_RIGHT: send_x( 1 if val == 1 else 0)

except Exception as e:
    log(f'CRASH:{e}')
finally:
    # ---- Cleanup: ungrab + destroy virtual devices + close fds ----
    for fd in [fd1, fd2]:
        try: fcntl.ioctl(fd, EVIOCGRAB, 0)
        except: pass
    try: fcntl.ioctl(fdo, UI_DEV_DESTROY)
    except: pass
    if fdo_kbd is not None:
        try: fcntl.ioctl(fdo_kbd, UI_DEV_DESTROY)
        except: pass
        fdo_kbd.close()
    fd1.close(); fd2.close(); fdo.close()
    log('exit')
    dbg.close()
