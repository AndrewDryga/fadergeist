"""Exercise the packaged speech pipeline using generated tones, entirely offline."""
from contextlib import closing

from live_mic import HOP, RATE, RoomFilter
from combined_mic import DeskNoiseFilter
from speaker_echo import native
from dsp import Canceller
from voice_echo import VoiceEcho
from voice_finish import VoiceFinish
import numpy as np


def main():
    # An idle tap must yield silence even if its destination previously held samples.
    idle = np.ones((HOP, 2), np.float32)
    if native.deskEchoRead(0., 1 / RATE, HOP, idle) or np.any(idle):
        raise RuntimeError("Unexpected audio in the idle speaker reference.")
    room = RoomFilter()
    noise = DeskNoiseFilter(RATE)
    neural = VoiceEcho()
    peaks = []
    with closing(Canceller()) as linear, closing(VoiceFinish()) as finish:
        for i in range(120):
            t = (i * HOP + np.arange(HOP)) / RATE
            voice = .035 * np.sin(2 * np.pi * 210 * t)
            speaker = .025 * np.sin(2 * np.pi * 670 * t) if i >= 60 else np.zeros(HOP)
            reference = np.column_stack((speaker, speaker)).astype(np.float32)
            mic = voice + .2 * speaker
            residual = linear.block(mic, reference)
            clean = neural.process(residual, reference, mic)
            filtered = room.process(clean, detail=neural.detail)
            output = finish.process(noise.process(filtered), i >= 60, mic, reference)
            if output.shape != (HOP,) or not np.all(np.isfinite(output)):
                raise RuntimeError(f"Invalid audio at block {i}.")
            peaks.append(np.max(np.abs(output)))
    if not all(0 < max(segment) <= 1 for segment in (peaks[:60], peaks[60:])):
        raise RuntimeError("Unexpected output level.")
    print("Passed offline audio check (quiet and playback).")


if __name__ == "__main__":
    main()
