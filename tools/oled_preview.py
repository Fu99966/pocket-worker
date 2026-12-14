"""Render the panel's actual 1024-byte buffers, without font substitution or smoothing."""
from pathlib import Path
import struct
import sys
import zlib


def number(n):
    return struct.pack('>I', n)


def block(kind, body):
    return number(len(body)) + kind + body + number(zlib.crc32(kind + body))


def render(frames, out, columns=3, scale=3):
    assert len(frames) > 0 and len(frames) % 1024 == 0
    count = len(frames) // 1024
    cols = min(columns, count)
    rows = (count+cols-1)//cols
    gap = scale*5 if count > 1 else 0
    w, h = cols*128*scale + gap*(cols+1), rows*64*scale + gap*(rows+1)
    data = [bytearray(b'\0'+b'\xdb'*w) for _ in range(h)]
    for n in range(count):
        left = (n % cols)*(128*scale+gap)+gap+1
        top = (n // cols)*(64*scale+gap)+gap
        for y in range(64):
            start = n*1024+(y//8)*128
            row = b''.join((b'\xff' if b & (1<<(y%8)) else b'\0')*scale for b in frames[start:start+128])
            for j in range(scale):
                data[top+y*scale+j][left:left+128*scale] = row
    out.write_bytes(b'\x89PNG\r\n\x1a\n'+block(b'IHDR',number(w)+number(h)+bytes([8,0,0,0,0]))
                    +block(b'IDAT',zlib.compress(b''.join(data),9))+block(b'IEND',b''))


if __name__ == '__main__':
    raw = Path(sys.argv[1]).read_bytes()
    if len(raw) == 18*1024:
        render(raw[:5120]+raw[-1024:],Path(sys.argv[2]))
        render(raw,Path(sys.argv[2]).with_name('all.png'),4,2)
    else:
        render(raw, Path(sys.argv[2]),scale=4)
