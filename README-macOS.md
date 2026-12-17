# ToneCut の Mac版アプリを作る

この手順では、`ToneCut-Build-Kit.zip` から、ダブルクリックで起動できる **ToneCut-Eraser.app** と、配布用のZIPを作ります。手元のMacで使う場合は手順1〜4を進めてください。Windowsから両CPU向けに作成する場合は、末尾の [GitHub Actionsを使う方法](#github-actionsを使う方法) を参照してください。

## 1. MacとPythonを準備する

- 画面左上の  メニューで「このMacについて」を開き、macOS 14以降であることを確認します。
- 初回はインターネット接続が必要です。FFmpegは依存パッケージと一緒にインストールされます。
- ⌘＋スペースで「ターミナル」を検索して開き、次のコマンドを入力してReturnを押します。

~~~bash
python3.12 --version
~~~

`Python 3.12.x` と表示されたら次へ進みます。`command not found` と表示されたら、[Python公式の配布ページ](https://www.python.org/downloads/release/python-31210/) で「macOS 64-bit universal2 installer」を選び、ダウンロードした `.pkg` を開いてインストールします。ターミナルを開き直し、上のコマンドで確認してください。

## 2. ZIPを展開して作業フォルダーに移動する

Finderで `ToneCut-Build-Kit.zip` をダブルクリックします。「ダウンロード」に `ToneCut` フォルダーができた場合は、次を実行します。

~~~bash
cd "$HOME/Downloads/ToneCut"
ls build-macos.sh requirements.txt ToneCut.spec
~~~

場所やフォルダー名が違う場合は、ターミナルに `cd` と半角スペースを入力し、Finderから展開したフォルダーをターミナルへドラッグしてReturnを押します。上の `ls` で3つのファイル名がすべて表示されることを確認します。

## 3. アプリを作成する

次のブロックをまとめて貼り付けて実行します。途中で失敗すると、後続の処理は実行されません。

~~~bash
python3.12 -m venv .venv &&
source .venv/bin/activate &&
python3 -m pip install -r requirements.txt &&
QT_QPA_PLATFORM=offscreen python3 -m unittest -v &&
bash build-macos.sh &&
open "release/macos-$(python3 -c 'import platform; print(platform.machine())')"
~~~

テスト結果の `OK` に続いてアプリの作成が始まります。ビルドスクリプトは署名の整合性を確認し、画面を表示せずに起動、波形描画、音声変換、FLAC書き出しを試します。成功するとFinderで出力フォルダーが開きます。

| 使用したPythonのCPU | 出力フォルダー | 配布用ZIP |
| --- | --- | --- |
| Apple Silicon（arm64） | `release/macos-arm64/` | `ToneCut-Eraser-macOS-arm64.zip` |
| Intel（x86_64） | `release/macos-x86_64/` | `ToneCut-Eraser-macOS-x86_64.zip` |

1回のビルドで作成されるのは、実行中のPythonと同じCPU向けのアプリです。再ビルドすると同じ出力先のアプリとZIPが更新されます。旧版を残す場合は先に別の場所へコピーしてください。

## 4. 起動して音を確認する

1. Finderで **ToneCut-Eraser.app** を「アプリケーション」にコピーし、ダブルクリックします。拡張子が非表示の場合は「種類」が「アプリケーション」の項目を選びます。
2. ⌘O で音声ファイルを開き、Spaceで再生と一時停止を確認します。
3. 波形の一部をドラッグして削除し、⌘Z で元に戻します。
4. 「音声を書き出す」で保存先を選び、出力された音声を再生して確認します。

別のMacに渡すときは、相手のCPUに合った配布用ZIPを使います。受け取った側でのPythonのインストールは不要です。この手順にはAppleのDeveloper ID署名と公証は含まれないため、ダウンロードしたアプリの起動がmacOSに制限される場合があります。

## うまくいかないとき

| 症状 | 確認すること |
| --- | --- |
| `No such file or directory` が出る | 手順2に戻り、`ls` で3つのファイルが見えるか確認します。 |
| `No matching distribution found` が出る | `sw_vers -productVersion` と `.venv/bin/python3 --version` でmacOS 14以降、Python 3.12か確認します。 |
| Apple SiliconのMacでIntel版ができる | `.venv/bin/python3 -c 'import platform; print(platform.machine())'` で確認します。Rosettaを使わずにターミナルとPythonを起動し、手順3を再実行します。 |
| Finderが開かない | ターミナル末尾のエラーを確認します。原因を直したら手順3を再実行してください。以前のビルドのファイルが残っている場合があります。 |

## GitHub Actionsを使う方法

Macが手元にない場合や、両CPU向けのZIPを一度に作成する場合に使えます。GitHubアカウントと、Actionsを実行できるリポジトリが必要です。

1. 展開した `ToneCut` の**中身**をリポジトリの最上位に置きます。隠しフォルダー内の `.github/workflows/macos.yml` もデフォルトブランチに含めます。ソースを公開したくない場合は非公開リポジトリを使ってください。
2. GitHubの「Actions」→「Build ToneCut for macOS」→「Run workflow」で実行します。
3. 完了後、実行結果の「Artifacts」から Apple Silicon用の `ToneCut-Eraser-macOS-ARM64` または Intel用の `ToneCut-Eraser-macOS-X64` をダウンロードします。
4. ダウンロードしたZIPを展開すると配布用ZIPが入っています。Macでその内側のZIPも展開し、手順4で動作を確認します。
