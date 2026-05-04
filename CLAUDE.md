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
     │  KBD_REMAP (Select/Start → keyboard uinput device, bypasses profile)
     │  D-pad keyboard → ABS_X/Y + ABS_HAT0X/Y
     │  emits to two uinput devices:
     │    event3  = Deeplay-keys  (gp=1 kbd=0) — gamepad
     │    event4  = gtasa-kb      (gp=0 kbd=1) — keyboard (Select/Start)
     ▼
launcher binary at $GAME_DIR/gtasa
     │  reads event3 + event4 via its own [G] evdev reader
     │  for event3 (gp=1): applies GTASA-PROFILE (matched by device name)
     │    translates Linux code → CPad bit
     │  for event4 (kbd=1): profile lookup also applies (NOT a separate JNI path)
     │    KEY_ESC(1) → bit=0x20 → camera cycle   (confirmed gtasa-v22.log:710)
     │    KEY_ENTER(28) → pause/menu              (confirmed v23)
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

1. **Select/Start ARE fixed via the keyboard uinput device (v21+).** The launcher's GTASA-PROFILE table has no entries for BTN_SELECT(314) or BTN_START(315), so emitting those from the gamepad device yields `bit=0x0`. But the R36S profile *does* include keyboard codes that correspond to the R36S hardware's secondary keyboard device: `KEY_ESC(1)→0x20` (camera cycle) and `KEY_ENTER(28)→pause`. Fix: `fix_dpad.py` creates a second uinput device (gtasa-kb, kbd=1) and routes physical Select→KEY_ESC and Start→KEY_ENTER through it. Confirmed working in v21 (Select/camera) and v23 (Start/pause).

2. **SDL_GAMECONTROLLERCONFIG is loaded but ignored for gamepad input.** `logs/gtasa-v15.log:422` shows `SDL_InitSubSystem(EVENTS only, no JOYSTICK)`. SDL_GameController requires SDL_INIT_JOYSTICK; without it, the SDL config string (which *does* contain `back:b9, start:b10, guide:b11`) never affects input. Editing `reference/gamecontrollerdb.txt` does nothing.

3. **Renaming the virtual device helps the launcher pick a "named" profile but doesn't unlock new codes.** Tested in v15 — `b'Deeplay-keys'` shifted the launcher from `DEFAULT(R36S-fallback)` to `R36S` ("R36S/ArkOS detected"), but the code table is the same. Other names (`RG35XX-SP`, `Anbernic-Keys`) are listed as alternates in `src/fix_dpad.py` but unverified.

4. **Touch simulation via uinput touchscreen will not work.** The launcher fakes touches by calling Android JNI methods (`touchEvent`, `multiTouchEvent` — see `logs/gtasa-v15.log:186-189`) directly inside the game process. A separate uinput touchscreen can't reach this path; the game doesn't read evdev for touches.

5. **The Function/Menu button on RG35XX SP emits 354 (KEY_GOTO), not 312 as v12/v13 assumed.** v14+ block both 312 and 354 to be safe.

6. **Volume keys (114/115) on the gamepad device are intercepted by `EVIOCGRAB`, so the MuOS daemon can't see them.** v13+ handle them in-script via `amixer ±5%` calls instead of forwarding.

## What `fix_dpad.py` handles (current state — v23 is complete)

All originally broken buttons are now fixed:

| Physical button | Action |
|---|---|
| Select (310) | Camera cycle (KEY_ESC → bit=0x20) |
| Start (311) | Pause/menu (KEY_ENTER → pause CPad bit) |
| L2 (314) | L2 in-game (→ BTN_TL2=312) |
| R2 (315) | R2 in-game (→ BTN_TR2=313) |
| Vol- (114) / Vol+ (115) | amixer ±5% via `_probe_mixer()` |
| Function + Start | `pkill gtasa` |
| Function + Select | `fbgrab` screenshot |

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
