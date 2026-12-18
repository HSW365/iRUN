"""iRun vocal chain: one box that does the whole vocal mix, built on free ffmpeg filters.

  python engine/vocalchain.py in.wav out.wav                    # the One Box chain (default)
  python engine/vocalchain.py in.wav out.wav --chain one-box --loudness -14
  python engine/vocalchain.py --list                            # print the chains as JSON

Signal order (same as HSW365studio and the Studio One 5 preset in assets/vocalchain/):
  noise gate -> low cut -> tone EQ -> opto compressor -> split-band de-esser -> air -> reverb -> limiter
The editor (engine/editor.py) runs this on any voice track whose "chain" is set, before the mix.
Public CI logs: never print file names or text.
"""
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

# Every value is in plain units (dB, Hz, ms, %). "one-box" is the chain read from the reference video.
CHAINS = {
    "one-box": {
        "name": "One Box vocal chain",
        "about": "Gate, 75 Hz low cut, opto compressor, 6 kHz de-esser, a little air, a soft room and a limiter.",
        "gate": {"on": True, "amount": 31, "threshold_db": -48, "attack_ms": 5, "release_ms": 120},
        "low_cut": {"hz": 75, "slope": 12},
        "eq": [{"type": "peak", "hz": 300, "gain_db": -0.5, "q": 1.2},
               {"type": "high_shelf", "hz": 10000, "gain_db": 1.0}],
        "comp": {"on": True, "character": "opto", "threshold_db": -21, "ratio": 2.4, "attack_ms": 28,
                 "release_ms": 210, "makeup_db": 3.8, "mix": 100},
        "deess": {"on": True, "hz": 6000, "threshold_db": -39, "range_db": 4.1, "smoothing_ms": 85},
        "reverb": {"on": True, "mix": 22, "decay_s": 1.6, "predelay_ms": 18, "tone_hz": 8000, "low_cut_hz": 250},
        "limiter": {"on": True, "ceiling_db": -1.0},
    },
    "one-box-dry": {
        "name": "One Box (dry)",
        "about": "The same chain with no reverb, for voiceovers and spoken lines.",
        "inherit": "one-box",
        "reverb": {"on": False},
    },
}


def chain(name):
    c = CHAINS.get(name) or CHAINS["one-box"]
    if "inherit" in c:
        base = json.loads(json.dumps(CHAINS[c["inherit"]]))
        for k, v in c.items():
            if k != "inherit":
                base[k] = {**base.get(k, {}), **v} if isinstance(v, dict) else v
        c = base
    return c


def db2lin(db):
    return 10 ** (db / 20.0)


def dry_graph(c):
    """Everything before the reverb, as one ffmpeg -af chain."""
    f = []
    g = c.get("gate") or {}
    if g.get("on"):
        # amount = how far the gate pulls the room down (31% -> about -12 dB)
        rng = db2lin(-40 * g.get("amount", 30) / 100.0)
        f.append(f"agate=threshold={db2lin(g.get('threshold_db', -48)):.5f}:range={max(rng, 0.0001):.4f}"
                 f":attack={g.get('attack_ms', 5)}:release={g.get('release_ms', 120)}:ratio=3:knee=2.8")
    lc = c.get("low_cut") or {}
    if lc.get("hz"):
        poles = 2 if lc.get("slope", 12) <= 12 else 4
        f.append(f"highpass=f={lc['hz']}:p=2" + (f",highpass=f={lc['hz']}:p=2" if poles == 4 else ""))
    for b in c.get("eq") or []:
        if not b.get("gain_db"):
            continue
        if b["type"] == "high_shelf":
            f.append(f"highshelf=f={b['hz']}:g={b['gain_db']}")
        elif b["type"] == "low_shelf":
            f.append(f"lowshelf=f={b['hz']}:g={b['gain_db']}")
        else:
            f.append(f"equalizer=f={b['hz']}:t=q:w={b.get('q', 1)}:g={b['gain_db']}")
    cp = c.get("comp") or {}
    if cp.get("on"):
        knee = 4 if cp.get("character") == "opto" else 2.5   # opto: soft, program-dependent feel
        f.append(f"acompressor=threshold={db2lin(cp['threshold_db']):.5f}:ratio={cp['ratio']}"
                 f":attack={cp['attack_ms']}:release={cp['release_ms']}:knee={knee}"
                 f":makeup={db2lin(cp.get('makeup_db', 0)):.4f}:mix={cp.get('mix', 100) / 100:.2f}:detection=rms")
    return f


def deess_graph(c, src, dst):
    """Split-band de-esser: Linkwitz-Riley split at hz, only the top band is squeezed, sum is flat when idle."""
    d = c.get("deess") or {}
    if not d.get("on"):
        return [f"{src}anull{dst}"]
    hz = d["hz"]
    # ratio picked so a loud S is pulled down by about range_db and no more
    ratio = max(1.5, min(8.0, 1 + d.get("range_db", 4) / 3.0))
    return [f"{src}asplit=2[dsh][dsl]",
            f"[dsh]highpass=f={hz}:p=2,highpass=f={hz}:p=2,"
            f"acompressor=threshold={db2lin(d['threshold_db']):.5f}:ratio={ratio:.2f}:attack=1"
            f":release={d.get('smoothing_ms', 85)}:knee=2[dhi]",
            f"[dsl]lowpass=f={hz}:p=2,lowpass=f={hz}:p=2[dlo]",
            f"[dhi][dlo]amix=inputs=2:normalize=0{dst}"]


def write_ir(path, sr=48000, decay=1.6, predelay_ms=18, tone_hz=8000, seed=365):
    """Stereo room tail (decorrelated noise, exponential decay, darker as it fades), unit energy per channel."""
    rnd = random.Random(seed)
    n = int(sr * decay)
    pre = int(sr * predelay_ms / 1000)
    a0 = math.exp(-2 * math.pi * tone_hz / sr)
    chans = []
    for _ in range(2):
        lp, out = 0.0, [0.0] * (pre + n)
        for i in range(n):
            t = i / sr
            damp = a0 + (1 - a0) * 0.6 * min(1.0, t / decay)
            lp = lp * damp + rnd.uniform(-1, 1) * (1 - damp)
            out[pre + i] = lp * math.exp(-6.9 * t / decay)
        energy = math.sqrt(sum(x * x for x in out)) or 1
        chans.append([x / energy for x in out])   # unit energy: the tail sits at the input's level
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<hh", int(chans[0][i] * 32000), int(chans[1][i] * 32000))
                               for i in range(len(chans[0]))))
    return path


def build(c, has_ir):
    """filter_complex from input 0 (voice) [and input 1 (IR)] to [out]."""
    fc = ["[0:a]aresample=48000,aformat=channel_layouts=stereo" + "".join("," + x for x in dry_graph(c)) + "[dry0]"]
    fc += deess_graph(c, "[dry0]", "[dry1]")
    rv = c.get("reverb") or {}
    cur = "[dry1]"
    if rv.get("on") and has_ir:
        wet = rv.get("mix", 15) / 100.0
        fc += [f"{cur}asplit=2[rvd][rvs]",
               f"[rvs]highpass=f={rv.get('low_cut_hz', 250)}:p=2,lowpass=f={rv.get('tone_hz', 8000)}[rvin]",
               "[1:a]aresample=48000[irs]",
               "[rvin][irs]afir=dry=1:wet=1:gtype=none[rvw]",
               f"[rvd][rvw]amix=inputs=2:weights=1 {wet:.3f}:normalize=0[mixd]"]
        cur = "[mixd]"
    lm = c.get("limiter") or {}
    if lm.get("on"):
        fc.append(f"{cur}alimiter=limit={db2lin(lm.get('ceiling_db', -1)):.4f}:attack=5:release=60:level=disabled[out]")
    else:
        fc.append(f"{cur}anull[out]")
    return ";".join(fc)


def process(src, out, name="one-box", loudness=None):
    """Run the chain on an audio (or video) file and write a 48 kHz WAV (or any format ffmpeg infers from out)."""
    c = chain(name)
    work = tempfile.mkdtemp(prefix="vchain-")
    try:
        inputs = ["-i", src]
        rv = c.get("reverb") or {}
        has_ir = bool(rv.get("on"))
        if has_ir:
            ir = write_ir(os.path.join(work, "ir.wav"), decay=rv.get("decay_s", 1.6),
                          predelay_ms=rv.get("predelay_ms", 18), tone_hz=rv.get("tone_hz", 8000))
            inputs += ["-i", ir]
        graph = build(c, has_ir)
        tmp = os.path.join(work, "chain.wav")
        cmd = ["ffmpeg", "-y", "-v", "error"] + inputs + ["-filter_complex", graph, "-map", "[out]", "-vn",
                                                           "-c:a", "pcm_s24le", "-ar", "48000", tmp]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if loudness is not None:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-af",
                            f"loudnorm=I={loudness}:TP=-1:LRA=9", "-ar", "48000", out], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        else:
            if out.lower().endswith(".wav"):
                shutil.copyfile(tmp, out)
            else:
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, out], check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv):
    if "--list" in argv:
        print(json.dumps({k: chain(k) for k in CHAINS}, indent=2))
        return 0
    args = [a for a in argv if not a.startswith("--")]
    if len(args) < 2:
        print(__doc__)
        return 2
    name = argv[argv.index("--chain") + 1] if "--chain" in argv else "one-box"
    loud = float(argv[argv.index("--loudness") + 1]) if "--loudness" in argv else None
    if name in args:
        args.remove(name)
    if loud is not None and str(argv[argv.index("--loudness") + 1]) in args:
        args.remove(str(argv[argv.index("--loudness") + 1]))
    process(args[0], args[1], name, loud)
    print(json.dumps({"ok": True, "chain": name}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
