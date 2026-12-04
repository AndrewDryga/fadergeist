"""Voice EQ, gentle compression, and playback-aware attenuation after echo removal."""
import ctypes as ct
from collections import deque
from math import cos, exp, log10, pi, sin, sqrt

import numpy as np

from live_mic import HOP, RATE
from speech_detector import SpeechDetector
from playback_evidence import PlaybackEvidence

accelerate = ct.CDLL('/System/Library/Frameworks/Accelerate.framework/Accelerate')
array = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
create = accelerate.vDSP_biquad_CreateSetupD
create.argtypes = [array, ct.c_ulong]
create.restype = ct.c_void_p
run = accelerate.vDSP_biquadD
run.argtypes = [ct.c_void_p, array, array, ct.c_long, array, ct.c_long, ct.c_ulong]
run.restype = None
destroy = accelerate.vDSP_biquad_DestroySetupD
destroy.argtypes = [ct.c_void_p]
destroy.restype = None


def section(hz, q, gain=None):
    omega = 2 * pi * hz / RATE
    c, a = cos(omega), sin(omega) / (2 * q)
    if gain is None:
        b0 = (1 + c) / 2
        return np.array([b0, -2 * b0, b0, -2 * c, 1 - a]) / (1 + a)
    scale = 10 ** (gain / 40)
    return np.array([1 + a * scale, -2 * c, 1 - a * scale, -2 * c, 1 - a / scale]) / (1 + a / scale)


class QuietVoice:
    """Apply a small presence-dependent bass lift and soften fading room reflections."""

    def __init__(self):
        # Each filtered-minus-direct signal is zero away from its bell. Mixing
        # that difference back in lets each fading band lose a few dB on its own.
        self.bells = []
        self.state = []
        filters = [(150, 1.05, 1.25), (320, .95, -5.), (700, .95, -5.),
                        (1500, .95, -4.5), (3150, .95, -3.7)]
        try:
            for hz, q, db in filters:
                bell = create(section(hz, q, db), 1)
                if not bell:
                    raise MemoryError('Cannot create the quiet-voice equalizer')
                self.bells.append(bell)
                self.state.append(np.zeros(4))
        except Exception:
            self.close()
            raise
        n = len(self.bells)
        self.delta = np.empty((n, HOP))
        self.scale = np.array([1 / abs(10**(db/20) - 1) for _,_,db in filters])
        self.predelay = np.zeros((5, n))
        self.slot = 0
        self.late = np.zeros(n)
        self.peak = np.zeros(n)
        self.previous_power = np.zeros(n)
        self.mix = np.zeros(n)
        self.ramp = np.linspace(0, 1, HOP)
        self.decay = exp(-HOP/(RATE*.078))
        self.sleeping = True

    def close(self):
        for bell in self.bells:
            destroy(bell)
        self.bells.clear()

    def process(self, samples, playback):
        if playback and self.sleeping:
            return samples
        if self.sleeping:
            for state in self.state:
                state.fill(0.)
            self.predelay.fill(0.)
            self.late.fill(0.)
            self.peak.fill(0.)
            self.previous_power.fill(0.)
            self.sleeping = False

        x = np.ascontiguousarray(samples, dtype=np.float64)
        for bell, state, delta in zip(self.bells, self.state, self.delta):
            run(bell, state, x, 1, delta, 1, HOP)
            delta -= x
        power = np.einsum('ij,ij->i',self.delta,self.delta)/HOP * self.scale**2
        self.late *= self.decay
        self.late += (1-self.decay) * self.predelay[self.slot]
        self.predelay[self.slot] = power
        self.slot = (self.slot + 1) % len(self.predelay)
        self.peak = np.maximum(power, .954*self.peak)
        # Recent loud energy and a falling envelope indicate a reflection.
        # Release the cut promptly when the next consonant or syllable arrives.
        target = np.clip((10*np.log10((self.late+1e-11)/(power+1e-11)) + 1.)/10.,0.,1.)
        recent = np.clip((10*np.log10(self.peak+1e-12)+56.)/11.,0.,1.)
        onset = np.clip((power/(self.previous_power+1e-10)-1.35)/2.5,0.,1.)
        self.previous_power[:] = power
        target *= recent * (1 - onset)
        target[0] = np.clip((10*np.log10(self.peak[0]+1e-12)+46)/15,0,1)
        if playback:
            target.fill(0.)
        prior = self.mix.copy()
        speed = np.where(target < prior, .88, .46)
        self.mix += speed*(target-prior)
        if playback:
            self.mix.fill(0.)
            self.sleeping = True
        y = x + prior @ self.delta + self.ramp*((self.mix-prior) @ self.delta)
        above = np.abs(y) > .87
        y[above] = np.sign(y[above])*(.87 + .05*np.tanh((np.abs(y[above]) - .87)/.05))
        return y


class VoiceFinish:
    def __init__(self):
        coeff = np.concatenate((section(63, 1 / sqrt(2)), section(290, .95, -2.8),
                                section(2650, .72, 2.5), section(8500, .85, 1.1)))
        self.eq = create(coeff, len(coeff) // 5)
        if not self.eq:
            raise MemoryError('Cannot create the voice equalizer')
        self.state = np.zeros(2 * (len(coeff) // 5 + 1))
        self.detector = SpeechDetector()
        self.evidence = PlaybackEvidence()
        self.lookahead = deque(np.zeros(HOP) for _ in range(3))
        self.recent_voice = 0
        self.was_playing = False
        self.hold = 0
        self.gate = 1.
        self.compression = 0.
        self.makeup = 0.
        self.quiet_blocks = 0
        self.onset_window = 0
        self.ramp = np.linspace(0, 1, HOP)
        self.quiet_voice = QuietVoice()

    def close(self):
        self.quiet_voice.close()
        if self.eq:
            destroy(self.eq)
            self.eq = None

    def process(self, samples, playback, source, reference):
        block = self.lookahead.popleft()
        self.lookahead.append(samples.copy())
        if playback:
            if not self.was_playing:
                self.detector.reset()
                self.evidence.history.fill(0)
                self.evidence.delay.fill(0)
                self.evidence.decay.fill(0)
            prob = self.detector.process(samples)
            near = self.evidence.process(source, reference)
            # The raw mic detector sees the voice before the room and noise
            # filters deliver it. Open early and carry the final consonants.
            self.recent_voice = 46 if near > -68 else max(0, self.recent_voice - 1)
            if prob < .12:
                self.quiet_blocks += 1
                self.onset_window = 0
            else:
                if self.quiet_blocks >= 24:
                    self.onset_window = 14
                self.quiet_blocks = 0
                self.onset_window = max(0, self.onset_window - 1)
            onset = self.onset_window > 0 and prob > .85
            if near > -59 or onset or (self.recent_voice and prob > .17):
                self.hold = 22
            else:
                self.hold = max(0, self.hold - 1)
            if self.hold:
                target = 1.
            elif prob > .32:
                target = .18
            else:
                target = .055
        else:
            target = 1.
            self.hold = self.recent_voice = self.quiet_blocks = self.onset_window = 0
        self.was_playing = playback
        previous_gate = self.gate
        # Fast opening and a smooth ~150 ms fade after the speech hold.
        self.gate += (1. if target > self.gate else .225) * (target - self.gate)

        out = np.empty(HOP)
        run(self.eq, self.state, np.ascontiguousarray(block, dtype=np.float64), 1, out, 1, HOP)
        rms_db = 10 * log10(float(out @ out) / HOP + 1e-15)
        desired = min(3.4, max(0., (rms_db + 20) * .40))
        previous = self.compression
        self.compression += (.28 if desired > previous else .055) * (desired - previous)
        # Apply makeup to speech. Restore the room noise floor during pauses.
        makeup = 3.45 * float(np.clip((rms_db + 48) / 13, 0, 1))
        start = self.makeup - previous
        self.makeup += (.6 if makeup > self.makeup else .045) * (makeup - self.makeup)
        end = self.makeup - self.compression
        gain = 10 ** ((start + (end - start) * self.ramp) / 20)
        out *= gain * (previous_gate + (self.gate - previous_gate) * self.ramp)
        # Smooth peak ceiling with unity slope below the knee.
        hot = np.abs(out) > .80
        out[hot] = np.sign(out[hot]) * (.80 + .12 * np.tanh((np.abs(out[hot]) - .80) / .12))
        return self.quiet_voice.process(out, playback)
