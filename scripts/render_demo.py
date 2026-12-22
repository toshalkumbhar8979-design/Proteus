# SPDX-License-Identifier: MIT
"""Animate the samples recorded by record_demo.py. Run scripts/demo.sh in Docker."""
from functools import lru_cache
from pathlib import Path
from struct import iter_unpack

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "build/traces"
OUT = ROOT / "docs/images/demo.gif"
W, H = 1080, 600
X, RIGHT = 195, 1035
MINT, GOLD, BLUE = "#54EDD1", "#FFCB71", "#99B7FF"
BG, TEXT, SUB = "#0B1321", "#F2F7FF", "#A4B6CD"


def bit(v, k):
    return [(x >> k) & 1 for x in v]


def rising(v):
    return [i for i in range(1, len(v)) if v[i] and not v[i - 1]]


def scenes():
    def add(test, title, note, start, stop, rows, labels, captions):
        assert 0 <= start < stop <= len(rows[0][1])
        clipped = [(label, values[start:stop], kind) for label, values, kind in rows]
        assert all(len(values) == stop - start for _, values, _ in clipped)
        result.append((test, title, note, clipped, labels, captions))

    result = []
    for name in ("autonomous_replay", "scheduled_fault", "trigger_timeout", "uart_tx",
                 "spi_master", "i2c_master", "ps2_device", "usb_data_packet", "capture_roll"):
        raw = (DATA / (name + ".bin")).read_bytes()
        ui, uo, out, oe, pins, count, play, halt, fault, timeout, fired, own = zip(*iter_unpack("12B", raw))
        run = max(i for i, x in enumerate(ui) if not x & 128) + 1
        if name == "autonomous_replay":
            a = rising(play)[0]
            b = play.index(0, a)
            first = count.index(1) - 1
            assert b - a == 684 and halt[a + 1] and own[b]
            assert all((ui[first + i] & 31) == uo[a + i] for i in range(685))
            # Align the recorded and replayed windows to their first events.
            add(name, "Replay a captured waveform", "One upload   /   Aligned to the first event",
                0, 685, [("Input [4:0]", [v & 31 for v in ui[first:]], "hex"), ("Replay [4:0]", uo[a:], "hex"),
                         ("CPU halted", halt[a:], "bit")],
                [(0, "Start"), (258, "Edge at +258"), (684, "Stop")],
                [(0, "Input and output share a time origin here. Each bus value is hexadecimal."),
                 (2, "The scheduler keeps driving UO while the processor is halted."),
                 (258, "The recorded transition repeats on the same relative clock."),
                 (684, "All five events match across 685 samples. The last value holds.")])
        elif name == "scheduled_fault":
            a = rising(play)[0]
            assert [uo[a + i] for i in (0, 1, 12)] == [129, 70, 67]
            add(name, "Flip one scheduled symbol", "Programmable XOR   /   16-bit timestamp rollover",
                a - 1, len(ui), [("UO bus", uo, "hex"), ("Bit 2", bit(uo, 2), "bit"),
                ("CPU halted", halt, "bit")], [(1, "FFFE"), (13, "000A")],
                [(0, "The CPU controls the upper nibble. The scheduler owns the lower four bits."),
                 (2, "XOR 04 changes the second output from 42 to 46. The table stays intact."),
                 (13, "After the timer wraps, the final symbol arrives at clock +12.")])
        elif name == "trigger_timeout":
            a = fired.index(0)
            b = timeout.index(1)
            assert uo[b + 4] == 225
            add(name, "Recover from a silent peer", "Qualified trigger   /   Programmable pin timeout",
                a, b + 5, [("UI0", bit(ui, 0), "bit"), ("Triggered", fired, "bit"),
                ("Timeout", timeout, "bit")], [(2, "Glitch"), (fired.index(1, a) - a, "Match"),
                (b - a, "Timeout")], [(0, "A two-clock glitch is too short to trigger a recording."),
                (fired.index(1, a) - a, "Three high samples qualify the trigger. Firmware waits for an edge on UI1."),
                (b - a, "No edge arrived in 64 samples. The CPU resumes and reports E1.")])
        elif name == "uart_tx":
            tx = bit(uo, 7)
            a = tx.index(0, tx.index(1, run))
            bits = [tx[a + 208 + 417 * i] for i in range(10)]
            assert bits[0] == 0 and bits[9] == 1 and sum(v << i for i, v in enumerate(bits[1:9])) == 80
            add(name, "Send a UART character", "8N1   /   417 clocks per bit   /   76.8 kbaud nominal",
                a, a + 4170, [("TX", tx, "bit")],
                [(208 + 417 * i, str(v) if 0 < i < 9 else "Start" if i == 0 else "Stop")
                 for i, v in enumerate(bits)], [(0, "A low start bit opens a ten-bit frame."),
                 (417, "The transmitter sends eight data bits, least significant bit first."),
                 (3753, "The stop bit is high. The receiver decodes 0x50, the letter P.")])
        elif name == "spi_master":
            clk, mosi = bit(out, 3), bit(out, 1)
            ticks = rising(clk)
            assert len(ticks) == 8 and sum(mosi[t] << (7 - i) for i, t in enumerate(ticks)) == 0xA5
            add(name, "Clock a byte over SPI", "Controller   /   Mode 0   /   Most significant bit first",
                run, len(ui), [("CS active low", bit(out, 0), "bit"), ("SCK", clk, "bit"),
                ("MOSI", mosi, "bit")], [(i - run, str(mosi[i])) for i in ticks],
                [(0, "Chip select goes low before the first clock pulse."),
                 (ticks[0] - run, "The target samples MOSI at each rising edge of SCK."),
                 (ticks[-1] - run, "Eight sampled bits yield 1010 0101, or 0xA5.")])
        elif name == "i2c_master":
            scl, sda = bit(pins, 2), bit(pins, 3)
            a = sda.index(0, run) - 30
            ticks = [t for t in rising(scl) if t > a][:9]
            assert [sda[t] for t in ticks] == [0, 1, 0, 1, 0, 0, 0, 0, 0]
            add(name, "Address an I²C target", "Open-drain bus   /   Address 0x28   /   Write",
                a, ticks[-1] + 48, [("SCL", scl, "bit"), ("SDA", sda, "bit")],
                [(t - a, str(sda[t]) if i < 7 else "W" if i == 7 else "ACK") for i, t in enumerate(ticks)],
                [(0, "SDA falls while SCL is high to signal START."),
                 (ticks[0] - a, "Seven address bits and the write bit form the byte 0x50."),
                 (ticks[-1] - a, "The target pulls SDA low on the ninth clock to acknowledge.")])
        elif name == "ps2_device":
            bus = [o | ~e for o, e in zip(out, oe)]
            clk, dat = bit(bus, 1), bit(bus, 0)
            ticks = rising([1 - x for x in clk])
            assert len(ticks) == 11
            add(name, "Check a PS/2 frame", "Device to host   /   Open-drain clock and data",
                run, len(ui), [("Clock", clk, "bit"), ("Data", dat, "bit")],
                [(t - run, str(dat[t])) for t in ticks],
                [(0, "The device generates both the clock and the data waveform."),
                 (ticks[1] - run, "The host samples each data bit on a falling clock edge."),
                 (ticks[-1] - run, "Start, 0x5A, odd parity and stop all pass the receiver checks.")])
        elif name == "usb_data_packet":
            ticks = [t for t in rising(bit(uo, 0)) if t > run]
            assert {y - x for x, y in zip(ticks, ticks[1:])} == {21, 22}
            a = ticks[0] - 4
            add(name, "Encode a USB DATA0 packet", "Low-speed framing   /   Differential output   /   21 or 22 clocks per bit",
                a, len(ui), [("D−", bit(out, 0), "bit"), ("D+", bit(out, 1), "bit")],
                [(ticks[i] - a, lab) for i, lab in [(0, "SYNC"), (8, "DATA0"), (16, "11"), (24, "22"), (32, "CRC-16")]]
                + [(next(t for t in range(ticks[-1],len(out)) if out[t] & 3 == 0) - a, "SE0")],
                [(0, "The sync pattern establishes the line state before the DATA0 identifier."),
                 (ticks[16] - a, "The payload is 0x11 0x22. Hardware encodes the NRZI transitions."),
                 (ticks[32] - a, "A CRC protects the payload. Both lines then go low to end the packet.")])
        else:
            a = count.index(1) - 3
            b = uo.index(160, a)
            assert max(count) == 32
            add(name, "Keep the newest 32 events", "Rolling capture   /   16-bit timestamps   /   16 sampled pins",
                a, b + 1, [("UI0", bit(ui, 0), "bit"), ("Entries", count, "count")],
                [(2, "First edge"), (count.index(32) - a, "Full"), (b - a, "49 edges")],
                [(0, "Each input change stores a timestamp and both eight-bit input ports."),
                 (count.index(32) - a, "The table is full. Each new event replaces the oldest one."),
                 (b - a, "The newest 32 events remain available for readback or replay.")])
    return result

@lru_cache(None)
def font(size, kind="regular"):
    faces = {"regular": "liberation2/LiberationSans-Regular", "bold": "liberation2/LiberationSans-Bold",
             "mono": "dejavu/DejaVuSansMono", "tech": "dejavu/DejaVuSansMono-Bold"}
    return ImageFont.truetype("/usr/share/fonts/truetype/" + faces[kind] + ".ttf", size)


def write(d, xy, text, size, color=TEXT, kind="regular", anchor="lm"):
    d.text(xy, text, font=font(size, kind), fill=color, anchor=anchor)


def plot(d, values, y, kind, color):
    scale = (RIGHT - X) / len(values)
    spans = [0] + [i for i in range(1, len(values)) if values[i] != values[i-1]] + [len(values)]
    points = []
    for i, j in zip(spans, spans[1:]):
        left, right = round(X + scale*i), round(X + scale*j)
        if kind == "hex":
            dx = min(7, (right-left)//3)
            d.line([(left,y),(left+dx,y-20),(right-dx,y-20),(right,y),
                    (right-dx,y+20),(left+dx,y+20),(left,y)], fill=color, width=3)
            if right-left > 38:
                write(d, ((left+right)//2,y), f"{values[i]:02X}", 18, color, "tech", "mm")
        else:
            yp = y+19-round(38*values[i]/(32 if kind=="count" else 1))
            points.extend([(left,yp), (right,yp)])
    if points:
        d.line(points, fill=color, width=3, joint="curve")


def animate(scene, index, total):
    name, title, subtitle, rows, labels, captions = scene
    n = len(rows[0][1])
    canvas = Image.new("RGB", (W,H), BG)
    d = ImageDraw.Draw(canvas)
    d.line([(40,41),(50,41),(50,24),(64,24),(64,41),(77,41)], fill=MINT, width=4)
    write(d,(91,34),"PROTEUS-1",22,TEXT,"bold")
    write(d,(248,34),"RTL SIMULATION   /   32 MHz TARGET",15,SUB,"mono")
    write(d,(1036,34),f"{index:02d}  /  {total:02d}",17,MINT,"tech","rm")
    for i in range(total):
        x = 40 + i * 111
        d.rectangle((x,64,x+102,67), fill=MINT if i==index-1 else "#29384E")
    write(d,(40,111),title,39,TEXT,"bold")
    write(d,(41,153),subtitle,21,SUB)
    d.rounded_rectangle((38,189,W-38,477),radius=12,fill="#101F32",outline="#263C55")
    for k in range(21):
        x = X + 42*k
        d.line((x,239,x,459),fill="#233951" if k%5==0 else "#192C43")
    centers = [round(239+220*(j+.5)/len(rows)) for j in range(len(rows))]
    for j, ((label, values, kind), y) in enumerate(zip(rows, centers)):
        write(d,(57,y-12),label,18,TEXT,"bold")
        d.line((X,y+19,RIGHT,y+19),fill="#243850")
        plot(d,values,y,kind,"#405774")
    positions = []
    for t, label in labels:
        x = round(X+(RIGHT-X)*t/n)
        w = font(16,"tech").getlength(label)/2
        tx = min(RIGHT-w,max(X+w,x))
        positions.append((t,x,tx,label))
        d.line((x,235,x,458), fill="#314660")
        write(d,(tx,216),label,16,SUB,"tech","mm")
    write(d,(57,216),"CYCLE",15,SUB,"mono")
    write(d,(41,562),"test_"+name,16,SUB,"mono")
    write(d,(1038,562),f"{n:,} CLOCKS   /   SLOWED PLAYBACK",15,SUB,"mono","rm")
    active = canvas.copy()
    c = ImageDraw.Draw(active)
    for j, ((label, values, kind), y) in enumerate(zip(rows,centers)):
        plot(c,values,y,kind,(MINT,GOLD,BLUE)[j])
    for k in range(45):
        frac = k/44
        pos = min(n-1, int(frac*n))
        x = X + round((RIGHT-X)*frac)
        frame = canvas.copy()
        if x > X:
            frame.paste(active.crop((X,236,min(RIGHT+1,x+1),460)),(X,236))
        d = ImageDraw.Draw(frame)
        write(d,(175,216),str(pos),16,MINT,"tech","rm")
        for t, px, tx, label in positions:
            if pos>=t:
                write(d,(tx,216),label,16,MINT,"tech","mm")
        for j, ((label, values, kind), y) in enumerate(zip(rows,centers)):
            color=(MINT,GOLD,BLUE)[j]
            val = f"0x{values[pos]:02X}" if kind=="hex" else str(values[pos])
            write(d,(58,y+13),val,17,color,"tech")
            cy = y if kind=="hex" else y+19-round(38*values[pos]/(32 if kind=="count" else 1))
            d.ellipse((x-4,cy-4,x+4,cy+4),fill=color)
        d.line((x,239,x,459), fill="#EDF6FF", width=1)
        d.polygon([(x-5,233),(x+5,233),(x,240)], fill=TEXT)
        caption = next(text for t,text in reversed(captions) if pos>=t)
        assert font(22).getlength(caption) < 960
        d.rectangle((42,505,46,527),fill=MINT)
        write(d,(61,515),caption,22)
        yield frame, (1450 if k==44 else 940 if k==0 else 80)


def main():
    clips = scenes()
    frames, delays = [], []
    # A shared palette keeps the background fixed across frames.
    palette = Image.new("P",(1,1))
    anchors = (BG,"#101F32","#263C55","#405774","#233951","#192C43","#29384E","#314660","#243850")
    colors = list(anchors)
    for base in (BG,"#101F32"):
        for target in (TEXT,SUB,MINT,GOLD,BLUE):
            for step in range(1,23):
                colors.append("#"+"".join(f"{round((int(base[k:k+2],16)*(22-step)+int(target[k:k+2],16)*step)/22):02x}" for k in (1,3,5)))
    palette.putpalette(bytes.fromhex("".join(c[1:] for c in colors)).ljust(768,b"\0"))
    for idx, scene in enumerate(clips,1):
        for frame, ms in animate(scene,idx,len(clips)):
            frames.append(frame.quantize(palette=palette,dither=Image.Dither.NONE))
            delays.append(ms)
        print(idx,scene[0],flush=True)
        frames[-1].save(DATA / f"preview-{idx}.png")
    OUT.parent.mkdir(parents=True,exist_ok=True)
    frames[0].save(OUT,save_all=True,append_images=frames[1:],duration=delays,
                   optimize=False,disposal=1,loop=0)
    print(f"{len(frames)} frames, {sum(delays)/1000:.2f} seconds, {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
