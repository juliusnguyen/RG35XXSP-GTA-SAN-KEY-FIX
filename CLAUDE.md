# Context for Claude

This file is the handoff doc. Read it before starting work — it captures findings from prior sessions so you don't redo the investigation.

## What this project is

Userland remapper + launcher tweaks for **GTA San Andreas (PortMaster Android port)** running on **Anbernic RG35XX SP** with **MuOS** firmware. The repo lives off-device on a workstation; finished files get copied to the handheld.

The user is iterating in `changes/<NNN>-<topic>/`; each subdir has a `000-PROMPT.md` describing the section's goal.

## Repo layout

```
src/         code we maintain (deploy to device)
reference/   read-only copies of system files (context only)
logs/        runtime logs captured from the device
docs/        reference images
changes/     per-section work logs
```

`README.md` documents the deploy mapping (repo path → device path).

## Hardware / firmware

- Device: RG35XX SP (clamshell, no analog sticks)
- Firmware: MuOS, with PortMaster
- Runtime game dir on device: `/mnt/union/ROMS/Ports/gtasa/`
- PortMaster shared init: `/opt/system/Tools/PortMaster/control.txt`
- SDL controllerdb on device: `/usr/lib32/gamecontrollerdb.txt` (customized — has `Deeplay-keys` entry; the upstream copy in `reference/` does *not*)

## The input pipeline (memorize this)

```
physical RG35XX SP buttons
     │  emit Linux input events on:
     │    /dev/input/event1  (gamepad-style keys)
     │    /dev/input/event2  (D-pad, exposed as keyboard arrows)
     ▼
src/fix_dpad.py
     │  EVIOCGRAB exclusive on event1 + event2
     │  KEY_REMAP (raw → game-expected codes)
     │  D-pad keyboard → ABS_X/Y + ABS_HAT0X/Y
     │  emits to a uinput device (becomes /dev/input/event3)
     ▼
launcher binary at $GAME_DIR/gtasa
     │  reads event3 via its own [G] evdev reader
     │  applies a hard-coded GTASA-PROFILE (matched by device name)
     │  translates Linux code → bit → Android KEYCODE
     │  calls JNI keyEvent → game CPad bits
     │  ALSO injects nv-touch via JNI touchEvent for D-pad → on-screen UI
     ▼
GTA SA game (libGTASA.so via Vita-style harness)
     │  reads CPad bits, processes touch widgets
```

The launcher's GTASA-PROFILE is the gatekeeper. Picked at startup (logged once as `[?] [GTASA-PROFILE] device='X' profile=Y`).

## Code remap reference

Physical RG35XX SP raw codes (from `logs/gtasa-v15.log:130` `event1 ALL_KEYS`):
```
[1, 114, 115, 304, 305, 306, 307, 308, 309, 310, 311, 312, 314, 315, 354]
 ↑   ↑    ↑    A    B    Y    X    L1   R1   Sel  Start ?    L2   R2   Function
ESC vol- vol+
```

Note: physical 312 is *declared* by the kernel but no test session has produced it — likely unused. Function emits 354. There is no physical 313.

Launcher's R36S / R36S-fallback profile expects (`logs/gtasa-v15.log:159`):
```
A=304  B=305  Y=307  X=308  L1=310  R1=311  L2=312  R2=313
LX=ABS_X(0)  LY=ABS_Y(1)  RX=ABS_RX(3)  RY=ABS_RY(4)
```

So `src/fix_dpad.py` v15 KEY_REMAP is:
```
306→307 (Y),  307→308 (X),
308→310 (L1), 309→311 (R1),
314→312 (L2), 315→313 (R2),
310→314 (Select → BTN_SELECT, prevents collision with L1's 310 output),
311→315 (Start  → BTN_START,  prevents collision with R1's 311 output)
```

The Select/Start mappings prevent a v12 collision bug where pressing Select fired L1 and Start fired R1. They don't make Select/Start *work* in-game (see next section).

## Critical findings — do not re-investigate

1. **Select/Start cannot be fixed from any file in this repo.** The launcher's profile DB has no entry for either, so any code we emit for them yields `bit=0x0` in `[G] evdev: KEY code=… val=… bit=0x… => 0x0`. Confirmed in both `logs/gtasa-v13.log` and `logs/gtasa-v15.log`. The `R36S` profile and the `R36S-fallback` profile are functionally identical for our purposes — both omit Select/Start.

2. **SDL_GAMECONTROLLERCONFIG is loaded but ignored for gamepad input.** `logs/gtasa-v15.log:422` shows `SDL_InitSubSystem(EVENTS only, no JOYSTICK)`. SDL_GameController requires SDL_INIT_JOYSTICK; without it, the SDL config string (which *does* contain `back:b9, start:b10, guide:b11`) never affects input. Editing `reference/gamecontrollerdb.txt` does nothing.

3. **Renaming the virtual device helps the launcher pick a "named" profile but doesn't unlock new codes.** Tested in v15 — `b'Deeplay-keys'` shifted the launcher from `DEFAULT(R36S-fallback)` to `R36S` ("R36S/ArkOS detected"), but the code table is the same. Other names (`RG35XX-SP`, `Anbernic-Keys`) are listed as alternates in `src/fix_dpad.py` but unverified.

4. **Touch simulation via uinput touchscreen will not work.** The launcher fakes touches by calling Android JNI methods (`touchEvent`, `multiTouchEvent` — see `logs/gtasa-v15.log:186-189`) directly inside the game process. A separate uinput touchscreen can't reach this path; the game doesn't read evdev for touches.

5. **The Function/Menu button on RG35XX SP emits 354 (KEY_GOTO), not 312 as v12/v13 assumed.** v14+ block both 312 and 354 to be safe.

6. **Volume keys (114/115) on the gamepad device are intercepted by `EVIOCGRAB`, so the MuOS daemon can't see them.** v13+ handle them in-script via `amixer ±5%` calls instead of forwarding.

## The remaining options for Select/Start

Listed roughly in order of effort:

1. **Send the `ALL_KEYS` line to the launcher author** as `logs/gtasa-v15.log:161-162` instructs, asking for Select=310 / Start=311 (or BTN_SELECT/BTN_START) added to the R36S profile. The build tag `RG34-AB-letter+SDL-no-sigh v11` suggests an actively maintained codebase.

2. **Find a newer launcher build** that already includes Select/Start in its profile.

3. **Patch the launcher binary** at `$GAME_DIR/gtasa`. The `[GTASA-PROFILE]` strings are interned and findable; profile tables are likely a small lookup. Invasive but possible.

4. **Add `nv-touch` widget mappings** (also requires patching the launcher) — the launcher already does this for D-pad; adding entries for `hud_pause` / camera widgets fired from gamepad codes 314/315 would route through the same JNI touch path.

User does not currently want option 3 or 4 implemented in this repo.

## What `fix_dpad.py` *can* still do (without launcher cooperation)

Hotkeys whose action is something we execute in this script — those work fine:

- `Function + Start` → `pkill gtasa`
- `Function + Select` → `fbgrab` screenshot
- `VolUp/VolDown` standalone → `amixer`

User has been told that hotkeys *cannot* substitute for in-game Select/Start (the trigger is easy; the payload is the unsolvable part). If they ask again, refer them to that conversation rather than re-deriving.

Possible additions if requested: brightness, save state (if game supports SIGUSR1/2), bigger volume steps, mute toggle.

## Files on device vs. files here

| Location | What it is |
|---|---|
| `/mnt/union/ROMS/Ports/gtasa/` (device) | game install dir — `gtasa` (launcher binary), `libGTASA.so`, `*.obb`, `fix_dpad.py`, `gtasa.log`, `config_gtasa.txt` (not in repo, worth checking if user reports launcher tunables) |
| `/mnt/union/ROMS/Ports/` (device) | `Grand Theft Auto San Andreas.sh` lives here |
| `/opt/system/Tools/PortMaster/` (device) | `control.txt`, `gptokeyb`, `libinterpose.*.so`, `gamecontrollerdb.txt` (different from `/usr/lib32/`) |
| `/usr/lib32/gamecontrollerdb.txt` (device) | the SDL DB *actually* used at runtime (has `Deeplay-keys`); upstream copy in `reference/` does not |
| this repo | reference copies + `src/fix_dpad.py` source of truth + `changes/` work logs |

## Conventions

- The user writes occasional Vietnamese comments in scripts (e.g. `# Bắt đầu log mới`). Keep them; don't translate.
- Commit messages and PR descriptions are in English.
- The user prefers short, direct answers and isn't shy about asking for re-verification of claims. When making behavioral claims about the launcher, cite the line of `logs/gtasa-v13.log` or `logs/gtasa-v15.log` that backs it.
- Do not invent SDL2 internals from training data — empirical log evidence has overridden plausible-sounding theories more than once in this project.

## Quick verification checklist

Before claiming a fix works:

1. `python3 -m py_compile src/fix_dpad.py` — script parses.
2. Inspect `/tmp/fix_dpad.log` on device — every keypress is logged as `KEY phys=<code> val=<0|1> menu=<bool>`. Use this to verify physical codes.
3. Inspect `gtasa.log` `[G] evdev: KEY code=N(0xMM) val=V bit=0xBB => 0xRR` — `bit=0x0` means the launcher has no entry for that code; non-zero means it became a CPad bit.
4. `[GTASA-PROFILE]` line at startup tells you which profile loaded.
