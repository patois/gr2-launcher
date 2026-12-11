import unittest
from gr2launcher.encoder_response import Acceleration, CONTINUOUS_STEP, PITCH_STEP, TIMING_STEP, FINE_SCALE

class AccelerationTests(unittest.TestCase):
    def setUp(self):
        self.now=0.0;self.accel=Acceleration(lambda:self.now)
    def step(self,delay,name='TOP3',delta=1,fine=False):
        self.now+=delay;return self.accel.gain(name,delta,fine)
    def test_slow_turns_keep_precision(self):
        self.assertEqual([self.step(.2) for _ in range(8)],[1]*8)
    def test_fast_turns_ramp_continuously_and_stay_bounded(self):
        gains=[self.step(.02) for _ in range(30)]
        self.assertEqual(gains[0],1)
        self.assertTrue(all(1<=x<=4 for x in gains))
        self.assertTrue(all(a<=b for a,b in zip(gains,gains[1:])))
        self.assertTrue(any(1<x<2 for x in gains))
        self.assertLess(max(b-a for a,b in zip(gains,gains[1:])),1)
        self.assertAlmostEqual(gains[-1],4)
    def test_pause_reversal_and_fine_reset_speed(self):
        for _ in range(20):self.step(.02)
        self.assertEqual(self.step(.02,delta=-1),1)
        self.assertEqual(self.step(.5,delta=-1),1)
        self.assertEqual(self.step(.02,fine=True),1)
        self.assertEqual(self.step(.02),1)
    def test_slowing_restores_precision_without_queued_motion(self):
        for _ in range(20):self.step(.02)
        self.assertEqual(self.step(.2),1)
        self.assertEqual(self.step(.001,delta=0),1)
    def test_encoders_have_independent_speed_histories(self):
        for _ in range(20):self.step(.02)
        self.assertEqual(self.step(.01,name='RIGHT4'),1)
    def test_batched_counts_are_bounded_and_first_batch_is_unaccelerated(self):
        self.assertEqual(self.step(0,delta=5),1)
        self.assertTrue(1<=self.step(.001,delta=8)<=4)
    def test_same_timestamp_cannot_create_speed_spike(self):
        self.step(0)
        self.assertEqual(self.step(0),1)

class SensitivityTests(unittest.TestCase):
    def test_precision_profiles_and_shift_travel(self):
        self.assertLess(PITCH_STEP,TIMING_STEP)
        self.assertLess(TIMING_STEP,CONTINUOUS_STEP)
        self.assertAlmostEqual(50*CONTINUOUS_STEP,1.0)
        self.assertAlmostEqual(100*CONTINUOUS_STEP*FINE_SCALE,1.0)
