import ctypes as ct
import numpy as np
from pathlib import Path
ROOT=Path(__file__).parent
lib=ct.CDLL(str(ROOT.parent/'Frameworks'/'libspeexdsp.1.dylib'))
shortptr=np.ctypeslib.ndpointer(dtype=np.int16,flags='C_CONTIGUOUS')
lib.speex_echo_state_init_mc.argtypes=[ct.c_int]*4
lib.speex_echo_state_init_mc.restype=ct.c_void_p
lib.speex_echo_ctl.argtypes=[ct.c_void_p,ct.c_int,ct.c_void_p]
lib.speex_echo_cancellation.argtypes=[ct.c_void_p,shortptr,shortptr,shortptr]
lib.speex_echo_state_destroy.argtypes=[ct.c_void_p]
lib.speex_echo_state_reset.argtypes=[ct.c_void_p]
class Canceller:
 def __init__(self,rate=48000,hop=384,tail=.30):
  self.ptr=lib.speex_echo_state_init_mc(hop,round(rate*tail),1,2)
  if not self.ptr:raise MemoryError('Could not create acoustic echo filter')
  self.hop=hop
  hz=ct.c_int(rate)
  assert lib.speex_echo_ctl(self.ptr,24,ct.byref(hz))==0
 def block(self,mic,ref):
  conv=lambda v:np.ascontiguousarray(np.round(np.clip(v,-1,1-1/32768)*32768),dtype=np.int16)
  out=np.empty(self.hop,dtype=np.int16)
  lib.speex_echo_cancellation(self.ptr,conv(mic),conv(ref),out)
  return out.astype(float)/32768
 def reset(self):
  lib.speex_echo_state_reset(self.ptr)
 def close(self):
  if self.ptr:lib.speex_echo_state_destroy(self.ptr);self.ptr=None
