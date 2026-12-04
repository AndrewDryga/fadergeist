"""Streaming Silero 6.2 speech probability for the post-cancellation RØDE."""
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


def sigmoid(value):
    return 1 / (1 + np.exp(-np.clip(value, -45, 45)))


class SpeechDetector:
    def __init__(self):
        path = Path(__file__).with_name('models') / 'silero-6.2.npz'
        with np.load(path, allow_pickle=False) as model:
            weights = {name: model[name].astype(np.float32) for name in model.files}
        self.basis = weights['stft.forward_basis_buffer'][:, 0]
        self.encoder = []
        for i, stride in enumerate((1, 2, 2, 1)):
            layer = 'encoder.' + str(i) + '.reparam_conv.'
            w = weights[layer + 'weight']
            self.encoder.append((w.reshape(len(w), -1), weights[layer + 'bias'][:, None], stride))
        self.input_weights = weights['decoder.rnn.weight_ih']
        self.recurrent_weights = weights['decoder.rnn.weight_hh']
        self.bias = weights['decoder.rnn.bias_ih'] + weights['decoder.rnn.bias_hh']
        self.output_weights = weights['decoder.decoder.2.weight']
        self.output_bias = weights['decoder.decoder.2.bias']
        self.hidden = np.zeros(128, np.float32)
        self.cell = np.zeros_like(self.hidden)
        grid = np.arange(33) - 16
        taps = np.sinc(.25 * grid) * np.hamming(33)
        self.fir = taps / taps.sum()
        self.history = np.zeros(32)
        self.frame = np.zeros(512, np.float32)
        self.filled = 0
        self.score = 0.

    def reset(self):
        self.hidden.fill(0)
        self.cell.fill(0)
        self.filled = 0
        self.score = 0.
        self.history.fill(0)

    def estimate(self, frame):
        windows = sliding_window_view(np.pad(frame, 64, mode='reflect'), 256)[::128]
        transformed = self.basis @ np.ascontiguousarray(windows.T)
        x = np.hypot(transformed[:129], transformed[129:])
        for kernel, bias, stride in self.encoder:
            padded = np.pad(x, ((0, 0), (1, 1)))
            windows = sliding_window_view(padded, 3, axis=1)[:, ::stride, :]
            columns = np.ascontiguousarray(windows.transpose(0, 2, 1)).reshape(kernel.shape[1], -1)
            x = np.maximum(kernel @ columns + bias, 0)
        gates = self.input_weights @ x[:, 0] + self.recurrent_weights @ self.hidden + self.bias
        inp, forget, update, out = np.split(gates, 4)
        self.cell = sigmoid(forget) * self.cell + sigmoid(inp) * np.tanh(update)
        self.hidden = sigmoid(out) * np.tanh(self.cell)
        return float(sigmoid(self.output_weights @ np.maximum(self.hidden, 0) + self.output_bias))

    def process(self, block):
        # Four 8 ms callbacks supply one 512-sample 16 kHz decision.
        joined = np.concatenate((self.history, block))
        self.history = joined[-len(self.history):].copy()
        part = np.convolve(joined, self.fir, 'valid')[::3]
        self.frame[self.filled:self.filled + len(part)] = part
        self.filled += len(part)
        if self.filled == len(self.frame):
            self.score = self.estimate(self.frame)
            self.filled = 0
        return self.score
