"""Restore microphone detail only where the speech estimate supports it."""
import numpy as np
from live_mic import HOP, RATE, SIZE


class VoiceDetail:
    def __init__(self, delay):
        # The RØDE residual and stereo render reference must arrive on the
        # same timeline as the neural output and the room filter's FFT window.
        self.history = np.zeros((SIZE + delay, 3), np.float32)
        self.strength = 0.
        freq = np.fft.rfftfreq(SIZE, 1 / RATE)
        edges = np.geomspace(80., RATE / 2, 41)
        self.groups = np.minimum(np.searchsorted(edges, freq), len(edges) - 1)
        self.count = len(edges)
        self.centres = edges / np.sqrt(edges[1] / edges[0])
        self.freq = freq
        self.voice_bins = (freq >= 900) & (freq <= 6400)
        self.treble = np.clip((freq - 5700) / 2100, 0, 1)
        # Measured loss of presence in the user's reading during overlap.
        self.presence = .13 * np.interp(freq, [0, 650, 1500, 3000, 5500, RATE/2],
                                       [0, 0, 1, 1, 0, 0])

    def push(self, mic, ref):
        self.history[:-HOP] = self.history[HOP:]
        self.history[-HOP:, 0] = mic
        self.history[-HOP:, 1:] = ref

    def bands(self, p):
        return np.bincount(self.groups, weights=p, minlength=self.count)

    def restore(self, wet, window):
        if self.strength == 0:
            return wet
        spec = np.fft.rfft(self.history[:SIZE] * window[:, None], axis=0)
        mic = spec[:, 0]
        lin_power = abs(mic) ** 2
        wet_power = abs(wet) ** 2
        voice_power = np.sum(wet_power[self.voice_bins])
        confidence = np.sqrt(voice_power / (np.sum(lin_power[self.voice_bins]) + 1e-9))
        level = np.sqrt(voice_power) / SIZE
        activity = self.strength * np.clip((confidence - .22) / .38, 0, 1) * np.clip((level - .00065) / .0018, 0, 1)
        if activity == 0:
            return wet * (1 - .09 * self.strength)

        mic_bands = self.bands(lin_power)
        ratio = np.sqrt(self.bands(wet_power) / (mic_bands + 1e-12))
        speech = np.clip((np.interp(self.freq, self.centres, ratio) - .28) / .56, 0, 1)
        # Beyond the model bandwidth, check both digital speaker channels
        # before passing the real upper harmonics and consonants.
        render = self.bands(np.mean(abs(spec[:, 1:]) ** 2, axis=1))
        safe = np.clip((mic_bands / (render + 1e-15) - .008) / .045, 0, 1)
        safe = np.interp(self.freq, self.centres, safe)
        weight = activity * (.65 * speech * (1 - self.treble) + safe * self.treble)
        # Retain a little extra attenuation in bins that still follow playback.
        guard = 1 - .09 * self.strength * (1 - activity * speech) * (1 - safe)
        return (wet + weight * (mic - wet)) * guard * (1 + activity * self.presence)
