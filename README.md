# GTA San Andreas — RG35XX SP / MuOS controller config

Config and remapping scripts for running the GTA: San Andreas Android port (PortMaster build) on the **Anbernic RG35XX SP** with **MuOS** firmware.

The physical RG35XX SP buttons emit Linux input codes that don't match what the game's launcher expects, so a userland remapper sits between the kernel and the game.

## Layout

```
gta-san-config/
├── README.md                          ← you are here
├── CLAUDE.md                          ← handoff notes / context for future sessions
├── src/                               ← code we maintain
│   ├── fix_dpad.py                    ← evdev grabber + uinput remapper
│   └── Grand Theft Auto San Andreas.sh
├── reference/                         ← read-only copies of system files (for context)
│   ├── control.txt                    ← /opt/system/Tools/PortMaster/control.txt
│   └── gamecontrollerdb.txt           ← upstream SDL DB (note: device uses customized copy)
├── logs/                              ← captured runtime logs
│   ├── gtasa-v13.log                  ← run with fix_dpad v13
│   └── gtasa-v15.log                  ← run with fix_dpad v15 (profile + evdev analysis)
├── docs/                              ← reference images
│   ├── r36s-control-map.png           ← R36S in-game control reference
│   └── rg35xx-sp-layout.png           ← RG35XX SP physical layout
└── changes/                           ← per-section work logs
    └── 000-RE-MAPPING-BUTTON/
        └── 000-PROMPT.md
```

## Deploy

The repo layout doesn't match the on-device layout — the launcher script expects specific paths. To deploy:

```sh
cp src/fix_dpad.py                       "/mnt/union/ROMS/Ports/gtasa/"
cp "src/Grand Theft Auto San Andreas.sh" "/mnt/union/ROMS/Ports/"
```

Files in `reference/` come *from* the device and don't need to be copied back.

To verify the remapper started: `cat /tmp/fix_dpad.ok` should print `v23`.
Game log lands in `/mnt/union/ROMS/Ports/gtasa/gtasa.log`; remapper log in `/tmp/fix_dpad.log`.

## How it works

`fix_dpad.py` grabs `/dev/input/event1` (gamepad buttons) and `/dev/input/event2` (D-pad as keyboard) exclusively, then emits two virtual uinput devices:

- **`Deeplay-keys`** (`event3`, gp=1) — gamepad device; matched by the launcher's R36S profile for A/B/X/Y/L1/R1/L2/R2 and D-pad axes
- **`gtasa-kb`** (`event4`, kbd=1) — keyboard device; routes Select → `KEY_ESC` and Start → `KEY_ENTER`, which the launcher's R36S keyboard table maps to camera-cycle and pause

The two-device split is required because the launcher's profile table has no entries for `BTN_SELECT(314)` or `BTN_START(315)` on the gamepad side — emitting them there returns `bit=0x0`.

## Current button state (v23 — all buttons working)

| Button (RG35XX SP) | Phys code | Emitted to game | Device | Launcher profile entry | Works in-game? |
|---|---|---|---|---|---|
| A | 304 | 304 | Deeplay-keys | A=304 | ✅ Attack |
| B | 305 | 305 | Deeplay-keys | B=305 | ✅ Run/Sprint |
| Y | 306 | 307 | Deeplay-keys | Y=307 | ✅ Jump |
| X | 307 | 308 | Deeplay-keys | X=308 | ✅ Enter Vehicle |
| L1 | 308 | 310 | Deeplay-keys | L1=310 | ✅ Phone |
| R1 | 309 | 311 | Deeplay-keys | R1=311 | ✅ Brake/Target |
| L2 | 314 | 312 | Deeplay-keys | L2=312 | ✅ Change Weapon ← |
| R2 | 315 | 313 | Deeplay-keys | R2=313 | ✅ Change Weapon → |
| D-pad | event2 KEY_UP/DOWN/LEFT/RIGHT | ABS_X/Y + ABS_HAT0X/Y | Deeplay-keys | LX/LY axes | ✅ Move |
| **Select** | **310** | **KEY_ESC (1)** | **gtasa-kb** | **KEY_ESC → bit=0x20** | ✅ Camera cycle |
| **Start** | **311** | **KEY_ENTER (28)** | **gtasa-kb** | **KEY_ENTER → pause** | ✅ Pause/menu |
| Vol± | 114 / 115 | not forwarded; calls `amixer ±5%` | n/a | n/a | ✅ MuOS volume |
| Function/Menu | 354 | blocked from game; used as hotkey modifier | n/a | n/a | (hotkey use only) |

Hotkeys consumed by `fix_dpad`:

- `Function + Start` → `pkill gtasa` (clean quit)
- `Function + Select` → `fbgrab` screenshot to `/mnt/mmc/screenshots/`
- `VolUp` / `VolDown` standalone → `amixer` system volume

## Why Select/Start needed a separate keyboard device

The launcher binary (`$GAME_DIR/gtasa`, build `RG34-AB-letter+SDL-no-sigh v11`) uses a hard-coded `R36S` profile. On real R36S hardware there is a secondary keyboard device; the profile maps `KEY_ESC(1)→0x20` (camera) and `KEY_ENTER(28)→pause` on the kbd side. `BTN_SELECT(314)` and `BTN_START(315)` on the gamepad side have no profile entry and return `bit=0x0`.

SDL is initialized with `EVENTS only, no JOYSTICK` (`logs/gtasa-v15.log:422`), so `gamecontrollerdb.txt` and `control.txt` are irrelevant for gamepad input. The keyboard uinput workaround is the only path that reaches the game without patching the launcher binary.

See `CLAUDE.md` for the full pipeline trace and prior investigation notes.
