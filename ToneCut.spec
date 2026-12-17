import sys
from pathlib import Path
from shutil import copy2, which

mac = sys.platform == 'darwin'
if mac:
    from imageio_ffmpeg import get_ffmpeg_exe
    ffmpeg = copy2(get_ffmpeg_exe(), Path(workpath) / 'ffmpeg')
else:
    ffmpeg = which('ffmpeg.exe')
    if not ffmpeg:
        raise SystemExit('ffmpeg.exe is missing from PATH')

a = Analysis(
    ['main.py'],
    binaries=[(str(ffmpeg), '.')],
    excludes=['tkinter', 'scipy', 'matplotlib', 'torch', 'imageio_ffmpeg'],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [] if mac else a.binaries, [] if mac else a.datas, [],
    exclude_binaries=mac,
    name='ToneCut-Eraser',
    console=False,
    upx=False,
    icon=['tone.ico'],
)

if mac:
    dist = COLLECT(exe, a.binaries, a.datas, name='ToneCut-Eraser', upx=False)
    app = BUNDLE(dist, name='ToneCut-Eraser.app', icon='tone.ico',
                 bundle_identifier='local.tonecut.eraser',
                 info_plist={'LSMinimumSystemVersion': '14.0',
                             'CFBundleDevelopmentRegion': 'ja'})
