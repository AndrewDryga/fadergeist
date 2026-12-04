"""48 kHz RØDE microphone processing for BlackHole on this Mac."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'audio_packages'))
import numpy as np

RATE, SIZE, HOP = 48000, 1536, 384
class RoomFilter:
    def __init__(self):
        # A 32 ms window, advanced 8 ms at a time.
        self.window = np.hanning(SIZE + 1)[:-1] ** 0.5
        frequencies = np.fft.rfftfreq(SIZE, 1 / RATE)
        erb = 21.4 * np.log10(1 + .00437 * frequencies)
        centres = np.linspace(0, erb[-1], 38)
        weights = np.maximum(0, 1 - abs(erb[:, None] - centres) / centres[1])
        self.weights = weights / weights.sum(axis=1, keepdims=True)
        self.frame = np.zeros(SIZE)
        self.output = np.zeros(SIZE)
        self.history = np.zeros(38)
        self.power_delay = np.zeros((6, 38))
        self.slot = 0
        self.prev_power = np.zeros(38)
        self.gain = np.ones(38)
        self.decay = np.exp(-np.log(1e6) * HOP / (RATE * 1.12))
        self.peak_gain = 1.
        self.pending = np.zeros(HOP)
        self.pending_cap = 1.

    def process(self, chunk, detail=None, input_gain=1.):
        self.frame[:-HOP] = self.frame[HOP:]
        self.frame[-HOP:] = chunk
        spec = np.fft.rfft(self.frame * self.window)
        if detail is not None:
            spec = detail.restore(spec, self.window)
        spec *= input_gain
        power = (abs(spec) ** 2) @ self.weights
        self.history *= self.decay
        self.history += (1 - self.decay) * self.power_delay[self.slot]
        self.power_delay[self.slot] = power
        self.slot = (self.slot + 1) % len(self.power_delay)
        fraction = .19 * self.history / ((self.prev_power + power) * .5 + 1e-13)
        self.prev_power = power
        target = np.maximum(.32, np.sqrt(np.maximum(0, 1 - fraction)))
        smoothing = np.where(target > self.gain, .2, .5)
        self.gain = smoothing * self.gain + (1 - smoothing) * target
        self.output += np.fft.irfft(spec * (self.weights @ self.gain), n=SIZE) * self.window * .5
        speech = self.output[:HOP] * (10 ** (14.37 / 20))
        self.output[:-HOP] = self.output[HOP:]
        self.output[-HOP:] = 0.
        # One block of look-ahead keeps louder syllables and claps within headroom.
        cap = min(1., .84 / max(1e-9, np.max(abs(speech))))
        end_gain = min(cap, self.pending_cap, 1 - (1-self.peak_gain)*np.exp(-HOP/(RATE*.075)))
        limited = self.pending * np.linspace(min(self.peak_gain,self.pending_cap), end_gain, HOP)
        self.pending, self.pending_cap, self.peak_gain = speech, cap, end_gain
        return limited

def run():
    import fcntl
    import sounddevice as sd
    # Closing the process releases this lock, including after interruption.
    lock = Path(__file__).with_name('.live.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('The processed mic is already running.')
        return
    from devices import SINK, device_index, read_settings
    config = read_settings()
    if config is None:
        raise ValueError('Select a microphone with ./tools/configure.')
    devices = sd.query_devices()
    device = (device_index(devices, config['microphone'], 'input'), device_index(devices, SINK, 'output'))
    processor = RoomFilter()
    def callback(indata, outdata, frames, timing, status):
        result = processor.process(indata[:, 0])
        outdata[:, 0] = result
        outdata[:, 1] = result
    with sd.Stream(device=device, samplerate=RATE, channels=(1,2), blocksize=HOP,
                   latency='low', callback=callback) as stream:
        print('Processed microphone is running. Choose BlackHole 16ch as the microphone in your call app.')
        print('Press Control-C to stop.', flush=True)
        while stream.active:
            sd.sleep(250)
if __name__ == '__main__':
    try:
        run()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        print(f'Audio stopped: {error}', file=sys.stderr)
        sys.exit(1)
