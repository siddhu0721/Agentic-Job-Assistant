"""Assemble synced 1080x1920 9:16 MP4 from Roblox Studio captures + vo.wav + subtle ambient score/SFX.

Uses PyAV (bundled libavcodec/libx264/aac) so no external ffmpeg binary is required.
"""
import math
import os
import av
import numpy as np
import soundfile as sf

ROOT = r"d:\Agentic-Job-Assistant\anchor-short"
CAP_DIR = os.path.join(ROOT, "captures")
TAKE_A = os.path.join(CAP_DIR, "takeA2.mp4")
TAKE_B = os.path.join(CAP_DIR, "takeB.mp4")
VO_WAV = os.path.join(ROOT, "vo.wav")
OUT_MP4 = os.path.join(ROOT, "anchor_short_9x16.mp4")
OUT_SHEET = os.path.join(ROOT, "anchor_short_sheet.jpg")

# Verified black_end timestamps from frame scan
A_BLACK_END = 3.325  # takeA2 t=0.00 starts here
B_BLACK_END = 0.683  # takeB  t=24.00 starts here
SPLIT_T = 24.0
END_T = 46.8
FPS = 30
OUT_W, OUT_H = 1080, 1920
SR = 48000


def resample_linear(x, src_sr, dst_sr):
    if src_sr == dst_sr:
        return x.astype(np.float32)
    n_dst = int(round(len(x) * dst_sr / src_sr))
    src_idx = np.linspace(0, len(x) - 1, n_dst, dtype=np.float64)
    return np.interp(src_idx, np.arange(len(x)), x).astype(np.float32)


def make_score_and_sfx(total_samples):
    """Build a tasteful subtle cinematic ambient pad + gentle SFX cues aligned to story beats."""
    rng = np.random.default_rng(42)
    t = np.arange(total_samples, dtype=np.float32) / SR
    mix = np.zeros(total_samples, dtype=np.float32)

    # Soft harmonic pad chords: warm (0-21s) -> tense minor storm (21-37s) -> uplifting warm (37-46.8s)
    chords = [
        (0.0, 5.4, [130.81, 196.00, 246.94, 329.63], 0.036),   # Cmaj7
        (5.4, 10.0, [146.83, 220.00, 261.63, 329.63], 0.034),  # Dm7
        (10.0, 15.9, [110.00, 164.81, 196.00, 246.94], 0.036), # Am7
        (15.9, 21.1, [87.31, 130.81, 174.61, 220.00], 0.038),  # Fmaj
        (21.1, 26.3, [73.42, 110.00, 130.81, 174.61], 0.044),  # Dm dark
        (26.3, 32.7, [65.41, 98.00, 155.56, 196.00], 0.046),   # Cm tense
        (32.7, 37.0, [87.31, 123.47, 155.56, 207.65], 0.042),  # Fdim/tension
        (37.0, 41.9, [130.81, 196.00, 261.63, 329.63], 0.048), # C heroic lift
        (41.9, 46.8, [130.81, 196.00, 246.94, 329.63], 0.042), # Cmaj7 resolve
    ]
    for s, e, freqs, amp in chords:
        i0, i1 = int(s * SR), min(total_samples, int(e * SR))
        if i1 <= i0:
            continue
        seg_t = np.arange(i1 - i0, dtype=np.float32) / SR
        dur = max(0.2, e - s)
        # Smooth crossfade envelope
        env = np.minimum(1.0, seg_t / 0.8) * np.minimum(1.0, (dur - seg_t) / 0.9)
        pad = np.zeros_like(seg_t)
        for f in freqs:
            pad += np.sin(2 * math.pi * f * seg_t) * 0.65
            pad += np.sin(2 * math.pi * (f * 1.003) * seg_t) * 0.35
        pad /= max(1, len(freqs))
        mix[i0:i1] += pad * env * amp

    # Soft filtered rain/wind bed during storm (21.0..40.0)
    w0, w1 = int(21.0 * SR), min(total_samples, int(40.2 * SR))
    wt = np.arange(w1 - w0, dtype=np.float32) / SR
    wdur = (w1 - w0) / SR
    wenv = np.minimum(1.0, wt / 1.5) * np.minimum(1.0, (wdur - wt) / 2.2)
    noise = rng.standard_normal(w1 - w0).astype(np.float32)
    # Simple moving-average lowpass for cozy ocean storm rumble
    k = np.ones(48, dtype=np.float32) / 48.0
    rain = np.convolve(noise, k, mode="same")
    mix[w0:w1] += rain * wenv * 0.14

    def add_chime(sec, freq, dur=0.9, amp=0.11):
        i0 = int(sec * SR)
        n = min(int(dur * SR), total_samples - i0)
        if n <= 0:
            return
        st = np.arange(n, dtype=np.float32) / SR
        env = np.exp(-st * 4.5) * np.minimum(1.0, st / 0.012)
        tone = 0.7 * np.sin(2 * math.pi * freq * st) + 0.3 * np.sin(2 * math.pi * freq * 2.0 * st)
        mix[i0:i0 + n] += tone * env * amp

    def add_pop(sec, f0=320, f1=680, dur=0.16, amp=0.16):
        i0 = int(sec * SR)
        n = min(int(dur * SR), total_samples - i0)
        if n <= 0:
            return
        st = np.arange(n, dtype=np.float32) / SR
        phase = 2 * math.pi * (f0 * st + 0.5 * (f1 - f0) * st * st / dur)
        env = np.exp(-st * 18.0) * np.minimum(1.0, st / 0.006)
        mix[i0:i0 + n] += np.sin(phase) * env * amp

    def add_thunder(sec, dur=2.2, amp=0.22):
        i0 = int(sec * SR)
        n = min(int(dur * SR), total_samples - i0)
        if n <= 0:
            return
        st = np.arange(n, dtype=np.float32) / SR
        raw = rng.standard_normal(n).astype(np.float32)
        rumble = np.convolve(raw, np.ones(180, dtype=np.float32) / 180.0, mode="same")
        env = np.exp(-st * 1.45) * np.minimum(1.0, st / 0.06)
        mix[i0:i0 + n] += rumble * env * amp * 2.6

    def add_snap(sec, dur=0.18, amp=0.22):
        i0 = int(sec * SR)
        n = min(int(dur * SR), total_samples - i0)
        if n <= 0:
            return
        st = np.arange(n, dtype=np.float32) / SR
        raw = rng.standard_normal(n).astype(np.float32)
        env = np.exp(-st * 30.0)
        crack = raw * env + 0.5 * np.sin(2 * math.pi * 160 * np.exp(-st * 12) * st) * env
        mix[i0:i0 + n] += crack * amp

    def add_thump(sec, freq=120, dur=0.26, amp=0.18):
        i0 = int(sec * SR)
        n = min(int(dur * SR), total_samples - i0)
        if n <= 0:
            return
        st = np.arange(n, dtype=np.float32) / SR
        env = np.exp(-st * 14.0) * np.minimum(1.0, st / 0.008)
        mix[i0:i0 + n] += np.sin(2 * math.pi * freq * np.exp(-st * 5) * st) * env * amp

    # Story-beat SFX synced to vo_timing.json
    add_pop(3.52, 260, 740, 0.20, 0.14)      # Kid2 hits 0
    add_pop(11.88, 380, 620, 0.14, 0.08)     # Cole 20 pop
    add_chime(13.60, 659.25, 0.8, 0.08)      # Noah 100 shimmer
    add_thunder(21.32, 2.5, 0.24)            # Storm hit the bay
    add_chime(24.94, 293.66, 0.6, 0.09)      # Warning red 5
    add_pop(26.90, 440, 180, 0.24, 0.15)     # Cole tag hits 0
    add_snap(28.14, 0.22, 0.24)              # Tether snapped
    add_thunder(28.14, 1.8, 0.18)            # Lightning crack
    add_chime(36.02, 523.25, 1.3, 0.11)      # "I'm done waiting, Dad"
    add_chime(37.12, 659.25, 1.0, 0.11)      # "At forty"
    add_thump(38.78, 130, 0.28, 0.18)        # Caught Cole mid-air
    add_chime(38.80, 783.99, 0.9, 0.09)      # Catch sparkle
    add_thump(41.28, 95, 0.28, 0.14)         # Soft dock landing

    # Gentle fade-out at end
    f_len = int(1.6 * SR)
    mix[-f_len:] *= np.linspace(1.0, 0.0, f_len, dtype=np.float32)
    return mix


def load_frames_indexed(path, start_offset, need_dur):
    """Return list of (local_t, av.VideoFrame) covering [0, need_dur] after start_offset."""
    c = av.open(path)
    frames = []
    for f in c.decode(video=0):
        t = float(f.time) - start_offset
        if t < -0.05:
            continue
        if t > need_dur + 0.15:
            break
        frames.append((max(0.0, t), f.to_ndarray(format="rgb24")))
    c.close()
    print(f"loaded {len(frames)} frames from {os.path.basename(path)} (span {frames[0][0]:.2f}..{frames[-1][0]:.2f}s)")
    return frames


def pick_frame(frames, target_t):
    lo, hi = 0, len(frames) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if frames[mid][0] <= target_t:
            lo = mid
        else:
            hi = mid - 1
    return frames[lo][1]


def crop_9x16(arr):
    h, w, _ = arr.shape
    cw = int(round(h * 9 / 16))
    cw -= cw % 2
    x0 = (w - cw) // 2
    return np.ascontiguousarray(arr[:, x0:x0 + cw, :])


def main():
    total_frames = int(round(END_T * FPS))
    total_samples = int(round(END_T * SR))

    # 1. Load source frames
    frames_a = load_frames_indexed(TAKE_A, A_BLACK_END, SPLIT_T)
    frames_b = load_frames_indexed(TAKE_B, B_BLACK_END, END_T - SPLIT_T)

    # 2. Prepare mixed stereo audio (vo.wav + subtle ambient score & SFX)
    vo_raw, vo_sr = sf.read(VO_WAV, dtype="float32")
    if vo_raw.ndim > 1:
        vo_raw = vo_raw.mean(axis=1)
    vo = resample_linear(vo_raw, vo_sr, SR)
    vo_full = np.zeros(total_samples, dtype=np.float32)
    vo_full[:min(len(vo), total_samples)] = vo[:total_samples]

    bg = make_score_and_sfx(total_samples)
    mixed = vo_full + bg
    peak = float(np.abs(mixed).max())
    if peak > 0.94:
        mixed = mixed / peak * 0.94
    stereo = np.stack([mixed, mixed], axis=0)  # planar (2, N)

    # 3. Encode 1080x1920 H.264 + AAC MP4
    out = av.open(OUT_MP4, mode="w")
    vstream = out.add_stream("libx264", rate=FPS)
    vstream.width = OUT_W
    vstream.height = OUT_H
    vstream.pix_fmt = "yuv420p"
    vstream.options = {"crf": "19", "preset": "fast", "movflags": "+faststart"}

    astream = out.add_stream("aac", rate=SR)
    astream.layout = "stereo"
    astream.bit_rate = 192000

    sheet_indices = {int(round((total_frames - 6) * (k + 0.5) / 18)) for k in range(18)}
    sheet_tiles = []

    for i in range(total_frames):
        gt = i / FPS
        if gt < SPLIT_T:
            raw = pick_frame(frames_a, gt)
        else:
            raw = pick_frame(frames_b, gt - SPLIT_T)
        cropped = crop_9x16(raw)
        vf = av.VideoFrame.from_ndarray(cropped, format="rgb24")
        if i in sheet_indices:
            thumb = vf.reformat(width=270, height=480, format="rgb24", interpolation="BILINEAR").to_ndarray()
            sheet_tiles.append(thumb)
        scaled = vf.reformat(width=OUT_W, height=OUT_H, format="yuv420p", interpolation="BICUBIC")
        scaled.pts = i
        for pkt in vstream.encode(scaled):
            out.mux(pkt)
        if i % 300 == 0:
            print(f"  encoded video {i}/{total_frames} ({gt:.1f}s)", flush=True)

    for pkt in vstream.encode():
        out.mux(pkt)

    # Encode audio in 1024-sample frames
    chunk = 1024
    pts = 0
    for pos in range(0, total_samples, chunk):
        seg = stereo[:, pos:pos + chunk]
        if seg.shape[1] < chunk:
            pad = np.zeros((2, chunk), dtype=np.float32)
            pad[:, :seg.shape[1]] = seg
            seg = pad
        af = av.AudioFrame.from_ndarray(np.ascontiguousarray(seg), format="fltp", layout="stereo")
        af.sample_rate = SR
        af.pts = pts
        pts += chunk
        for pkt in astream.encode(af):
            out.mux(pkt)
    for pkt in astream.encode():
        out.mux(pkt)

    out.close()
    print(f"WROTE {OUT_MP4} ({os.path.getsize(OUT_MP4) / (1024*1024):.2f} MB)")

    # Save 6x3 contact sheet as JPEG using PyAV (no PIL dependency)
    if len(sheet_tiles) >= 18:
        cols, rows = 6, 3
        canvas = np.zeros((rows * 480, cols * 270, 3), dtype=np.uint8)
        for idx, tile in enumerate(sheet_tiles[:18]):
            r, c = divmod(idx, cols)
            canvas[r * 480:(r + 1) * 480, c * 270:(c + 1) * 270] = tile
        sc = av.open(OUT_SHEET, mode="w", format="image2")
        ss = sc.add_stream("mjpeg", rate=1)
        ss.width = cols * 270
        ss.height = rows * 480
        ss.pix_fmt = "yuvj420p"
        sf_out = av.VideoFrame.from_ndarray(canvas, format="rgb24").reformat(format="yuvj420p")
        for pkt in ss.encode(sf_out):
            sc.mux(pkt)
        for pkt in ss.encode():
            sc.mux(pkt)
        sc.close()
        print(f"WROTE {OUT_SHEET}")


if __name__ == "__main__":
    main()
