"""Local stereo acoustic echo cancellation for the RØDE microphone."""
import ctypes as ct
from collections import deque
import logging
from pathlib import Path
import numpy as np

from live_mic import RATE, HOP
from dsp import Canceller

log = logging.getLogger('Fadergeist')
native = ct.CDLL(None)
native.deskEchoStart.argtypes = [ct.c_char_p]
native.deskEchoStart.restype = ct.c_int
native.deskEchoStop.argtypes = []
native.deskEchoStop.restype = None
native.deskEchoRead.argtypes = [ct.c_double, ct.c_double, ct.c_uint,
                               np.ctypeslib.ndpointer(dtype=np.float32,flags='C_CONTIGUOUS')]
native.deskEchoRead.restype = ct.c_int

class EchoPath:
    def __init__(self, initial_delay, name):
        self.filter = Canceller()
        self.delay = initial_delay
        self.name = name
        self.raw = np.zeros(8192)
        self.ref = np.zeros_like(self.raw)
        self.window = np.hanning(len(self.raw))
        freq = np.fft.rfftfreq(len(self.raw),1/16000)
        self.band = (freq>350)&(freq<6500)
        self.lags = np.arange(-480, 3200)
        self.pos = 0
        self.observations = deque(maxlen=3)
        self.reference = np.zeros((HOP,2),np.float32)
        self.tail = 0
        self.wet = 0.

    def update_delay(self, mic, reference):
        n = HOP//3
        end = self.pos+n
        self.raw[self.pos:end] = mic[::3]
        self.ref[self.pos:end] = reference[::3].mean(axis=1)
        self.pos = end % len(self.raw)
        if self.pos or np.mean(self.ref**2)<1e-7 or np.mean(self.raw**2)<1e-9:
            return
        cross = np.fft.rfft(self.raw*self.window)*np.fft.rfft(self.ref*self.window).conj()
        weighted = cross/np.maximum(abs(cross),max(1e-14,.0005*np.max(abs(cross))))
        corr = abs(np.fft.irfft(weighted*self.band)[self.lags])
        k = np.argmax(corr)
        if corr[k] < max(.001, 7*np.median(corr)):
            return
        self.observations.append(self.lags[k]/16000)
        if len(self.observations)<3 or np.ptp(self.observations)>.002:
            return
        # Keep an 8 ms causal margin for changes in the direct path.
        target = float(np.median(self.observations))-.008
        if abs(target-self.delay)>.003:
            self.delay=target
            self.filter.reset()
            log.info('Calibrated %s speaker delay to %.1f ms',self.name,target*1000)

    def process(self, mic, stamp, step, undelayed):
        self.update_delay(mic, undelayed)
        found = native.deskEchoRead(stamp-self.delay,step,HOP,self.reference)
        if found and np.max(abs(self.reference))>2e-5:
            self.tail = 42  # include the decaying room response after playback stops
        else:
            self.tail = max(0,self.tail-1)
        target = float(self.tail>0)
        if not target and self.wet==0:
            return mic
        result = self.filter.block(mic,self.reference)
        end = float(np.clip(target,self.wet-.2,self.wet+.2))
        blend = np.linspace(self.wet,end,HOP)
        self.wet = end
        return mic+(result-mic)*blend


class SpeakerEcho:
    def __init__(self, speakers):
        self.speakers = speakers
        self.active=False
        self.announced=False
        self.common=np.zeros((HOP,2),np.float32)
        self.path=None
        self.neural=None

    def __enter__(self):
        status=native.deskEchoStart(self.speakers.encode('utf-8'))
        if status:
            log.warning('Speaker reference unavailable (%s); continuing with microphone processing',status)
            return self
        self.active=True
        try:
            # Core Audio tap timing measured on this speaker and microphone.
            self.path = EchoPath(-.003, 'microphone')
        except Exception:
            self.__exit__(None,None,None)
            raise
        try:
            from voice_echo import VoiceEcho
            self.neural = VoiceEcho()
            log.info('Reference-conditioned voice filter ready')
        except Exception:
            log.exception('Cannot initialize the voice filter; using linear echo cancellation')
        log.info('Speaker reference opened for %s', self.speakers)
        return self

    def __exit__(self,*_):
        if self.active:
            native.deskEchoStop()
            if self.path is not None:
                self.path.filter.close()
                self.path = None
            self.active=False

    @property
    def input_delay(self):
        return len(self.neural.dry_tail) / RATE if self.neural is not None else 0.

    @property
    def playback_active(self):
        # If we cannot see the playback signal, keep the RØDE path by itself.
        if not self.active or self.path is None:
            return True
        return self.path.tail > 0 or self.path.wet > 0 or (
            self.neural is not None and (self.neural.tail > 0 or self.neural.mix > 0))

    @property
    def detail(self):
        return self.neural.detail if self.neural is not None else None

    def process(self, samples, stamp):
        if not self.active:
            return samples
        native.deskEchoRead(stamp, 1 / RATE, HOP, self.common)
        if not self.announced and np.max(abs(self.common)) > .0001:
            log.info('Speaker playback reference confirmed')
            self.announced = True
        linear = self.path.process(samples, stamp, 1 / RATE, self.common)
        if self.neural is not None:
            try:
                return self.neural.process(linear, self.common, samples)
            except Exception:
                self.neural = None
                log.exception('Voice filter stopped; continuing with linear echo cancellation')
        return linear
