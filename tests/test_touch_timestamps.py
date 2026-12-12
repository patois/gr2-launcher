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
