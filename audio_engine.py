from pathlib import Path
import subprocess
import numpy as np
import soundfile as sf

tool = Path(__file__).with_name('ffmpeg.exe')


def ffmpeg(args, data=None):
    cmd = [str(tool) if tool.exists() else 'ffmpeg', '-v', 'error', '-nostdin', *args,
           '-f', 'f32le', 'pipe:1']
    result = subprocess.run(cmd, input=data, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors='replace')[-600:])
    return np.frombuffer(result.stdout, '<f4')


def read(path):
    try:
        x, rate = sf.read(path, dtype='float32', always_2d=True)
    except sf.LibsndfileError:
        x, rate = None, None
    if x is None or x.shape[1] > 2 or rate not in (44100, 48000):
        rate = 48000
        x = ffmpeg(['-protocol_whitelist', 'file,pipe', '-i', str(path), '-vn',
                    '-ar', str(rate), '-ac', '2']).reshape(-1, 2)
    if not len(x) or not np.isfinite(x).all():
        raise ValueError('有効な音声データがありません。')
    return x, rate


def demo():
    rate = 48000
    t = np.arange(rate*8) / rate
    x = np.zeros_like(t)
    for i, note in enumerate([0, 3, 7, 10, 7, 3, 5, 0, 0, 7, 12, 10, 7, 5, 3, 0]):
        s = t[:21600]
        phase = 2*np.pi*165*2**(note/12)*s + .14*np.sin(32*s)
        y = sum(np.sin(k*phase)/k for k in range(1, 13))
        x[i*24000:i*24000+len(s)] = .29*y*np.minimum(s*50, 1)*np.exp(-6*s)*np.minimum((.45-s)*40, 1)
    return x.astype('f')[:, None], rate


def feminine_voice(x, rate, pitch, formant, amount):
    # A single transposition moves harmonics and resonances together.
    # Move only the spectral envelope for the remaining formant adjustment.
    y = shift(x, rate, pitch, pitch)
    strength = amount / 100
    ratio = 2**((formant + 4*strength - pitch)/12)
    size = 2048
    hop = size//2
    window = np.sin(np.pi*np.arange(size)/size).astype('f')
    hz = np.fft.rfftfreq(size, 1/rate)
    source = np.minimum(np.arange(len(hz))/ratio, len(hz)-1)
    left = source.astype(int)
    right = np.minimum(left+1, len(hz)-1)
    frac = (source-left).astype('f')
    # Smooth over individual harmonics and avoid shifting sibilants.
    smooth = np.exp(-.5*(2*np.pi*150*np.fft.fftfreq(size, rate/size))**2).astype('f')
    weight = np.clip((6500-hz)/2000, 0, 1)*np.clip((hz-120)/250, 0, 1)
    db = -4/(1+(hz/260)**2) + 2.5*np.exp(-.5*((hz-3200)/1400)**2)
    db += 1.5*hz**2/(hz**2+7000**2)
    tone = (10**(strength*db/20)).astype('f')
    weight = weight.astype('f')
    padded = np.pad(y, ((hop, size), (0, 0)))
    result = np.zeros_like(padded)
    for i in range(0, len(y)+hop, hop):
        frame = padded[i:i+size] * window[:, None]
        spec = np.fft.rfft(frame, axis=0)
        # Share gains between channels to preserve the stereo image.
        mag = np.abs(spec).mean(axis=1)
        env = np.fft.rfft(np.fft.irfft(mag)*smooth).real
        env = np.maximum(env, env.max()*.01 + 1e-8)
        target = env[left]*(1-frac) + env[right]*frac
        gain = tone * np.clip(target/env, .4, 2.5)**weight
        result[i:i+size] += np.fft.irfft(spec*gain[:, None], axis=0)*window[:, None]
    result = result[hop:hop+len(y)]
    peak = np.max(np.abs(result))
    if peak > .98:
        result *= .98 / peak
    return result


def shift(x, rate, pitch, formant):
    # First transpose the entire spectrum, then retune with a fixed envelope.
    filters = []
    # Above an octave, preserving the original envelope can suppress the
    # shifted fundamental. Shape the voice first, then transpose it.
    high = pitch if pitch > 12 and formant != pitch else 0
    for steps, mode in [(formant, 'shifted'), (pitch-high-formant, 'preserved'), (high, 'shifted')]:
        # Extreme ratios in one pass can truncate Rubber Band's output.
        while steps:
            part = max(-12, min(12, steps))
            filters.append(f'rubberband=pitch={2**(part/12)}:formant={mode}:channels=together')
            steps -= part
    if not filters:
        return x
    channels = x.shape[1]
    pad = rate if len(filters)>1 else rate//4
    raw = np.pad(x, ((pad, pad), (0, 0))).tobytes()
    out = ffmpeg(['-f', 'f32le', '-ar', str(rate), '-ac', str(channels),
                  '-i', 'pipe:0', '-af', ','.join(filters)], raw).reshape(-1, channels)
    if len(out) < pad+len(x):
        raise ValueError('ピッチ変換に失敗しました。')
    return out[pad:pad+len(x)].copy()


def room(x, rate):
    # Overlap-add convolution with a repeatable, decaying room response.
    size = 65536
    block = size//2
    h = np.random.default_rng(42).normal(size=(block, x.shape[1])).astype('f')
    h *= np.exp(-np.arange(block)[:, None]*9/rate)
    h[:int(.023*rate)] = 0
    h /= np.linalg.norm(h, axis=0)
    spec = np.fft.rfft(h, size, axis=0)
    y = np.zeros_like(x)
    for i in range(0, len(x), block):
        segment = np.fft.rfft(x[i:i+block], size, axis=0)
        dest = y[i:i+size]
        dest += np.fft.irfft(segment*spec, axis=0)[:len(dest)]
    return y


def render(x, rate, settings):
    pitch, formant, robot, echo, delay, reverb, gain, feminine = settings
    if feminine:
        y = feminine_voice(x, rate, pitch, formant, feminine)
    else:
        y = shift(x, rate, pitch, formant)
    if robot:
        carrier = np.sin(np.arange(len(y))*2*np.pi*82/rate).astype('f')
        y = y*((1-robot/100)+carrier[:, None]*robot/75)
    if echo:
        z = y.copy()
        for k in range(1, 6):
            d = round(rate*delay*k/1000)
            if d >= len(y):
                break
            z[d:] += y[:-d]*(echo/100)*.54**(k-1)
        y = z
    if reverb:
        y = y + room(y, rate)*(reverb/100)
    if gain:
        y = y * (10**(gain/20))
    if not np.isfinite(y).all():
        raise ValueError('音声処理に失敗しました。')
    return np.ascontiguousarray(np.clip(y, -1, 1), dtype='float32')


def render_parts(x, rate, marks, effects):
    result = np.empty_like(x)
    for a, b, (settings, disabled) in zip((0, *marks), (*marks, len(x)), effects, strict=True):
        result[a:b] = x[a:b] if disabled else render(x[a:b], rate, settings)
    return result


def save(path, x, rate):
    fmt = path.suffix[1:].upper()
    with path.open('xb') as f:
        try:
            sf.write(f, x, rate, format=fmt, subtype='PCM_24' if fmt != 'MP3' else None)
        except Exception:
            f.close()
            path.unlink()
            raise


def export(path, x, rate, marks):
    if marks is None:
        save(path, x, rate)
        return path
    folder = path.with_suffix('')
    folder.mkdir()
    for i, (a, b) in enumerate(zip((0, *marks), (*marks, len(x))), 1):
        save(folder / f'{path.stem}_{i:03}{path.suffix}', x[a:b], rate)
    return folder
