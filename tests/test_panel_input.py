import threading
import time
import unittest
from gr2launcher.hardware import ENCODER_BITS,BUTTON_BITS
from gr2launcher.panel_input import PanelInput
IDLE=(1<<64)-1

def wire(phase):
 a,b=ENCODER_BITS['OP']
 return IDLE^(((phase>>1)&1)<<a)^((phase&1)<<b)

class Feed:
 """Call-paced phase fixture: checks ownership/queues, not hardware timing."""
 def __init__(self,states):self.states=iter(states);self.last=IDLE;self.names=[];self.finished=threading.Event()
 def read(self):
  self.names.append(threading.current_thread().name)
  try:self.last=next(self.states)
  except StopIteration:self.finished.set()
  return self.last

class Tests(unittest.TestCase):
 def test_consumer_stall_preserves_steps_order_and_source_timestamps(self):
  states=[0]+[1,3,2,0]*24+[2,3,1,0]*24
  reader=Feed(map(wire,states));panel=PanelInput(reader)
  try:
   # Consumer does no polling while the panel owner consumes all transitions.
   self.assertTrue(reader.finished.wait(2))
   events=panel.poll();steps=[e for e,t in events if e[:2]==('turn','OP')]
   self.assertEqual([e[2] for e in steps],[1]*24+[-1]*24)
   stamps=[t for e,t in events];self.assertEqual(stamps,sorted(stamps))
   self.assertEqual(set(reader.names[1:]),{'gr2-panel'})
   self.assertEqual(panel.snapshot()['operator_invalid'],0)
  finally:panel.close()
  count=len(reader.names);time.sleep(.01);self.assertEqual(len(reader.names),count)
 def test_reader_failure_propagates_and_stops_sampling(self):
  class Broken:
   count=0
   def read(self):
    self.count+=1
    if self.count>1:raise OSError('fixture SPI fault')
    return IDLE
  panel=PanelInput(Broken())
  try:
   self.assertTrue(panel.stopped.wait(1))
   with self.assertRaisesRegex(RuntimeError,'fixture SPI fault'):panel.poll()
  finally:panel.close()
 def test_overflow_fails_explicitly_instead_of_dropping_steps(self):
  panel=PanelInput(Feed(map(wire,[0]+[1,3,2,0]*3)),maximum=1)
  try:
   self.assertTrue(panel.stopped.wait(1))
   with self.assertRaisesRegex(RuntimeError,'queue exceeded'):panel.poll()
  finally:panel.close()
 def test_handoff_discards_regular_actions_but_retains_recovery(self):
  mask=sum(1<<BUTTON_BITS[n] for n in ('SHIFT','PLAY','PRESET'))
  panel=PanelInput(Feed([IDLE,IDLE^mask]),recovery_seconds=.001)
  try:
   deadline=time.monotonic()+1
   while time.monotonic()<deadline:
    with panel.lock:ready=any(e[0]=='recovery' for e,t in panel.events)
    if ready:break
    time.sleep(.002)
   self.assertTrue(ready);panel.discard_regular()
   self.assertEqual([e for e,t in panel.poll()],[('recovery','stock',None)])
  finally:panel.close()
