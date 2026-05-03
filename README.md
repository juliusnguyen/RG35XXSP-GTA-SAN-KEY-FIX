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
│   └── gtasa-v15.log                  ← run with fix_dpad v15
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

To verify the remapper started: `cat /tmp/fix_dpad.ok` should print `v15`.
Game log lands in `/mnt/union/ROMS/Ports/gtasa/gtasa.log`; remapper log in `/tmp/fix_dpad.log`.

## Current button state

After `fix_dpad.py v15`:

| Button (RG35XX SP) | Phys code | Emitted to game | Launcher profile entry | Works in-game? |
|---|---|---|---|---|
| A | 304 | 304 | A=304 | ✅ Attack |
| B | 305 | 305 | B=305 | ✅ Run/Sprint |
| Y | 306 | 307 | Y=307 | ✅ Jump |
| X | 307 | 308 | X=308 | ✅ Enter Vehicle |
| L1 | 308 | 310 | L1=310 | ✅ Phone |
| R1 | 309 | 311 | R1=311 | ✅ Brake/Target |
| L2 | 314 | 312 | L2=312 | ✅ Change Weapon ← |
| R2 | 315 | 313 | R2=313 | ✅ Change Weapon → |
| D-pad | event2 KEY_UP/DOWN/LEFT/RIGHT | ABS_X/Y + ABS_HAT0X/Y | LX/LY axes | ✅ |
| **Select** | **310** | **314 (BTN_SELECT)** | **— (no entry)** | ❌ Camera doesn't fire |
| **Start** | **311** | **315 (BTN_START)** | **— (no entry)** | ❌ Pause doesn't fire |
| Vol± | 114 / 115 | not forwarded; calls `amixer ±5%` | n/a | ✅ MuOS volume |
| Function/Menu | 312 or 354 | blocked from game; used as hotkey modifier | n/a | (hotkey use only) |

Hotkeys consumed by `fix_dpad`:

- `Function + Start` → `pkill gtasa` (clean quit)
- `Function + Select` → `fbgrab` screenshot to `/mnt/mmc/screenshots/`
- `VolUp` / `VolDown` standalone → `amixer` system volume

## The Select / Start problem

Select and Start are the only buttons that don't reach the game. The cause is *not* in this repo — it's the launcher binary at `$GAME_DIR/gtasa` (build tag `RG34-AB-letter+SDL-no-sigh v11`). Its hard-coded `R36S` profile has entries for A/B/X/Y/L1/R1/L2/R2 only; codes 314/315 (or 310/311, or any other code) for Select/Start return `bit=0x0` from the launcher's evdev → CPad bridge.

Editing `gamecontrollerdb.txt`, `control.txt`, the `.sh`, or `fix_dpad.py` cannot fix this. SDL is initialized with `EVENTS only, no JOYSTICK` (`logs/gtasa-v15.log:422`), so the SDL controller config is loaded but never consulted for gamepad input.

See `CLAUDE.md` for the full pipeline trace, what was tried, and the remaining options (patch the launcher binary, request an updated build, or file the profile-addition request the launcher itself asks for in `gtasa-v15.log:161-162`).
