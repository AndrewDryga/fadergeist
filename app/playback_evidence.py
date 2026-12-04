"""Measure room-mic energy that the stereo speaker signal cannot explain."""
from pathlib import Path

import numpy as np

from live_mic import HOP, RATE, SIZE


class PlaybackEvidence:
    def __init__(self):
        with np.load(Path(__file__).with_name('models') / 'speaker-room-bands.npz') as profile:
            self.floor = profile['floor']
            self.transfer = profile['transfer']
        self.window = np.hanning(SIZE)
        edges = np.geomspace(120, 7800, 36)
        self.bands = np.searchsorted(edges, np.fft.rfftfreq(SIZE, 1 / RATE))
        self.delay = np.zeros(3 * HOP)
        self.history = np.zeros((3, SIZE))
        self.decay = np.zeros_like(self.floor)

    def process(self, mic, stereo):
        # The Core Audio tap trails the speaker DAC. Delay the mic 24 ms to
        # compare the same sound, retaining the roughly 5 ms acoustic path.
        delayed = self.delay[:HOP].copy()
        self.delay[:-HOP] = self.delay[HOP:]
        self.delay[-HOP:] = mic
        self.history[:, :-HOP] = self.history[:, HOP:]
        self.history[0, -HOP:] = delayed
        self.history[1:, -HOP:] = stereo.T
        power = np.abs(np.fft.rfft(self.history * self.window)) ** 2
        measured = np.bincount(self.bands, weights=power[0], minlength=len(self.floor))
        render = np.bincount(self.bands, weights=(power[1] + power[2]) * .5,
                             minlength=len(self.floor))
        self.decay = np.maximum(render, .88 * self.decay)
        predicted = self.decay * self.transfer + self.floor
        excess = np.maximum(0., np.sqrt(measured[3:-3]) - 1.35 * np.sqrt(predicted[3:-3]))
        return float(10 * np.log10(excess @ excess / SIZE**2 + 1e-15))
