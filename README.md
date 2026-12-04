# Desk Mic

Desk Mic turns an under-monitor RØDE VideoMic NTG into an on-demand call microphone for macOS. Select **BlackHole 16ch** as the microphone in Google Meet or another call app. Keep **Audioengine 2+** selected as the speaker output.

The RØDE supplies the voice. An optional Razer Kiyo Pro Ultra microphone helps identify fading room reflections above the screen. With quiet speakers, Desk Mic softens those reflections and adds a small bass lift around 150 Hz. During speaker playback, it uses the stereo output signal to cancel what the RØDE picks up. Speech during loud music can sound less natural than speech in a quiet room.

All audio processing runs locally at 48 kHz. The login agent opens the devices when another app reads BlackHole and releases them after a two-second idle period.

## Build

Version 1.8 targets Apple Silicon with macOS 15 or later, Xcode Command Line Tools, and Homebrew Python 3.14 at `/opt/homebrew`. Install BlackHole 16ch for live use. The device names and acoustic profiles in this version match the desk described above.

```sh
brew install python@3.14
brew install --cask blackhole-16ch
./tools/build
```

The build produces `build/Desk Mic.app` and `build/local.deskmic.ondemand.plist`. It compiles the Core Audio host and SpeexDSP, bundles the pinned Python wheels and model weights, and signs the app locally. The generated launch agent contains the current user's paths. Building has no effect on the running microphone.

## First installation

From the repository root, install the app and load its per-user launch agent.

```sh
mkdir -p "$HOME/Applications" "$HOME/Library/LaunchAgents" \
  "$HOME/Library/Application Support/Desk Mic" "$HOME/Library/Logs/Desk Mic"
ditto "build/Desk Mic.app" "$HOME/Applications/Desk Mic.app"
cp build/local.deskmic.ondemand.plist "$HOME/Library/LaunchAgents/"
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.deskmic.ondemand.plist"
```

Select **BlackHole 16ch** as the call input and allow Desk Mic's microphone and system-audio prompts. The service log is at `~/Library/Logs/Desk Mic/service.log`. Run `./tools/choose-mic-mode.command` to switch the webcam guide on or off for the next call.

## Source and calibration

- `native/` contains the embedded Python launcher, the BlackHole input-client detector, and the Core Audio speaker tap.
- `app/` contains the signal processing and the on-demand service. `desk_noise_profile.npy` stores measured room-noise power. `models/speaker-room-bands.npz` stores the measured noise floor and speaker-to-microphone response by frequency band.
- `app/models/` includes the DTLN-aec 256-unit model pair and Silero VAD 6.2 weights. The speech detector uses the NumPy implementation in `app/speech_detector.py`. Upstream notices accompany the models. [DTLN-aec](https://github.com/breizhn/DTLN-aec/tree/9d24e128b4f409db18227b8babb343016625921f) · [Silero VAD](https://github.com/snakers4/silero-vad) · [whisper.cpp Silero conversion](https://huggingface.co/ggml-org/whisper-vad)
- `macos/` holds the app metadata and login-agent settings. `tools/build` verifies the SpeexDSP source archive and Python wheel hashes during the build. [SpeexDSP](https://www.speex.org/downloads/) · [BlackHole](https://github.com/ExistentialAudio/BlackHole)

## License

Desk Mic's original code is available under the [MIT License](LICENSE). Bundled third-party code and models retain their respective licenses.
