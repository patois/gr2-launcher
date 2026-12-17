"""Shared display/panel lighting, owned by the hardware supervisor.

Firmware 1.8.4 uses the ws_touchscreen backlight and 1-ms inversed PWM0.
Only existing brightness/duty attributes are written: no export, pinmux,
period, polarity or enable changes. Opening/querying performs no writes.
"""
import math
import time
from pathlib import Path

LIMITS={'screen_brightness':(.06,1.),'led_brightness':(.01,1.)}

DIM_LEDS={'DISABLED':None,'OFF':0.,'LOW INTENSITY':.25,'MEDIUM INTENSITY':.5}

class Brightness:
    def __init__(self,root=Path('/sys/class'),clock=time.monotonic):
        self.root=Path(root);self.clock=clock;self.saver_saved={};self.saver_config=None
        self.saver_deadline=0.;self.retry_at=0.;self.wake_at=clock();self.analog_values={};self.saver_error=None
    def restore_saver(self,now=None):
        now=self.clock() if now is None else now;errors=[]
        for key,(path,maximum,raw) in tuple(self.saver_saved.items()):
            try:
                path.write_text(str(raw))
                if int(path.read_text())!=raw:raise OSError('Lighting restoration readback mismatch')
            except (OSError,ValueError) as error:errors.append(str(error))
            else:self.saver_saved.pop(key)
        self.saver_error='; '.join(errors) or None;self.retry_at=now+.25
        if not self.saver_saved:self.saver_config=None
        return not self.saver_saved
    def activity(self,now=None):
        self.wake_at=self.clock() if now is None else now;self.saver_deadline=0.
        if self.saver_saved:self.restore_saver(self.wake_at)
    def analog(self,sample):
        if not sample or sample[0] not in (2,3,4):return
        channel,value=sample;old=self.analog_values.setdefault(channel,value)
        if abs(value-old)>=256:self.analog_values[channel]=value;self.activity()
    def tick(self,now):
        if self.saver_saved and now>=self.saver_deadline and now>=self.retry_at:self.restore_saver(now)
    def saver_reply(self,message,error=None):
        values={}
        for key,(path,maximum,raw) in self.saver_saved.items():
            try:values[key]=int(path.read_text())/maximum
            except (OSError,ValueError):pass
        return dict(type='screen_saver',id=message.get('id'),active=bool(self.saver_saved),values=values,error=error or self.saver_error)
    def saver_request(self,message):
        active=message.get('active');off=message.get('display_off',False);dim=message.get('dim_leds','DISABLED');now=self.clock()
        if type(active) is not bool or type(off) is not bool or type(dim) is not str or dim not in DIM_LEDS:raise ValueError('Invalid screen saver lighting state')
        if not active:
            self.saver_deadline=0.;self.restore_saver(now);return self.saver_reply(message)
        since=message.get('idle_since')
        if type(since) not in (int,float) or not math.isfinite(since) or not 0<=since<=now+1:raise ValueError('Invalid screen saver timestamp')
        if since<self.wake_at:
            self.restore_saver(now);return self.saver_reply(message,'Wake input superseded saver request')
        config=(off,dim)
        if self.saver_saved and config!=self.saver_config:
            if not self.restore_saver(now):return self.saver_reply(message)
        effects={}
        if off:effects['screen_brightness']=0.
        if dim!='DISABLED':effects['led_brightness']=DIM_LEDS[dim]
        try:
            # Prepare every target before the first write. Keep the original raw
            # values until verified restoration, including after a partial error.
            targets={}
            for key,factor in effects.items():
                if key in self.saver_saved:path,maximum,raw=self.saver_saved[key]
                else:
                    path,maximum=self.target(key);raw=int(path.read_text())
                    if not 0<=raw<=maximum or key=='screen_brightness' and raw==0:raise OSError('No restorable lighting level')
                targets[key]=(path,maximum,raw)
            if config!=self.saver_config:
                self.saver_saved.update(targets)
                for key,(path,maximum,raw) in targets.items():
                    target=round(raw*effects[key]);path.write_text(str(target))
                    if int(path.read_text())!=target:raise OSError('Saver lighting readback mismatch')
                self.saver_config=config
            self.saver_deadline=now+3.;self.saver_error=None
        except (OSError,ValueError) as error:
            failure=str(error);self.restore_saver(now);return self.saver_reply(message,failure)
        return self.saver_reply(message)
    def target(self,key):
        if key=='screen_brightness':
            devices=[p for p in (self.root/'backlight').glob('*') if (p/'device/driver').resolve().name=='ws_touchscreen']
            if len(devices)!=1:raise OSError('Screen brightness unavailable')
            path=devices[0]
            if int((path/'max_brightness').read_text())!=255:raise OSError('Unsupported backlight range')
            return path/'brightness',255
        path=self.root/'pwm/pwmchip0/pwm0'
        if (int((path/'period').read_text())!=1000000 or
            (path/'polarity').read_text().strip()!='inversed' or
            (path/'enable').read_text().strip()!='1'):
            raise OSError('Unsupported LED PWM configuration')
        return path/'duty_cycle',1000000
    def request(self,message):
        values=message.get('values',{})
        if not isinstance(values,dict):raise ValueError('Invalid brightness values')
        for key,value in values.items():
            if key not in LIMITS or type(value) not in (int,float) or not math.isfinite(value):raise ValueError('Invalid brightness value')
        errors={}
        for key,value in values.items():
            try:
                path,maximum=self.target(key);low,high=LIMITS[key]
                value=max(low,min(high,value));byte=max(math.ceil(low*255),min(255,round(value*255)))
                raw=byte if maximum==255 else round(byte/255*maximum)
                if key in self.saver_saved and self.saver_config is None:
                    self.restore_saver()
                    if key in self.saver_saved:raise OSError('Temporary lighting restoration pending')
                if key in self.saver_saved:
                    if path!=self.saver_saved[key][0]:raise OSError('Lighting target changed while sleeping')
                    self.saver_saved[key]=(path,maximum,raw)
                    factor=0. if key=='screen_brightness' else DIM_LEDS[self.saver_config[1]]
                    path.write_text(str(round(raw*factor)))
                else:path.write_text(str(raw))
            except (OSError,ValueError) as error:errors[key]=str(error)
        current={}
        for key in LIMITS:
            try:
                path,maximum=self.target(key)
                value=self.saver_saved[key][2] if key in self.saver_saved else int(path.read_text())
                if not 0<=value<=maximum:raise ValueError('Invalid brightness readback')
                current[key]=value/maximum
            except (OSError,ValueError) as error:errors[key]=str(error)
        return dict(type='brightness',id=message.get('id'),values=current,errors=errors,saver_supported=True,saver_active=bool(self.saver_saved))
