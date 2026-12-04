"""Apply the DTLN-aec model to speech and the digital speaker signal locally."""
from pathlib import Path

import numpy as np
from ai_edge_litert.interpreter import Interpreter
from live_mic import HOP
from voice_detail import VoiceDetail

MODELS = Path(__file__).resolve().parent / 'models'
FRAME = 512
STEP = 128  # One 8 ms hop at the model's 16 kHz rate.
assert HOP == 3 * STEP

# Anti-aliasing and interpolation filters for 48 kHz <-> 16 kHz.
TAPS = 97
grid = np.arange(TAPS) - (TAPS - 1) // 2
cutoff = 7350 / 48000
windowed = 2 * cutoff * np.sinc(2 * cutoff * grid) * np.kaiser(TAPS, 7)
FIR = (windowed / windowed.sum()).astype(np.float32)


class BandConverter:
    def __init__(self):
        self.history = np.zeros(TAPS - 1, np.float32)

    def filter(self, samples):
        joined = np.concatenate((self.history, samples))
        self.history = joined[-(TAPS - 1):]
        return np.convolve(joined, FIR, 'valid')


class Stage:
    def __init__(self, path):
        self.model = Interpreter(model_path=str(path), num_threads=1)
        self.model.allocate_tensors()
        inputs = self.model.get_input_details()
        self.inputs = [tensor['index'] for tensor in inputs]
        self.outputs = [tensor['index'] for tensor in self.model.get_output_details()]
        self.state = np.zeros(inputs[1]['shape'], np.float32)

    def process(self, mic, speaker):
        for index, data in zip(self.inputs, (mic.reshape(1, 1, -1), self.state,
                                             speaker.reshape(1, 1, -1))):
            self.model.set_tensor(index, data)
        self.model.invoke()
        self.state = self.model.get_tensor(self.outputs[1])
        return self.model.get_tensor(self.outputs[0]).ravel()


class VoiceEcho:
    def __init__(self):
        self.spectral = Stage(MODELS / 'aec_1.tflite')
        self.temporal = Stage(MODELS / 'aec_2.tflite')
        self.mic_band = BandConverter()
        self.ref_band = BandConverter()
        self.out_band = BandConverter()
        self.mic_window = np.zeros(FRAME, np.float32)
        self.ref_window = np.zeros(FRAME, np.float32)
        self.overlap = np.zeros(FRAME, np.float32)
        self.upsampled = np.zeros(HOP, np.float32)
        # Match the network's three-hop overlap and the two FIR group delays.
        self.dry_tail = np.zeros(3 * HOP + TAPS - 1, np.float32)
        self.detail = VoiceDetail(len(self.dry_tail))
        self.mix = 0.
        self.tail = 0

    def process(self, residual, reference, dry):
        # We still read the independent L/R reference for linear cancellation.
        # DTLN's second input is the mono playback signal.
        self.detail.push(residual, reference)
        speaker = np.mean(reference, axis=1, dtype=np.float32)
        for window, converter, source in ((self.mic_window, self.mic_band, residual),
                                          (self.ref_window, self.ref_band, speaker)):
            window[:-STEP] = window[STEP:]
            window[-STEP:] = converter.filter(source)[::3]

        delayed = np.concatenate((self.dry_tail, dry))
        self.dry_tail = delayed[HOP:]
        base = delayed[:HOP]
        if np.max(np.abs(reference)) > 2e-5:
            self.tail = 72  # Let the model follow the decaying room echo.
        else:
            self.tail = max(0, self.tail - 1)
        self.detail.strength = self.mix
        if not self.tail and self.mix == 0:
            return base

        spectrum = np.fft.rfft(self.mic_window).astype(np.complex64)
        render_mag = np.abs(np.fft.rfft(self.ref_window)).astype(np.float32)
        mask = self.spectral.process(np.abs(spectrum), render_mag)
        estimate = np.fft.irfft(spectrum * mask, n=FRAME).astype(np.float32)
        decoded = self.temporal.process(estimate, self.ref_window)
        self.overlap[:-STEP] = self.overlap[STEP:]
        self.overlap[-STEP:] = 0.
        self.overlap += decoded
        self.upsampled[::3] = 3 * self.overlap[:STEP]
        wet = self.out_band.filter(self.upsampled)

        target = float(self.tail > 0)
        end = float(np.clip(target, self.mix - .2, self.mix + .2))
        if self.mix == end:
            return wet
        blend = np.linspace(self.mix, end, HOP)
        self.mix = end
        if end == 0:
            self.spectral.state.fill(0)
            self.temporal.state.fill(0)
            self.overlap.fill(0)
            self.out_band.history.fill(0)
        return base + (wet - base) * blend
