from pathlib import Path
import sys
import subprocess
import numpy as np
import soundfile as sf


def ffmpeg_path():
    name = 'ffmpeg.exe' if sys.platform == 'win32' else 'ffmpeg'
    bundled = Path(__file__).with_name(name)
    if bundled.is_file() or getattr(sys, 'frozen', False):
        return str(bundled)
    if sys.platform == 'darwin':
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    return name


def ffmpeg(args):
    cmd = [ffmpeg_path(), '-v', 'error', '-nostdin', *args,
           '-f', 'f32le', 'pipe:1']
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
    try:
        result = subprocess.run(cmd, capture_output=True, creationflags=flags)
    except FileNotFoundError as exc:
        raise ValueError('音声の変換に必要な FFmpeg が見つかりません。') from exc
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
    folder = path.with_suffix('')
    folder.mkdir()
    for i, (a, b) in enumerate(zip((0, *marks), (*marks, len(x))), 1):
        save(folder / f'{path.stem}_{i:03}{path.suffix}', x[a:b], rate)
    return folder
