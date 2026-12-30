<h1 align="center">DumbConvert</h1>

<p align="center">
  Film negatives in, pictures out.<br>
  A quick converter for camera scans, before you catalogue them in your favourite program.
</p>

<p align="center">
  <a href="https://github.com/at0dd/dumbconvert/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/at0dd/dumbconvert?label=release&color=2ee6ff"></a>
  <img alt="Status: beta" src="https://img.shields.io/badge/status-beta-orange">
  <img alt="macOS, Apple Silicon" src="https://img.shields.io/badge/macOS-Apple%20Silicon-000000?logo=apple&logoColor=white">
  <img alt="Python 3.14" src="https://img.shields.io/badge/python-3.14-3776AB?logo=python&logoColor=white">
  <a href="https://github.com/marcinz606/NegPy"><img alt="Engine: NegPy" src="https://img.shields.io/badge/engine-NegPy-8a2be2"></a>
  <a href="LICENSE"><img alt="Licence: GPLv3" src="https://img.shields.io/badge/licence-GPLv3-blue"></a>
</p>

<p align="center">
  <a href="https://github.com/at0dd/dumbconvert/releases/latest"><b>macOS</b></a>
</p>

> This is a fork of [jiijii0/dumbconvert](https://github.com/jiijii0/dumbconvert), the original DumbConvert. It builds for macOS only.

![DumbConvert](docs/screenshot.png)

## Why it's nice

- **Drop and go.** Drop a roll, pick its film, get good colour straight away.
- **Film-true colour.** Each stock gets the colours it takes on photo paper, worked out from its data sheet.
- **Decluttered.** Six faders, like a lab scanner. The rest stays folded away.
- **Nothing to save.** Your rolls, edits and undo steps are kept as you go, and are there at the next start. No projects, no sidecar files.
- **Rolls match.** A roll is measured as one, so its frames share the same colour.
- **Keyboard first.** Everything has a key, and every key can be changed.
- **Film data in the file.** Stock, camera, lens, date and place go into the EXIF.
- **Any format.** JPEG, HEIC, TIFF, PNG, AVIF, JPEG XL, WebP, or DNG for your raw editor.
- **Dust, your way.** Click a speck, or draw around an area and let it find the dust and scratches.
- **Contact sheets.** A whole roll on one sheet, film edges included.
- **Private.** Your scans are never changed and never uploaded.

Made for negatives scanned with a digital camera over a white light, colour or B&W.

## Install

1. Download the zip from the [macOS release](https://github.com/at0dd/dumbconvert/releases/latest) and unzip it.
2. Move **DumbConvert** to Applications.

### First launch

The app is not signed by Apple, so macOS blocks it once.

1. Open DumbConvert. macOS says it cannot be opened. Click **Done**.
2. Go to **System Settings › Privacy & Security**, scroll down, click **Open Anyway**.
3. Click **Open Anyway** again and confirm.

On macOS 14 or older: right-click the app, choose **Open**, then **Open**.

Still blocked? Run this once in Terminal:

```sh
xattr -dr com.apple.quarantine /Applications/DumbConvert.app
```

## Run from source

Needs [uv](https://docs.astral.sh/uv/) and Rust (`brew install uv rust`). uv downloads
Python 3.14 itself, so the Python that ships with macOS (3.9, too old for this project) is
never involved.

```sh
git clone https://github.com/at0dd/dumbconvert.git
cd dumbconvert
uv venv --python 3.14
uv pip install -r requirements.txt
uv pip install ./vendor/negpy/negpy_core
uv pip install --no-deps -e ./vendor/negpy
./run.command
```

`./packaging/build.sh` builds the app and its zip into `dist/` (first: `uv pip install -r requirements-dev.txt`).

Want to help? See [CONTRIBUTING.md](CONTRIBUTING.md): how to run the tests, and what makes a pull
request easy to merge.

## More

Every key, how it works and why the defaults are what they are: [docs/details.md](docs/details.md).

The place search sends the text you type to [Photon](https://photon.komoot.io), a free
OpenStreetMap search. Nothing else leaves your computer.

## Thanks

To [jiijii0](https://github.com/jiijii0/dumbconvert), who made DumbConvert.

To [NegPy](https://github.com/marcinz606/NegPy), by marcinz606 and its contributors. The conversion
engine is theirs; DumbConvert builds on it and tunes it for this app.

GPLv3, like NegPy. See [LICENSE](LICENSE).
