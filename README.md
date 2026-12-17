# ToneCut 波形消しゴム（Windows x64 / macOS 14以降）

Windowsでは [GitHub Releases](https://github.com/acabbbccc-commits/pitch_shifter/releases/latest) から `ToneCut-Eraser.exe` をダウンロードして起動します。Macではビルド後の ToneCut-Eraser.app を開きます。Mac版は Apple Silicon（arm64）と Intel（x86_64）で別々に作成します。

| 操作 | Windows | Mac |
| --- | --- | --- |
| 開く | Ctrl+O | ⌘O |
| 元に戻す | Ctrl+Z | ⌘Z |
| やり直す | Ctrl+Shift+Z / Ctrl+Y | ⇧⌘Z / ⌘Y |
| 再生・一時停止 | Space | Space |
| 分割点を追加 | S | S |

1. 「音声を開く」またはドラッグ＆ドロップで読み込みます。
2. 波形をクリックして再生位置を指定します。Space で再生・一時停止、ホイールで拡大・縮小できます。
3. 左ボタンを押したまま不要な部分を左右になぞります。赤く表示された部分がボタンを離すと削除され、前後がつながります。ドラッグ中に Esc で取り消せます。音声全体は削除できません。
4. 「元に戻す」「やり直す」ボタンか上記のキーで編集を取り消し・復元できます。「先頭」から再生すると全体を確認できます。
5. WAV / FLAC / MP3 を選び「音声を書き出す」で保存先を指定します。録音.wav の場合は 録音_parts フォルダーに 録音_parts_001.wav ができます。元のファイルは変更しません。
6. 複数ファイルに分けたい場合だけ、S で再生位置に分割点を追加し「分割出力」を使います。「分割点を解除」で最寄りの分割点を取り除けます。

## 操作履歴

波形の削除、分割点の追加・解除、再生位置の移動、再生・一時停止・停止、区間の選択・試聴、拡大・縮小、スクロール、出力形式の変更、音声の読み込み・切り替えを元に戻せます。再生中の状態に戻すと音が出ます。消しゴムやスクロールバーのドラッグは、ボタンを離すまでが1操作です。

履歴は最大60操作で、音声データのメモリ使用量に応じて古い履歴から削除します。元に戻した後に新しい操作をすると、やり直し履歴は消えます。アプリを終了すると履歴は消えます。書き出したファイルは元に戻しても削除されません。

## 開発とビルド

音声はメモリ上で編集します。44.1 / 48 kHz のモノラル・ステレオ以外や直接読めない形式は同梱の FFmpeg で 48 kHz ステレオに変換して読み込みます。

### Windows

Python 3.12 と PATH 上の ffmpeg.exe を使用します。

~~~powershell
python -m pip install --target .deps -r requirements.txt
$env:PYTHONPATH = "$PWD\.deps"
python -m unittest -v
.\build.ps1
~~~

### Mac

初めて作成する方は [Mac版アプリの作成手順](README-macOS.md) を参照してください。Pythonの準備から、完成したアプリをFinderで開くところまで説明しています。

macOS 14以降で、対象CPU向けの Python 3.12 を用意します。ビルド用ZIPを展開した場合は、ターミナルで展開先の ToneCut フォルダーに移動します。以下の操作で仮想環境を作り、Mac用の FFmpeg と依存ライブラリをインストールします。

~~~bash
python3.12 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
QT_QPA_PLATFORM=offscreen python3 -m unittest -v
bash build-macos.sh
~~~

開発中は仮想環境で `python3 main.py` でも起動できます。ビルド時には署名の整合性とアプリの起動、波形描画、音声変換、FLAC書き出しを確認し、次の場所にアプリと配布用ZIPを作成します。

- Apple Silicon 用は `release/macos-arm64/ToneCut-Eraser.app`
- Intel 用は `release/macos-x86_64/ToneCut-Eraser.app`

Apple の Developer ID 署名・公証は行っていません。別のMacでダウンロードしたアプリは起動が制限される場合があります。動作確認では実際に音声を再生し、トラックパッドでの拡大・縮小、消しゴム、⌘Z、書き出したファイルの再生も確認してください。

GitHubを利用する場合は、リポジトリの Actions から「Build ToneCut for macOS」を手動実行すると、両CPU向けにテストとビルドを行い、成果物にZIPを保存します。
