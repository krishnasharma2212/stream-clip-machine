"""Images Claude looks at (one call each, small):
  sheet.jpg   12 labelled frames across the raw clip (where the action is, what happens when)
  layout.jpg  2 frames at 960x540 with a labelled 10 % grid (to read the facecam box + gameplay area)
  preview.jpg 8 frames of the rendered final.mp4 (QC)"""
import subprocess

from PIL import Image, ImageDraw, ImageFont

from .config import NO_WINDOW, ROOT, tool

FONT = ROOT / "assets" / "fonts" / "inter-tight-800.ttf"


def grab(video, t, width):
    r = subprocess.run([tool("ffmpeg"), "-v", "error", "-ss", f"{max(0, t):.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                       capture_output=True, creationflags=NO_WINDOW)
    from io import BytesIO
    return Image.open(BytesIO(r.stdout)).convert("RGB") if r.stdout else None


def _font(size):
    return ImageFont.truetype(str(FONT), size)


def sheet(video, duration, out, n=12, cols=4, width=400, marks=None):
    """marks: {seconds: label} drawn in red on the nearest tile (e.g. the chat spike)."""
    times = [duration * (i + 0.5) / n for i in range(n)]
    tiles = [grab(video, t, width) for t in times]
    tiles = [t for t in tiles if t]
    if not tiles:
        raise RuntimeError("no frames")
    w, h = tiles[0].size
    rows = (len(tiles) + cols - 1) // cols
    img = Image.new("RGB", (cols * w, rows * (h + 26)), "black")
    d = ImageDraw.Draw(img)
    f = _font(18)
    for i, (t, tile) in enumerate(zip(times, tiles)):
        x, y = (i % cols) * w, (i // cols) * (h + 26)
        img.paste(tile, (x, y + 26))
        label = f"{t:5.1f}s"
        if marks:
            near = [lab for mt, lab in marks.items() if abs(mt - t) <= duration / n / 2]
            if near:
                label += "  <" + ",".join(near) + ">"
        d.text((x + 6, y + 3), label, fill="red" if marks and "<" in label else "white", font=f)
    img.save(out, quality=82)
    return out


def layout(video, times, out, width=960):
    frames = [grab(video, t, width) for t in times]
    frames = [f for f in frames if f]
    w, h = frames[0].size
    img = Image.new("RGB", (w, len(frames) * h), "black")
    f = _font(16)
    for k, fr in enumerate(frames):
        d = ImageDraw.Draw(fr, "RGBA")
        for i in range(1, 10):
            x, y = int(w * i / 10), int(h * i / 10)
            d.line([(x, 0), (x, h)], fill=(255, 255, 0, 110), width=1)
            d.line([(0, y), (w, y)], fill=(255, 255, 0, 110), width=1)
            d.text((x + 2, 2), f".{i}", fill=(255, 255, 0, 255), font=f)
            d.text((2, y + 1), f".{i}", fill=(255, 255, 0, 255), font=f)
        d.text((w - 90, h - 24), f"{times[k]:.1f}s", fill=(255, 80, 80, 255), font=f)
        img.paste(fr, (0, k * h))
    img.save(out, quality=85)
    return out


def preview(video, duration, out, n=8):
    return sheet(video, duration, out, n=n, cols=4, width=240)
