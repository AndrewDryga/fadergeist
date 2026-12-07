"""Send the primary voice channel to BlackHole on the Core Audio capture timeline."""
from collections import deque
from contextlib import ExitStack
import fcntl
import logging
import sys

from live_mic import HOP, RATE, SIZE, RoomFilter
from devices import LEGACY, SUPPORT, SINK, device_index, read_settings
from aux_room import RoomTailGuide
from desk_noise import DeskNoiseFilter
from speaker_echo import SpeakerEcho
from recovery import StreamHealth
import numpy as np
import sounddevice as sd

# Match the speech level of the previous virtual input on the saved reading.
VOICE_GAIN = 10 ** (2 / 20)
# Give the independent USB input and speaker reference time to arrive.
BUFFER_TIME = .075
TAPS = np.arange(-7, 9)
fractions = np.arange(256)[:, None] / 256
kernel = np.sinc(TAPS - fractions) * np.sinc((TAPS - fractions) / 8)
SINC = kernel / kernel.sum(axis=1, keepdims=True)
class TimedInput:
    """Each immutable block starts at the ADC time of its first sample."""
    def __init__(self, rate, health=None):
        self.health = health
        self.rate = rate
        self.blocks = deque(maxlen=32)

    def capture(self, data, frames, timing, status):
        if self.health is not None:
            self.health.touch('microphone')
        self.blocks.append((timing.inputBufferAdcTime, data[:, 0].copy()))

    def read(self, times):
        # Copy references before NumPy releases the GIL in an input callback.
        blocks = self.blocks.copy()
        if not blocks:
            return None
        starts = np.fromiter((t for t, _ in blocks), dtype=float)
        block_size = len(blocks[0][1])
        which = np.searchsorted(starts, times, side='right') - 1
        if which[0] < 0:
            return None
        local = (times - starts[which]) * self.rate
        # Adjacent Core Audio timestamps can jump by a few samples.
        # Bridge sub-millisecond jitter without discarding a complete voice block.
        if np.any(local > block_size + self.rate * .0002):
            return None
        index = which * block_size + np.minimum(local, block_size)
        base = np.floor(index).astype(int)
        if base[0] < 7 or base[-1] + 8 >= block_size * len(blocks):
            return None
        samples = np.concatenate([data for _, data in blocks])
        coeff = SINC[np.minimum(((index - base) * 256).astype(int), 255)]
        return np.sum(samples[base[:, None] + TAPS] * coeff, axis=1)

def run(keep_running=lambda: True, on_start=lambda: None):
    config = read_settings()
    if config is None:
        raise ValueError('Select your microphone and speakers with ./tools/configure.')
    lock_dir = LEGACY if LEGACY.is_dir() else SUPPORT
    with (lock_dir / 'mic.lock').open('a') as lock:
        return run_session(lock, config, keep_running, on_start)


def run_session(lock, config, keep_running, on_start):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('A desk mic launcher is running. Stop it with Control-C before switching.')
        return
    devices = sd.query_devices()
    health = StreamHealth()
    primary = TimedInput(RATE, health)
    camera = TimedInput(16000)
    guide = None
    room = RoomFilter()
    noise = DeskNoiseFilter(RATE)
    offsets = np.arange(HOP) / RATE

    finish = None

    def render(out, frames, timing, status):
        nonlocal guide, finish
        health.touch('output')
        times = timing.outputBufferDacTime - BUFFER_TIME + offsets
        samples = primary.read(times)
        if samples is None:
            out.fill(0)
            return
        health.touch('aligned audio')
        source = samples
        samples = echo.process(source, times[0])
        voice = room.process(samples, detail=echo.detail, input_gain=VOICE_GAIN)
        result = noise.process(voice)
        if guide is not None:
            try:
                if camera_stream.active:
                    latency = (SIZE + noise.window_size) / RATE + echo.input_delay
                    result = guide.process(result, source, times, latency, echo.playback_active)
            except Exception:
                guide = None
                logging.getLogger('Fadergeist').exception('Webcam guide stopped; continuing with the main microphone')
        if finish is not None:
            try:
                result = finish.process(result, echo.active and echo.playback_active, source, echo.common)
            except Exception:
                finish = None
                logging.getLogger('Fadergeist').exception('Voice finishing stopped; using the previous voice path')
        out[:] = result[:, None]

    with ExitStack() as stack:
        mic = stack.enter_context(sd.InputStream(device=device_index(devices, config['microphone'], 'input'), samplerate=RATE,
            channels=1, latency='low', blocksize=HOP, callback=primary.capture))
        echo = stack.enter_context(SpeakerEcho(config['speakers']))
        try:
            from voice_finish import VoiceFinish
            finish = VoiceFinish()
            stack.callback(finish.close)
            logging.getLogger('Fadergeist').info('Quiet-voice reflection control, voice EQ and playback pause suppression ready')
        except Exception:
            logging.getLogger('Fadergeist').exception('Cannot initialize voice finishing; using the previous voice path')
        sink = stack.enter_context(sd.OutputStream(device=device_index(devices, SINK, 'output'), samplerate=RATE,
            channels=2, latency='low', blocksize=HOP, callback=render))
        print(f"Using {config['microphone']}. Choose {SINK} as your microphone.", flush=True)
        on_start()
        if config.get('guide'):
            try:
                camera_stream = stack.enter_context(sd.InputStream(device=device_index(devices, config['guide'], 'input'),
                    samplerate=16000, channels=1, latency='low', blocksize=128, callback=camera.capture))
                guide = RoomTailGuide(primary, camera)
                logging.getLogger('Fadergeist').info('Webcam room-tail detector ready')
            except (ValueError, sd.PortAudioError) as exc:
                logging.getLogger('Fadergeist').info('Webcam guide unavailable; using the main microphone: %s', exc)
        while mic.active and sink.active:
            health.check()
            if not keep_running():
                return True
            sd.sleep(250)
        raise RuntimeError('An audio device stopped.')

if __name__ == '__main__':
    try:
        run()
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        sys.exit(f'Audio stopped: {exc}')
