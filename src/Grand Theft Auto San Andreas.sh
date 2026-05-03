#!/bin/bash
CURR_TTY="/dev/tty1"
SCRIPT_DIR="$(dirname "$(readlink -f "$0")")"
GAME_DIR="$SCRIPT_DIR/gtasa"
BINARY="$GAME_DIR/gtasa"
LOG="$GAME_DIR/gtasa.log"

XDG_DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}

# Controlfolder detection - đầy đủ cho MuOS RG35XX SP
if [ -d "/opt/system/Tools/PortMaster/" ]; then
  controlfolder="/opt/system/Tools/PortMaster"
elif [ -d "/opt/tools/PortMaster/" ]; then
  controlfolder="/opt/tools/PortMaster"
elif [ -d "$XDG_DATA_HOME/PortMaster/" ]; then
  controlfolder="$XDG_DATA_HOME/PortMaster"
elif [ -d "/mnt/mmc/MUOS/PortMaster/" ]; then
  controlfolder="/mnt/mmc/MUOS/PortMaster"
else
  controlfolder="/roms/ports/PortMaster"
fi

if [ -f "$controlfolder/control.txt" ]; then
  source "$controlfolder/control.txt"
  get_controls
fi

exec < "$CURR_TTY"

if [ ! -f "$BINARY" ]; then
  printf "\033c" > "$CURR_TTY"
  printf "Error: gtasa binary not found at %s\n" "$BINARY" > "$CURR_TTY"
  sleep 5
  exit 1
fi

for gov in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
    [ -f "$gov" ] && echo performance | sudo tee "$gov" > /dev/null 2>&1 || true
done

export LD_LIBRARY_PATH="$GAME_DIR:$LD_LIBRARY_PATH"

# SDL_VIDEODRIVER: KHÔNG dùng kmsdrm trên MuOS RG35XX SP (gây crash)
# export SDL_VIDEODRIVER=kmsdrm

export SDL_AUDIODRIVER=alsa
export ALSOFT_DRIVERS=alsa
export ALSA_PCM_CARD=0
export ALSA_PCM_DEVICE=0
export SDL_AUDIODEV=hw:0,0
export SDL_GAMECONTROLLERCONFIG="$sdl_controllerconfig"
export MALLOC_CHECK_=0

# Từ file r36swiki - fix signal handling để game không bị treo khi thoát
export SDL_NO_SIGNAL_HANDLERS=1
export SDL_VIDEO_ALLOW_SCREENSAVER=0

# Graphics
export MESA_GL_VERSION_OVERRIDE=2.1
export MESA_GLES_VERSION_OVERRIDE=2.0
export SDL_VIDEO_GL_DRIVER=libGLESv2.so
export SDL_VIDEO_EGL_DRIVER=libEGL.so

# Tắt screensaver
setterm -blank 0 -powerdown 0 -powersave off >/dev/null 2>&1 <"$CURR_TTY" || true
if [ -n "$DISPLAY" ]; then
  xset s off     >/dev/null 2>&1 || true
  xset -dpms     >/dev/null 2>&1 || true
  xset s noblank >/dev/null 2>&1 || true
fi

printf "\033c" > "$CURR_TTY"
printf "\e[?25l" > "$CURR_TTY"
echo 0 > /sys/class/vtconsole/vtcon0/bind 2>/dev/null || true
echo 0 > /sys/class/vtconsole/vtcon1/bind 2>/dev/null || true

sync
echo 3 | sudo tee /proc/sys/vm/drop_caches > /dev/null 2>&1 || true

cd "$GAME_DIR"

for _d in audio data models texdb anim res obb; do
  _u=$(echo "$_d" | tr 'a-z' 'A-Z')
  if [ -d "$_d" ] && [ ! -e "$_u" ]; then ln -sf "$_d" "$_u" 2>/dev/null; fi
  if [ -d "$_u" ] && [ ! -e "$_d" ]; then ln -sf "$_u" "$_d" 2>/dev/null; fi
  if [ -d "assets/$_d" ] && [ ! -e "$_d" ]; then ln -sf "assets/$_d" "$_d" 2>/dev/null; fi
  if [ -d "assets/$_u" ] && [ ! -e "$_u" ]; then ln -sf "assets/$_u" "$_u" 2>/dev/null; fi
done

# Bắt đầu log mới
> "$LOG"
echo "[launcher] controlfolder=$controlfolder" >> "$LOG"
echo "[launcher] sdl_controllerconfig=$sdl_controllerconfig" >> "$LOG"

# Khởi động fix_dpad nếu có
FIX_PID=
if [ -f "$GAME_DIR/fix_dpad.py" ]; then
  python3 "$GAME_DIR/fix_dpad.py" >> "$LOG" 2>&1 &
  FIX_PID=$!
  sleep 1.5
  echo "[launcher] fix_dpad.py started PID=$FIX_PID" >> "$LOG"
fi

# Cleanup handler từ r36swiki - thoát game sạch sẽ
GAME_PID=
do_cleanup() {
  [ -n "$FIX_PID" ] && kill $FIX_PID 2>/dev/null || true
  if [ -n "$GAME_PID" ] && kill -0 "$GAME_PID" 2>/dev/null; then
    kill -TERM "$GAME_PID" 2>/dev/null || true
    for _i in 1 2 3 4 5; do
      kill -0 "$GAME_PID" 2>/dev/null || break
      sleep 1
    done
    kill -KILL "$GAME_PID" 2>/dev/null || true
    wait "$GAME_PID" 2>/dev/null
  fi
}
trap 'do_cleanup' TERM INT HUP

"$BINARY" >> "$LOG" 2>&1 &
GAME_PID=$!
while kill -0 "$GAME_PID" 2>/dev/null; do
  wait "$GAME_PID" 2>/dev/null
done
wait "$GAME_PID" 2>/dev/null
EXIT_CODE=$?
trap - TERM INT HUP

# Dọn dẹp
[ -n "$FIX_PID" ] && kill $FIX_PID 2>/dev/null || true

echo 1 > /sys/class/vtconsole/vtcon0/bind 2>/dev/null || true
echo 1 > /sys/class/vtconsole/vtcon1/bind 2>/dev/null || true
printf "\033c" > "$CURR_TTY"
printf "\e[?25h" > "$CURR_TTY"
exit $EXIT_CODE
