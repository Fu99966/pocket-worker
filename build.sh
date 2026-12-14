#!/bin/bash
set -eu
cd "$(dirname "$0")"
tool="${ARDUINO_ROOT:-$HOME/.cache/elder-box-toolchain}"
if [[ -x "$tool/bin/arduino-cli" ]]; then
  export PATH="$tool/bin:$PATH" ARDUINO_DIRECTORIES_DATA="$tool/data" ARDUINO_DIRECTORIES_USER="$tool/sketchbook" ARDUINO_DIRECTORIES_DOWNLOADS="$tool/downloads"
fi
mkdir -p .work/build pocket
arduino-cli compile --jobs 6 --fqbn STMicroelectronics:stm32:Nucleo_144:pnum=NUCLEO_F413ZH,opt=oslto \
  --build-property 'build.extra_flags=-DADC_SAMPLINGTIME=ADC_SAMPLETIME_480CYCLES -DSERIAL_RX_BUFFER_SIZE=4096' \
  --build-property 'compiler.c.elf.extra_flags=-Wl,--section-start=.text=0x08020000' \
  --build-path "$PWD/.work/build" pocket
size=$(wc -c <.work/build/pocket.ino.bin)
# Never flash a contiguous binary through the reserved areas.
python3 - <<'PYTHON'
from pathlib import Path
app=Path(".work/build/pocket.ino.bin").read_bytes()
if not (0x20000<len(app)<=0x3c000 and not any(app[0x400:0x20000])
        and 0x08020000 <= int.from_bytes(app[4:8],"little") < 0x08000000+len(app)):
    raise SystemExit("Unexpected memory map. Do not flash.")
for name,data in [("vectors",app[:1024]),("code",app[0x20000:])]:
    Path(".work/build/"+name+".bin").write_bytes(data)
    print(name,len(data))
PYTHON
