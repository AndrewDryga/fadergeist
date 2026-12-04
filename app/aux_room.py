"""Use a second mic as a decay detector. Only gain is applied to the RØDE."""
from collections import deque
import numpy as np
from live_mic import HOP, RATE


class LagTracker:
    """Both waveforms arrive on the same Core Audio timeline, before alignment."""
    def __init__(self):
        self.r = np.zeros(8192)
        self.c = np.zeros(8192)
        self.cursor = 0
        self.count = 0
        self.window = np.hanning(len(self.r))
        f = np.fft.rfftfreq(len(self.r), 1 / 8000)
        self.band = (f >= 380) & (f <= 3150)
        self.candidates = deque(maxlen=2)
        self.delay = None
        self.age = 0

    def clear(self):
        self.candidates.clear()
        self.delay = None
        self.count = 0
        self.cursor = 0

    def observe(self, r, c):
        n = len(r)
        self.r[self.cursor:self.cursor+n] = r
        self.c[self.cursor:self.cursor+n] = c
        self.cursor = (self.cursor + n) % len(self.r)
        self.count += n
        self.age += n
        if self.age > 6*8000:
            self.delay = None
        if self.count < len(self.r) or self.cursor % 2048:
            return
        a = np.roll(self.r, -self.cursor) * self.window
        b = np.roll(self.c, -self.cursor) * self.window
        x, y = np.fft.rfft(a), np.fft.rfft(b)
        power = min(np.sum(abs(s[self.band])**2) for s in (x,y))
        if power < .0000018 * len(a)**2:
            return
        z = y * x.conj()
        corr = abs(np.fft.irfft(self.band*z / np.maximum(abs(z), max(1e-12, .0004*np.max(abs(z)))))[:1921])
        k = int(np.argmax(corr))
        if corr[k] < max(.0065, 6.5*np.median(corr)):
            self.candidates.clear()
            self.delay = None
            return
        candidate = k / 8000
        if self.delay is not None and abs(candidate-self.delay) > .003:
            self.delay = None
        self.candidates.append(candidate)
        if len(self.candidates) == 2 and np.ptp(self.candidates) <= .0025:
            self.delay = float(np.mean(self.candidates))
            self.age = 0


class RoomTailGuide:
    def __init__(self, rode, camera):
        self.rode, self.camera = rode, camera
        self.tracker = LagTracker()
        self.gain = 1.
        self.peaks = np.zeros(2)
        self.previous = 0.
        self.hold = 0
        self.frames = np.zeros((128, 2))
        self.win = np.hanning(128)
        self.blocked = False

    def bypass(self, voice):
        if self.gain == 1.:
            return voice
        out = voice * np.linspace(self.gain, 1., len(voice))
        self.gain = 1.
        return out

    def process(self, voice, source, times, processing_delay, playback):
        if playback:
            if not self.blocked:
                self.tracker.clear()
                self.peaks.fill(0)
                self.frames.fill(0)
            self.blocked = True
            # Return exactly the existing playback-cancelled signal.
            self.gain = 1.
            return voice
        self.blocked = False
        t = times[::6] + 2.5 / RATE
        c = self.camera.read(t)
        if c is None or np.max(np.abs(c)) < 1e-7:
            self.tracker.clear()
            return self.bypass(voice)
        previous_lag = self.tracker.delay
        self.tracker.observe(source.reshape(-1,6).mean(axis=1), c)
        lag = self.tracker.delay
        if lag is None:
            return self.bypass(voice)
        if previous_lag is None:
            self.frames.fill(0.)
            self.peaks.fill(0.)
            self.previous = 0.
            self.hold = 4
        # Compare acoustic envelopes on samples already available. The camera
        # is allowed to confirm a decay late, never to hold back the voice.
        source_time = t - processing_delay
        earlier = max(.008, lag - .121)
        now = self.rode.read(source_time)
        cam = self.camera.read(source_time - earlier + lag)
        if now is None or cam is None:
            return self.bypass(voice)
        self.frames[:64] = self.frames[64:]
        self.frames[64:,0], self.frames[64:,1] = now, cam
        spec = np.fft.rfft(self.frames*self.win[:,None], axis=0)
        power = np.sum(abs(spec[5:60])**2,axis=0)
        # A RØDE onset (including a quiet word after a loud one) releases the
        # attenuation immediately. The camera can veto it, never generate it.
        if power[0] > 2.2 * max(1e-8,self.previous):
            self.hold = 4
        self.previous = float(power[0])
        self.peaks = np.maximum(power, .963*self.peaks)
        falling = np.min(10*np.log10((self.peaks+1e-12)/(power+1e-12)))
        # Require a real preceding foreground sound on both capture devices.
        recent = np.clip((10*np.log10(max(1e-12,np.min(self.peaks))/.025)-2.)/8.,0.,1.)
        cut = min(4., 4.*np.clip((falling-6.)/12.,0.,1.) * recent)
        if self.hold:
            cut = 0.
            self.hold -= 1
        target = 10**(-cut/20)
        start = self.gain
        if target > start:
            # Release over half a millisecond, without a gain discontinuity.
            self.gain = target
            gain = np.full(len(voice), target)
            gain[:24] = np.linspace(start, target, 24)
            return voice * gain
        self.gain = .4 * start + .6 * target
        if self.gain > .999999 and target == 1.:
            self.gain = 1.
        if start == self.gain == 1.:
            return voice
        return voice * np.linspace(start, self.gain, len(voice))
