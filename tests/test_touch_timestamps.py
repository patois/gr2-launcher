import os
import unittest
from gr2launcher.touch import Touch,Contacts,MultiContacts,EVENT

class TimestampTests(unittest.TestCase):
    def test_queued_frames_retain_source_time(self):
        t=Touch(device='off');read,write=os.pipe();os.set_blocking(read,False);t.fd=read
        t.mapper=Contacts(True,[(0,1023),(0,599)],0)
        t.multi_mapper=MultiContacts(True,[(0,1023),(0,599)],0)
        def event(stamp,kind,code,value):return EVENT.pack(stamp//1000000,stamp%1000000,kind,code,value)
        first=b''.join(event(20010000,3,c,v) for c,v in [(47,0),(57,41),(53,200),(54,300)])+event(20010000,0,0,0)
        second=event(20020000,3,53,210)+event(20020000,0,0,0)
        try:
            os.write(write,first+second);t.poll()
            self.assertEqual(t.poll_timed_contacts(),[(('down',41,200,300),20.01),(('move',41,210,300),20.02)])
            self.assertEqual(t.poll_contacts(),[])
            os.write(write,event(20030000,3,57,-1)+event(20030000,0,0,0));t.poll()
            self.assertEqual(t.poll_contacts(),[('up',41,210,300)])
            self.assertEqual(t.poll_timed_contacts(),[])
        finally:t.close();os.close(write)
    def test_realtime_fallback_converts_once(self):
        t=Touch(device='off');read,write=os.pipe();os.set_blocking(read,False);t.fd=read;t.clock_offset=-1000
        t.mapper=Contacts(True,[(0,1023),(0,599)],0);t.multi_mapper=MultiContacts(True,[(0,1023),(0,599)],0)
        try:
            os.write(write,b''.join(EVENT.pack(1012,500000,kind,code,value) for kind,code,value in [(3,47,0),(3,57,1),(3,53,200),(3,54,300),(0,0,0)]));t.poll()
            self.assertEqual(t.poll_timed_contacts()[0][1],12.5)
        finally:t.close();os.close(write)

class PreciseTests(unittest.TestCase):
    def test_source_fraction_and_independent_up_are_preserved(self):
        t=Touch(device='off');read,write=os.pipe();os.set_blocking(read,False);t.fd=read
        t.mapper=Contacts(True,[(0,799),(0,479)],0);t.multi_mapper=MultiContacts(True,[(0,799),(0,479)],0)
        def frame(stamp,values):
            return b''.join(EVENT.pack(20,stamp,3,c,v) for c,v in values)+EVENT.pack(20,stamp,0,0,0)
        try:
            os.write(write,frame(10000,[(47,0),(57,41),(53,123),(54,234)])+frame(20000,[(47,1),(57,42),(53,345),(54,456)])+frame(30000,[(47,0),(57,-1)]))
            t.poll();messages=t.poll_precise_contacts()
            self.assertEqual([m[0][0:2] for m in messages],[('down',41),('down',42),('up',41)])
            self.assertEqual([m[1] for m in messages],[20.01,20.02,20.03])
            self.assertEqual(messages[0][2],(123/799*1023,234/479*599));self.assertEqual(messages[2][2],messages[0][2])
            self.assertNotEqual(messages[0][0][2],messages[0][2][0]);self.assertEqual(t.poll_timed_contacts(),[])
            os.write(write,EVENT.pack(20,40000,0,3,0));t.poll()
            cancelled=t.poll_precise_contacts();self.assertEqual(cancelled[0][0][0:2],('cancel',42));self.assertEqual(cancelled[0][2],messages[1][2])
        finally:t.close();os.close(write)
    def test_rotation_and_bounds_preserve_fraction(self):
        from gr2launcher.touch import transform_precise,transform
        for rotation in (0,90,180,270):
            precise=transform_precise(123/799,234/479,rotation)
            self.assertEqual(transform(123/799,234/479,rotation),tuple(round(v) for v in precise))
            bounded=transform_precise(-1,2,rotation)
            self.assertTrue(0<=bounded[0]<=1023 and 0<=bounded[1]<=599)

class QuantumTests(unittest.TestCase):
    def test_grid_size_follows_ranges_and_rotation(self):
        for rotation in (0,90,180,270):
            c=Contacts(True,[(10,809),(-20,459)],rotation)
            spans=(479,799) if rotation in (90,270) else (799,479)
            self.assertEqual(c.quantum,(1023/spans[0],599/spans[1]))
        self.assertEqual(Contacts(False,[(0,1023),(0,599)],0).quantum,(1,1))
    def test_no_device_has_no_grid_metadata(self):
        touch=Touch(device='off');self.assertIsNone(touch.contact_quantum)
        touch.multi_mapper=MultiContacts(True,[(0,799),(0,479)],90)
        self.assertEqual(touch.contact_quantum,(1023/479,599/799))
