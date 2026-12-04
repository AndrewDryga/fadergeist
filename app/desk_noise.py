"""Suppress the steady desk noise measured with the under-screen RØDE."""
from pathlib import Path

import numpy as np


class DeskNoiseFilter:
    window_size = 2048
    step = 512
    smoothing = np.array([.15, .2, .30, .2, .15])

    def __init__(self, rate):
        self.profile = np.load(Path(__file__).with_name('desk_noise_profile.npy'),
                               allow_pickle=False)
        bins = np.fft.rfftfreq(self.window_size, 1 / rate)
        # During speech the floor is gentle. In a pause we can attenuate
        # stationary appliance bands further without colouring the next word.
        edges = [0, 100, 160, 400, 750, 2000, 24000]
        speech_cut = np.interp(bins, edges, [3, 5, 7, 7, 4, 2, 2])
        pause_cut = np.interp(bins, edges, [10, 15, 17, 18, 16, 13, 8])
        self.speech_floor = 10 ** (-speech_cut / 10)
        self.pause_floor = 10 ** (-pause_cut / 10)
        self.voice_bins = (bins >= 350) & (bins <= 4500)
        self.speech_noise = max(1e-12, np.sum(self.profile[self.voice_bins]))
        self.voice_activity = 0.
        self.power = self.profile.copy()
        self.gain = np.ones_like(self.power)
        self.window = np.sqrt(np.hanning(self.window_size + 1)[:-1])
        self.history = np.zeros(self.window_size)
        self.overlap = np.zeros(self.window_size)
        self.input_queue = np.empty(0)
        self.output_queue = np.zeros(self.step)
        self._filter_frame(np.zeros(self.step))

    def _filter_frame(self, samples):
        self.history[:-self.step] = self.history[self.step:]
        self.history[-self.step:] = samples
        spectrum = np.fft.rfft(self.history * self.window)
        power = np.convolve(abs(spectrum) ** 2, self.smoothing, mode='same')
        self.power = .35 * self.power + .65 * power
        ratio = np.sum(power[self.voice_bins]) / self.speech_noise
        activity = float(np.clip((ratio - 2.) / 5., 0., 1.))
        self.voice_activity = max(activity, .89 * self.voice_activity)
        floor = self.pause_floor + self.voice_activity * (self.speech_floor - self.pause_floor)
        subtraction = 2.4 - .6 * self.voice_activity
        remaining = 1 - subtraction * self.profile / np.maximum(self.power, 1e-15)
        target = np.sqrt(np.maximum(floor, remaining))
        blend = np.where(target > self.gain, .15, .57)
        self.gain = blend * self.gain + (1 - blend) * target
        # The squared windows sum to two with this four-way overlap.
        self.overlap += .5 * self.window * np.fft.irfft(spectrum * self.gain)
        result = self.overlap[:self.step].copy()
        self.overlap[:-self.step] = self.overlap[self.step:]
        self.overlap[-self.step:] = 0.
        return result

    def process(self, samples):
        # Bridge the sound device's 384-sample callbacks to the preview's 512-sample hop.
        self.input_queue = np.concatenate((self.input_queue, samples))
        while len(self.input_queue) >= self.step:
            frame = self._filter_frame(self.input_queue[:self.step])
            self.output_queue = np.concatenate((self.output_queue, frame))
            self.input_queue = self.input_queue[self.step:]
        result = self.output_queue[:len(samples)]
        self.output_queue = self.output_queue[len(samples):]
        # Restore the measured 0.14 dB speech difference, as in the comparison.
        return np.clip(result * 10 ** (.14 / 20), -.97, .97)
