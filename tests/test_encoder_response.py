import unittest
from gr2launcher.encoder_response import Acceleration, MidiCCResponse, CONTINUOUS_STEP, PITCH_STEP, TIMING_STEP, FINE_SCALE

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

class TimestampTests(unittest.TestCase):
    def test_app_batching_preserves_the_source_cadence(self):
        immediate=Acceleration(lambda:0)
        batched=Acceleration(lambda:100)
        timestamps=[i*.02 for i in range(20)]
        expected=[immediate.gain('TOP3',1,timestamp=t) for t in timestamps]
        actual=[batched.gain('TOP3',1,timestamp=t) for t in timestamps]
        self.assertEqual(actual,expected)
        self.assertEqual(actual[-1],4)
    def test_invalid_timestamp_uses_the_local_clock(self):
        a=Acceleration(lambda:0)
        self.assertEqual(a.gain('TOP3',1,timestamp=float('nan')),1)
        self.assertEqual(a.history['TOP3'][0],0)

class SensitivityTests(unittest.TestCase):
    def test_precision_profiles_and_shift_travel(self):
        self.assertLess(PITCH_STEP,TIMING_STEP)
        self.assertLess(TIMING_STEP,CONTINUOUS_STEP)
        self.assertAlmostEqual(50*CONTINUOUS_STEP,1.0)
        self.assertAlmostEqual(100*CONTINUOUS_STEP*FINE_SCALE,1.0)

class MidiResponseTests(unittest.TestCase):
    def setUp(self):
        self.now=0.;self.response=MidiCCResponse(lambda:self.now)
    def step(self,delta=1,fine=False):
        self.now+=.2
        return self.response.adjust('TOP3',74,delta,fine)
    def test_normal_and_shift_cover_the_same_normalized_travel(self):
        self.response.values[74]=0.
        values=[self.step() for _ in range(50)]
        self.assertEqual(values[-1],127)
        self.assertTrue(all(type(v)==int and 0<=v<=127 for v in values))
        self.response.values[74]=0.
        self.assertEqual([self.step(fine=True) for _ in range(100)][-1],127)
    def test_fractional_midi_steps_survive_rounding(self):
        self.response.values[74]=0.
        self.assertEqual(self.step(fine=True),1)
        self.assertEqual(self.step(fine=True),3)
        self.assertAlmostEqual(self.response.values[74],2.54)
    def test_clamping_does_not_accumulate_out_of_range_motion(self):
        for _ in range(100):self.step()
        self.assertEqual(self.step(-1),124)
    def test_reset_preserves_position_but_clears_speed(self):
        self.step();old=self.response.values[74];self.response.reset()
        self.assertEqual(self.response.values[74],old)
        self.assertEqual(self.response.acceleration.history,{})

class TimestampTransportTests(unittest.TestCase):
    def test_source_time_is_attached_before_events_are_queued(self):
        import json
        from unittest.mock import patch
        from gr2launcher.supervisor import Channel
        class Socket:
            def setblocking(self,value):pass
        channel=Channel(Socket())
        original=dict(type='panel',event=['turn','TOP3',1])
        with patch('gr2launcher.supervisor.time.monotonic',return_value=42.):
            channel.send(original)
        self.assertEqual(json.loads(channel.outgoing)['timestamp'],42.)
        self.assertNotIn('timestamp',original)


class NativeStepTests(unittest.TestCase):
    def test_fast_turns_do_not_multiply_native_steps(self):
        from gr2launcher.encoder_response import StepResponse
        response=StepResponse();value=20
        for i in range(40):
            new=response.adjust('cutoff',value,1,1,0,127,timestamp=i*.001,quantized=True)
            self.assertEqual(new-value,1)
            value=new
        self.assertEqual(response.adjust('cutoff',value,-3,1,0,127,quantized=True),value-3)

    def test_native_fine_steps_accumulate_and_external_edits_resync(self):
        from gr2launcher.encoder_response import StepResponse
        response=StepResponse()
        self.assertEqual(response.adjust('mode',0,1,1,0,127,fine=True,quantized=True),0)
        self.assertEqual(response.adjust('mode',0,1,1,0,127,fine=True,quantized=True),1)
        self.assertEqual(response.adjust('mode',1,1,1,0,127,fine=True,quantized=True),1)
        self.assertEqual(response.adjust('mode',20,1,1,0,127,fine=True,quantized=True),20)
        self.assertEqual(response.adjust('mode',20,1,1,0,127,fine=True,quantized=True),21)
        self.assertEqual(response.adjust('mode',127,20,1,0,127,quantized=True),127)
        self.assertEqual(response.adjust('mode',127,-1,1,0,127,quantized=True),126)

    def test_continuous_precision_is_explicit_and_batched_counts_match(self):
        from gr2launcher.encoder_response import StepResponse
        response=StepResponse()
        value=0
        for _ in range(5):value=response.adjust('gain',value,1,.1,-20,40)
        self.assertAlmostEqual(value,.5)
        self.assertAlmostEqual(response.adjust('other',0,5,.1,-20,40),value)
        self.assertAlmostEqual(response.adjust('gain',value,1,.1,-20,40,fine=True),.55)


class AcceleratedStepTests(unittest.TestCase):
    def test_accelerated_quantized_motion_emits_all_native_intermediate_values(self):
        from gr2launcher.encoder_response import StepResponse
        response=StepResponse(accelerated=True);value=100
        counts=[]
        for i in range(25):
            emitted=response.values('filter',value,1,1,0,1000,timestamp=i*.02,quantized=True)
            for new in emitted:
                self.assertEqual(new-value,1)
                value=new
            counts.append(len(emitted))
        self.assertEqual(counts[0],1)
        self.assertGreater(counts[-1],1)
        self.assertLessEqual(max(counts),20)
        self.assertEqual(response.values('filter',value,-1,1,0,1000,timestamp=.51,quantized=True),(value-1,))

    def test_fine_pause_and_external_change_restore_base_precision(self):
        from gr2launcher.encoder_response import StepResponse
        response=StepResponse(accelerated=True);value=0
        for i in range(20):value=response.adjust('gain',value,1,.005,-1,2,timestamp=i*.02)
        before=value;value=response.adjust('gain',value,1,.005,-1,2,timestamp=.4,fine=True)
        self.assertAlmostEqual(value-before,.0025)
        before=value;value=response.adjust('gain',value,1,.005,-1,2,timestamp=2)
        self.assertAlmostEqual(value-before,.005)
        self.assertAlmostEqual(response.adjust('gain',0,1,.005,-1,2,timestamp=2.01),.005)

    def test_continuous_batched_counts_keep_each_actual_detent(self):
        from gr2launcher.encoder_response import StepResponse
        response=StepResponse(accelerated=True)
        self.assertEqual(response.values('cursor',0,4,.1,0,1),(.1,.2,.30000000000000004,.4))
        response.adjust('cursor',.99,10,.1,0,1,timestamp=.01)
        self.assertAlmostEqual(response.adjust('cursor',1,-1,.1,0,1,timestamp=.02),.9)
