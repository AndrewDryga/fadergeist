# Fadergeist

Fadergeist turns a desk microphone into a cleaner call mic for macOS. Keep your mic under the monitor and your music on the speakers. The person on the other end gets your voice with less speaker bleed, fan noise, and room echo.

<p align="center"><img src="docs/fadergeist.webp" alt="A headphone-wearing ghost riding a fader on a mixing desk" width="460"></p>

Choose **BlackHole 16ch** as the microphone in your call app. Fadergeist wakes when an app reads that input and releases the physical mics about two seconds after the last reader closes. The background service refreshes its audio host after wake, audio-device changes, or stalled streams so a reconnected USB hub can recover automatically. When you undock, the service waits for the configured voice mic and BlackHole with the audio streams closed. Reconnecting makes the mic available again, and an open call resumes automatically. Audio processing runs on your Mac. The service keeps operational logs and never writes recordings.

## Hear the difference

Each clip plays the raw RØDE first and switches to Fadergeist halfway through. Both inputs captured the same moment. The quiet voice samples are matched in loudness, and each input keeps that gain across all four clips.

| Play a comparison | Fadergeist starts | Length |
| --- | ---: | ---: |
| [Voice with quiet speakers](https://cdn.jsdelivr.net/gh/AndrewDryga/fadergeist@e9c38a7c756cf666522dfdf75c41b4ada9a8b154/docs/demo/voice.mp3) | 0:06 | 12 s |
| [Room noise between sentences](https://cdn.jsdelivr.net/gh/AndrewDryga/fadergeist@e9c38a7c756cf666522dfdf75c41b4ada9a8b154/docs/demo/room-noise.mp3) | 0:05 | 10 s |
| [Music through the speakers](https://cdn.jsdelivr.net/gh/AndrewDryga/fadergeist@e9c38a7c756cf666522dfdf75c41b4ada9a8b154/docs/demo/music.mp3) | 0:05 | 10 s |
| [Voice over the same music](https://cdn.jsdelivr.net/gh/AndrewDryga/fadergeist@e9c38a7c756cf666522dfdf75c41b4ada9a8b154/docs/demo/voice-over-music.mp3) | 0:07 | 14 s |

On this take, the room noise drops **10 dB** and the music-only passage drops **51 dB** in average level (RMS). Both quiet halves contain the actual microphone output.

The music excerpt is “Local Forecast – Elevator” by Kevin MacLeod, played through the speakers, captured by the mic, and processed for the comparison. [Original track](https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1300012) · [CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/)

## Install

You’ll need an **Apple Silicon Mac running macOS 15 or later**, a mic that can open at 48 kHz, and the speakers you normally use. One mic is enough. A second mic, such as a webcam above the display, is optional.

1. Install the Xcode Command Line Tools with `xcode-select --install` if needed. Once that finishes, install [Homebrew](https://brew.sh/) if you don’t have it.
2. Install Python and the virtual audio driver. Restart your Mac after installing BlackHole for the first time. [BlackHole installation notes](https://formulae.brew.sh/cask/blackhole-16ch)

   ```sh
   brew install python@3.14
   brew install --cask blackhole-16ch
   ```

3. Clone the repo and run the installer from Terminal in your normal login account.

   ```sh
   git clone https://github.com/AndrewDryga/fadergeist.git
   cd fadergeist
   ./tools/install
   ```

4. Pick your **voice microphone** and the **physical speaker output** that plays your calls and music. Start with the optional room guide set to **Off**. The installer builds and signs the app locally, installs it in `~/Applications`, and registers a background service for your login.

### Make your first call

In **Google Meet → Settings → Audio**, set **Microphone** to **BlackHole 16ch** and **Speakers** to the physical output you selected during setup. The same routing works in apps with separate input and output selectors. To use it as the default for other apps, choose **BlackHole 16ch** under **System Settings → Sound → Input**. Keep the physical output selected under **Output**.

Open the call’s microphone test and allow Fadergeist’s **Microphone** and **System Audio Recording** prompts. Speak a sentence and check the input meter. To hear it yourself, open **QuickTime Player → File → New Audio Recording**, choose **BlackHole 16ch** in the recording options, and leave the monitoring volume down. Record the same sentence first in quiet, then over music, with a short pause after each. Stop recording before you play it back through the speakers.

## What changes in the sound?

| At your desk | What Fadergeist does |
| --- | --- |
| Speakers quiet | Reduces steady fan and appliance noise, softens the room sound at the ends of words, and adds a gentle lift around 150 Hz. |
| Music or call audio playing | Reads the digital signal going to your selected speakers and uses it to cancel their sound in the mic. Suppression gets stronger in speech pauses. |
| Second mic enabled | Uses the timing of reflections at a second position to guide small cuts to the primary mic. Your primary mic supplies the entire voice signal. |

The included acoustic profiles were tuned with a **RØDE VideoMic NTG below the monitor**, **Audioengine 2+ speakers**, and a **Razer Kiyo Pro Ultra** as the optional guide. You can select other devices. The speaker delay adapts during playback, while the bundled noise and frequency profiles stay fixed. Loud music can make speech sound thinner, and music from a separate phone or radio has no digital reference to cancel.

## Change devices or troubleshoot

Run these from the cloned repository. Saved changes take effect the next time the virtual microphone opens.

```sh
./tools/configure          # Choose a mic, speakers, or optional room guide
./tools/configure --list   # List devices visible to Core Audio
./tools/configure --check  # Check saved choices, sample rates, and the virtual driver
```

| Symptom | What to check |
| --- | --- |
| BlackHole is missing | Install the **16ch** driver, restart the Mac, then reopen the call app. |
| The input meter stays flat | Confirm the call input is BlackHole and the primary mic is plugged in. Check **System Settings → Privacy & Security → Microphone** for Fadergeist. |
| Others hear your speakers | The configured speaker output must match the one actually playing audio. Check Fadergeist under **Privacy & Security → Screen & System Audio Recording**. Play something and look for `Speaker playback reference confirmed` in the log. |
| Your voice sounds hollow or overprocessed | Compare with the optional guide set to **Off**. In the call app, try switching its own noise suppression off and repeat the same sentence. |
| The mic indicator stays on after a call | Close any input meter, recorder, browser tab, or Sound settings window still reading BlackHole. |

For a live view, run `tail -f "$HOME/Library/Logs/Fadergeist/service.log"`. The service reports when the mic opens, when speaker playback reaches the canceller, and when the last reader closes. Startup errors go to `startup.log` in the same folder. After reconnecting a device, you can restart the service with `launchctl kickstart -k "gui/$(id -u)/local.deskmic.ondemand"`.

## Update or uninstall

To update, run `git pull --ff-only` and `./tools/install` from the checkout between calls. The installer reuses your device choices. The launch agent keeps its original Desk Mic identifier so upgrading an earlier installation replaces its service.

To uninstall, select your physical mic in your call app and in macOS Sound settings if you changed the default, then run the following. Device preferences and logs are kept in your user Library. BlackHole and Homebrew Python are shared dependencies and can be used by other apps.

```sh
launchctl bootout "gui/$(id -u)/local.deskmic.ondemand"
rm -f "$HOME/Library/LaunchAgents/local.deskmic.ondemand.plist"
rm -rf "$HOME/Applications/Fadergeist.app"
```

## Development

`native/` contains the Core Audio speaker tap, BlackHole client detection, and embedded Python launcher. `app/` contains the 48 kHz processing path. The original microphone signal and the stereo playback reference go through SpeexDSP and DTLN-aec. Silero voice detection helps the final stage decide how far to attenuate playback between words.

These checks build the app and exercise both quiet and playback processing with generated tones. They run without opening audio devices. [macOS build status](https://github.com/AndrewDryga/fadergeist/actions/workflows/build.yml)

```sh
python3 -m unittest discover -s tests
./tools/build
build/Fadergeist.app/Contents/MacOS/Fadergeist --self-test
```

Hardware reports are welcome. Include your macOS version, mic, speaker output, call app, and whether you heard the issue in quiet, over playback, or both. A few relevant service log lines help reproduce a problem. [Open an issue](https://github.com/AndrewDryga/fadergeist/issues)

## License and credits

Fadergeist’s original code is available under the [MIT License](LICENSE). Bundled components and model weights retain their upstream licenses.

- **Echo cancellation** uses [SpeexDSP](https://www.speex.org/) and Nils L. Westhausen’s [DTLN-aec](https://github.com/breizhn/DTLN-aec/tree/9d24e128b4f409db18227b8babb343016625921f). [SpeexDSP notice](app/SpeexDSP-LICENSE.txt) · [DTLN-aec license](app/models/LICENSE)
- **Voice detection** uses [Silero VAD](https://github.com/snakers4/silero-vad) and weights derived from the [whisper.cpp conversion](https://huggingface.co/ggml-org/whisper-vad). [Silero license](app/models/Silero-LICENSE.txt) · [whisper.cpp license](app/models/whisper-cpp-LICENSE.txt)
- **Virtual audio routing** uses the separately installed [BlackHole driver](https://github.com/ExistentialAudio/BlackHole).
