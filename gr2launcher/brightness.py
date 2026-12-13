"""Shared display/panel lighting, owned by the hardware supervisor.

Firmware 1.8.4 uses the ws_touchscreen backlight and 1-ms inversed PWM0.
Only existing brightness/duty attributes are written: no export, pinmux,
period, polarity or enable changes. Opening/querying performs no writes.
"""
import math
from pathlib import Path

LIMITS={'screen_brightness':(.06,1.),'led_brightness':(.01,1.)}

class Brightness:
    def __init__(self,root=Path('/sys/class')):self.root=Path(root)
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
        # Reject the entire malformed request before any output changes.
        for key,value in values.items():
            if key not in LIMITS or type(value) not in (int,float) or not math.isfinite(value):
                raise ValueError('Invalid brightness value')
        errors={}
        for key,value in values.items():
            try:
                path,maximum=self.target(key);low,high=LIMITS[key]
                value=max(low,min(high,value))
                raw=max(math.ceil(low*255),min(255,round(value*255)))
                path.write_text(str(raw if maximum==255 else round(raw/255*maximum)))
            except (OSError,ValueError) as error:errors[key]=str(error)
        current={}
        for key in LIMITS:
            try:
                path,maximum=self.target(key);value=int(path.read_text())
                if not 0<=value<=maximum:raise ValueError('Invalid brightness readback')
                current[key]=value/maximum
            except (OSError,ValueError) as error:errors[key]=str(error)
        return dict(type='brightness',id=message.get('id'),values=current,errors=errors)
