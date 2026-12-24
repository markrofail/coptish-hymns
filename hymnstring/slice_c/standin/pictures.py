"""One picture per phrase for the blind stand-in readers (D9): spectrogram, pitch in cents from the phrase's median,
and loudness, on one time axis, with the syllable starts marked. Ported from the Phase 2 reading tool. Pitch is only
ever shown relative to the median: no pitch names, semitones or tempo."""

import base64
import shutil
import struct
import subprocess
import zlib
from collections.abc import Sequence
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np

from hymnstring.contracts import PitchTrack

WIDTH, HEIGHT = 2000, 1015
LEFT, RIGHT = 80, 20
PLOT_W = WIDTH - LEFT - RIGHT
SPECTROGRAM, PITCH, LOUDNESS = (82, 410), (450, 660), (700, 925)
HOP_S = 0.005
WINDOW_S = 0.025
BAND_HZ = (150.0, 2500.0)
_STOPS = np.array([[0, 0, 0], [30, 10, 80], [140, 30, 120], [235, 100, 40], [255, 245, 170]], float)


class PictureError(Exception):
    """A picture could not be made. The message says what to do."""


def _png_bytes(rgb: np.ndarray) -> bytes:
    height, width, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = struct.pack(">I", len(data)) + tag + data
        return body + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _colours(values: np.ndarray) -> np.ndarray:
    position = np.clip(values, 0, 1) * (len(_STOPS) - 1)
    low = np.minimum(position.astype(int), len(_STOPS) - 2)
    fraction = (position - low)[..., None]
    return (_STOPS[low] * (1 - fraction) + _STOPS[low + 1] * fraction).astype(np.uint8)


def _power(samples: np.ndarray, rate: int, first: int, count: int) -> tuple[np.ndarray, np.ndarray]:
    """Power spectra of `count` frames from 5 ms frame `first` (frame k is centred at k x 5 ms), and the bin
    frequencies. Frames outside the recording are silent. A mild pre-emphasis helps the display."""
    window = max(int(round(WINDOW_S * rate)), 8)
    size = 1 << (window - 1).bit_length()
    hop = HOP_S * rate
    x = np.asarray(samples, dtype=np.float64)
    x = np.append(x[:1], x[1:] - 0.97 * x[:-1]) if len(x) else x
    centres = np.rint((first + np.arange(count)) * hop).astype(int)
    padded = np.concatenate([np.zeros(window), x, np.zeros(window)])
    index = centres[:, None] - window // 2 + np.arange(window)[None, :] + window
    index = np.clip(index, 0, len(padded) - 1)
    frames = padded[index] * np.hanning(window)
    return np.abs(np.fft.rfft(frames, size, axis=1)) ** 2, np.fft.rfftfreq(size, 1 / rate)


def _db(power: np.ndarray) -> np.ndarray:
    return 10 * np.log10(np.maximum(power, 1e-12))


def render_phrase_svg(samples: np.ndarray, rate: int, track: PitchTrack, start_s: float, end_s: float,
                      marks: Sequence[tuple[float, str]]) -> str:
    """The picture of `start_s` to `end_s` as SVG. `marks` are (time, label) syllable starts; those outside the
    span are left out. Loudness is a band in 10 ms frames in white and 3-8 kHz energy in orange."""
    if not end_s > start_s:
        raise PictureError(f"the span {start_s} to {end_s} is empty")
    first = int(round(start_s / HOP_S))
    count = max(int(round((end_s - start_s) / HOP_S)), 2)
    power, freqs = _power(samples, rate, first, count)
    t0, t1 = start_s, start_s + count * HOP_S
    shown = np.searchsorted(freqs, 6000) + 1
    spec = _db(power[:, :shown]).T[::-1]
    spec = (spec - (spec.max() - 70)) / 70
    image = base64.b64encode(_png_bytes(np.ascontiguousarray(_colours(np.repeat(spec, 3, axis=0))))).decode()
    band = (freqs >= BAND_HZ[0]) & (freqs <= BAND_HZ[1])
    high = (freqs >= 3000) & (freqs <= min(8000, rate / 2 * 0.99))
    band_db = _db(power[:, band].sum(axis=1) / 400**2 * 100)[::2]
    high_db = _db(power[:, high].sum(axis=1) / 400**2 * 100) if high.any() else np.full(count, -120.0)

    def x_of(t: float) -> float:
        return LEFT + (t - t0) / (t1 - t0) * PLOT_W

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{WIDTH}" '
           f'height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" font-family="Helvetica, Arial, sans-serif">',
           f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#101014"/>',
           f'<image x="{LEFT}" y="{SPECTROGRAM[0]}" width="{PLOT_W}" height="{SPECTROGRAM[1] - SPECTROGRAM[0]}" '
           f'preserveAspectRatio="none" xlink:href="data:image/png;base64,{image}"/>']
    for top, bottom in (SPECTROGRAM, PITCH, LOUDNESS):
        out.append(f'<rect x="{LEFT}" y="{top}" width="{PLOT_W}" height="{bottom - top}" fill="none" '
                   f'stroke="#888" stroke-width="1"/>')
    for top, bottom in (PITCH, LOUDNESS):
        out.append(f'<rect x="{LEFT}" y="{top}" width="{PLOT_W}" height="{bottom - top}" fill="#181820" '
                    f'fill-opacity="0.6"/>')
    for (top, _), name in ((SPECTROGRAM, "spectrogram Hz"), (PITCH, "pitch (cents from the median)"),
                           (LOUDNESS, "loudness dB")):
        out.append(f'<text x="{LEFT + 4}" y="{top + 16}" fill="#ccc" font-size="14">{name}</text>')
    for hz in (1000, 2000, 3000, 4000, 5000):
        y = SPECTROGRAM[1] - hz / 6000 * (SPECTROGRAM[1] - SPECTROGRAM[0])
        out.append(f'<line x1="{LEFT}" x2="{LEFT + PLOT_W}" y1="{y:.1f}" y2="{y:.1f}" stroke="#fff" '
                   f'stroke-opacity="0.25" stroke-dasharray="2,4"/>')
        out.append(f'<text x="{LEFT - 6}" y="{y + 5:.1f}" fill="#ddd" font-size="15" text-anchor="end">{hz // 1000}k</text>')

    hop = track.hop_s
    i0, i1 = int(t0 / hop), int(t1 / hop) + 1
    f0 = np.array([np.nan if f is None else f for f in track.f0_hz[i0:i1]], dtype=float)
    voiced = ~np.isnan(f0)
    cents = np.full(len(f0), np.nan)
    low_c, high_c = -400.0, 400.0
    if voiced.any():
        cents = 1200 * np.log2(f0 / np.median(f0[voiced]))
        low_c = min(low_c, np.floor(np.nanmin(cents) / 200) * 200)
        high_c = max(high_c, np.ceil(np.nanmax(cents) / 200) * 200)

    def y_pitch(c: float) -> float:
        return PITCH[1] - 8 - (c - low_c) / (high_c - low_c) * (PITCH[1] - PITCH[0] - 16)

    c = low_c
    while c <= high_c + 1:
        big = int(c) % 200 == 0
        out.append(f'<line x1="{LEFT}" x2="{LEFT + PLOT_W}" y1="{y_pitch(c):.1f}" y2="{y_pitch(c):.1f}" stroke="#fff" '
                   f'stroke-opacity="{0.35 if big else 0.14}"/>')
        if big:
            out.append(f'<text x="{LEFT - 6}" y="{y_pitch(c) + 5:.1f}" fill="#ddd" font-size="14" '
                       f'text-anchor="end">{int(c)}</text>')
        c += 100
    k = 0
    while k < len(f0):  # unvoiced stretches
        if voiced[k]:
            k += 1
            continue
        e = k
        while e < len(f0) and not voiced[e]:
            e += 1
        xa, xb = max(x_of((i0 + k) * hop), LEFT), min(x_of((i0 + e) * hop), LEFT + PLOT_W)
        if xb > xa:
            out.append(f'<rect x="{xa:.1f}" y="{LOUDNESS[0]}" width="{xb - xa:.1f}" height="{LOUDNESS[1] - LOUDNESS[0]}" '
                       f'fill="#808090" fill-opacity="0.28"/>')
            out.append(f'<rect x="{xa:.1f}" y="{PITCH[0]}" width="{xb - xa:.1f}" height="{PITCH[1] - PITCH[0]}" '
                       f'fill="#808090" fill-opacity="0.12"/>')
        k = e
    run: list[str] = []

    def flush() -> None:
        if len(run) > 1:
            out.append('<polyline fill="none" stroke="#7fffd4" stroke-width="2.5" points="' + " ".join(run) + '"/>')
        elif run:
            cx, cy = run[0].split(",")
            out.append(f'<circle cx="{cx}" cy="{cy}" r="2" fill="#7fffd4"/>')
        run.clear()

    for k, value in enumerate(cents):
        if np.isnan(value):
            flush()
        else:
            run.append(f"{x_of((i0 + k) * hop):.1f},{y_pitch(value):.1f}")
    flush()

    top_db = max(float(band_db.max()), float(high_db.max()))
    bottom_db = top_db - 60

    def y_loud(d) -> float:
        return LOUDNESS[1] - 6 - (np.clip(d, bottom_db, top_db) - bottom_db) / (top_db - bottom_db) * (
            LOUDNESS[1] - LOUDNESS[0] - 12)

    d = np.ceil(bottom_db / 10) * 10
    while d <= top_db:
        out.append(f'<line x1="{LEFT}" x2="{LEFT + PLOT_W}" y1="{y_loud(d):.1f}" y2="{y_loud(d):.1f}" stroke="#fff" '
                   f'stroke-opacity="0.15"/>')
        out.append(f'<text x="{LEFT - 6}" y="{y_loud(d) + 5:.1f}" fill="#ddd" font-size="14" text-anchor="end">{int(d)}</text>')
        d += 10
    out.append('<polyline fill="none" stroke="#ffffff" stroke-width="2.2" points="' + " ".join(
        f"{x_of(t0 + 2 * j * HOP_S):.1f},{y_loud(v):.1f}" for j, v in enumerate(band_db)) + '"/>')
    out.append('<polyline fill="none" stroke="#ff9f1c" stroke-width="2" points="' + " ".join(
        f"{x_of(t0 + j * HOP_S):.1f},{y_loud(v):.1f}" for j, v in enumerate(high_db)) + '"/>')

    t = np.ceil(t0 * 10 - 1e-9) / 10
    while t <= t1 + 1e-9:
        major = abs(t * 2 - round(t * 2)) < 1e-6
        for top, bottom in (SPECTROGRAM, PITCH, LOUDNESS):
            out.append(f'<line x1="{x_of(t):.1f}" x2="{x_of(t):.1f}" y1="{top}" y2="{bottom}" stroke="#fff" '
                       f'stroke-opacity="{0.6 if major else 0.22}" stroke-width="{1.8 if major else 0.7}"/>')
        if major:
            out.append(f'<text x="{x_of(t):.1f}" y="{LOUDNESS[1] + 22}" fill="#fff" font-size="18" '
                       f'text-anchor="middle">{t:.1f}</text>')
        t += 0.1
    out.append(f'<text x="{LEFT + PLOT_W / 2}" y="{LOUDNESS[1] + 46}" fill="#aaa" font-size="14" text-anchor="middle">'
               "time in seconds (thin line 0.1 s, thick line 0.5 s)</text>")

    row = 0
    for time, label in sorted(marks):
        if not t0 <= time <= t1:
            continue
        for top, bottom in (SPECTROGRAM, PITCH, LOUDNESS):
            out.append(f'<line x1="{x_of(time):.1f}" x2="{x_of(time):.1f}" y1="{top}" y2="{bottom}" stroke="#fff" '
                       f'stroke-width="1.6" stroke-opacity="0.9"/>')
        y = 40 + (row % 3) * 14
        row += 1
        out.append(f'<text x="{x_of(time):.1f}" y="{y}" fill="#fff" font-size="13" font-weight="bold" '
                   f'text-anchor="middle">{escape(label)}</text>')
        out.append(f'<line x1="{x_of(time):.1f}" x2="{x_of(time):.1f}" y1="{y + 3}" y2="{SPECTROGRAM[0]}" stroke="#fff" '
                   f'stroke-width="1" stroke-opacity="0.6"/>')
    out.append(f'<text x="{LEFT}" y="22" fill="#fff" font-size="18" font-weight="bold">{t0:.1f} - {t1:.1f} s</text>')
    legend = [("#7fffd4", "pitch"), ("#ffffff", "band loudness"), ("#ff9f1c", "3-8 kHz energy"),
              ("#ffffff", "white line: syllable start, index and rough spelling")]
    lx = LEFT + 160
    for colour, name in legend:
        out.append(f'<line x1="{lx}" x2="{lx + 22}" y1="17" y2="17" stroke="{colour}" stroke-width="3"/>'
                   f'<text x="{lx + 28}" y="22" fill="#ddd" font-size="14">{escape(name)}</text>')
        lx += 190 if len(name) < 20 else 420
    out.append(f'<text x="{LEFT}" y="{HEIGHT - 8}" fill="#999" font-size="13">grey shading = unvoiced.</text>')
    out.append("</svg>")
    return "\n".join(out)


def to_png(svg: Path, png: Path) -> None:
    """The SVG as a 2000 px wide PNG, with `rsvg-convert`."""
    tool = shutil.which("rsvg-convert")
    if tool is None:
        raise PictureError("rsvg-convert is not installed: run `brew install librsvg`")
    done = subprocess.run([tool, "-w", "2000", "-o", str(png), str(svg)], capture_output=True, text=True)
    if done.returncode:
        raise PictureError(f"rsvg-convert failed on {svg}: {done.stderr.strip()}")
