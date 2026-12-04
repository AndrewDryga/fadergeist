"""Choose the Core Audio devices used by each new microphone session."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile

SINK = "BlackHole 16ch"
SUPPORT = Path.home() / "Library/Application Support/Fadergeist"
SETTINGS = SUPPORT / "devices.json"
LEGACY = SUPPORT.with_name("Desk Mic")


def read_settings(path=SETTINGS):
    try:
        config = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    if not isinstance(config, dict) or not all(
        isinstance(config.get(key), str) and config[key] for key in ("microphone", "speakers")
    ) or (config.get("guide") is not None and not isinstance(config["guide"], str)):
        raise ValueError(f"Invalid device settings in {path}")
    return config


def save_settings(config, path=SETTINGS):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        stage = Path(file.name)
        try:
            json.dump(config, file, indent=2, ensure_ascii=False)
            file.write("\n")
            file.flush()
            os.replace(stage, path)
        finally:
            stage.unlink(missing_ok=True)


def options(devices, direction):
    return [d["name"] for d in devices if d[f"max_{direction}_channels"] > 0
            and "blackhole" not in d["name"].lower()
            and d["name"] not in ("Fadergeist speaker reference", "Desk Mic speaker reference")]


def device_index(devices, name, direction):
    matches = [d["index"] for d in devices if d["name"] == name and d[f"max_{direction}_channels"] > 0]
    if len(matches) != 1:
        issue = "disconnected" if not matches else "ambiguous"
        raise ValueError(f"{name!r} is {issue} as an {direction} device. Run ./tools/configure.")
    return matches[0]


def choose(title, names, default=None, optional=False):
    entries = ([None] if optional else []) + list(dict.fromkeys(names))
    if not entries:
        raise ValueError(f"No devices available for {title.lower()}. Connect one and try again.")
    print(f"\n{title}")
    for i, name in enumerate(entries, 1):
        print(f"  {i}. {name or 'Off'}")
    index = entries.index(default) + 1 if default in entries else None
    while True:
        answer = input(f"Choice [{index}]: " if index else "Choice: ").strip()
        if not answer and index:
            return entries[index - 1]
        if answer.isdecimal() and 1 <= int(answer) <= len(entries):
            return entries[int(answer) - 1]
        print(f"Enter a number from 1 to {len(entries)}.")


def check_speaker(name):
    available = ctypes.CDLL(None).deskSpeakerAvailable
    available.argtypes = [ctypes.c_char_p]
    available.restype = ctypes.c_int
    if not available(name.encode("utf-8")):
        raise ValueError(f"Core Audio cannot find the selected speaker output {name!r}.")


def check_devices(config, devices, sd):
    sink = device_index(devices, SINK, "output")
    sd.check_output_settings(device=sink, samplerate=48000, channels=2)
    for key, direction in (("microphone", "input"), ("speakers", "output"), ("guide", "input")):
        name = config.get(key)
        if key == "guide" and name is None:
            continue
        if name not in options(devices, direction):
            raise ValueError(f"Unavailable {key}: {name!r}. Run ./tools/configure.")
        idx = device_index(devices, name, direction)
        if direction == "input":
            sd.check_input_settings(device=idx, samplerate=16000 if key == "guide" else 48000, channels=1)
    check_speaker(config["speakers"])
    if config.get("guide") == config["microphone"]:
        raise ValueError("The room guide must be a different microphone.")


def main():
    parser = argparse.ArgumentParser(prog="tools/configure", description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--list", action="store_true", help="list connected audio devices")
    group.add_argument("--check", action="store_true", help="check saved devices without opening a stream")
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent / "audio_packages"))
    import sounddevice as sd

    devices = sd.query_devices()
    if args.list:
        print(devices)
        return
    try:
        config = read_settings()
    except ValueError as exc:
        if args.check:
            raise
        print(f"Replacing unreadable device settings: {exc}")
        config = None
    if args.check:
        if config is None:
            raise ValueError("No devices selected yet. Run ./tools/configure.")
        check_devices(config, devices, sd)
        print(f"Microphone: {config['microphone']}\nSpeakers: {config['speakers']}\n"
              f"Room guide: {config.get('guide') or 'Off'}\nVirtual microphone: {SINK} (48 kHz)")
        return

    device_index(devices, SINK, "output")
    prior = config or {}
    mics = options(devices, "input")
    speakers = options(devices, "output")
    default_input, default_output = sd.default.device
    def preferred(key, familiar, names, default_id):
        for name in (prior.get(key), familiar, devices[default_id]["name"] if default_id >= 0 else None):
            if name in names:
                return name
        return None

    mic = choose("Voice microphone (aim this at your mouth)", mics,
                 preferred("microphone", "RØDE VideoMic NTG", mics, default_input))
    output = choose("Speakers (select the output you actually listen through)", speakers,
                    preferred("speakers", "Audioengine 2+", speakers, default_output))
    guides = [name for name in mics if name != mic]
    # Keep the original desk's guide preference when migrating an existing installation.
    guide_default = prior.get("guide")
    if config is None and LEGACY.is_dir() and not (LEGACY / "rode-only").exists():
        guide_default = "Razer Kiyo Pro Ultra"
    guide = choose("Optional second microphone for room reflections", guides,
                   guide_default if guide_default in guides else None, optional=True)
    config = {"microphone": mic, "speakers": output, "guide": guide}
    check_devices(config, devices, sd)
    save_settings(config)
    print(f"\nSaved device choices to {SETTINGS}. They apply the next time the mic opens.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Device selection canceled.")
    except Exception as exc:
        sys.exit(f"Device setup: {exc}")
