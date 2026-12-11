"""Small SDL2 renderer using ctypes and a bundled bitmap font. No GUI toolkit."""
import ctypes as C
import ctypes.util
import os
import math
from pathlib import Path
import struct
import unicodedata
import zlib

# Original 5 x 7 glyphs, rows encoded as five-bit integers.
GLYPHS = {
'A':'0E11111F111111','B':'1E11111E11111E','C':'0F10101010100F',
'D':'1E11111111111E','E':'1F10101E10101F','F':'1F10101E101010',
'G':'0F10101711110F','H':'1111111F111111','I':'0E04040404040E',
'J':'0702020212120C','K':'11121418141211','L':'1010101010101F',
'M':'111B1515111111','N':'11191513111111','O':'0E11111111110E',
'P':'1E11111E101010','Q':'0E11111115120D','R':'1E11111E141211',
'S':'0F10100E01011E','T':'1F040404040404','U':'1111111111110E',
'V':'11111111110A04','W':'11111115151B11','X':'11110A040A1111',
'Y':'11110A04040404','Z':'1F01020408101F',
'0':'0E11131519110E','1':'040C040404040E','2':'0E11010204081F',
'3':'1E01010E01011E','4':'02060A121F0202','5':'1F10101E01011E',
'6':'0E10101E11110E','7':'1F010204080808','8':'0E11110E11110E',
'9':'0E11110F01010E',' ':'00000000000000','-':'0000001F000000',
'.':'00000000000C0C',':':'000C0C000C0C00','/':'01010204081010',
'+':'0004041F040400','>':'10080402040810','<':'01020408040201',
'(':'02040808080402',')':'08040202020408','!':'04040404040004',
'?':'0E110102040004',"'":'04040800000000','_':'0000000000001F',
'=':'00001F001F0000','%':'19190204081313','&':'0C12140C15120D'}
GLYPHS={k:[int(v[i:i+2],16) for i in range(0,14,2)] for k,v in GLYPHS.items()}


class Rect(C.Structure):
    _fields_=[('x',C.c_int),('y',C.c_int),('w',C.c_int),('h',C.c_int)]


class SDL:
    def __init__(self):
        path=ctypes_path()
        self.lib=C.CDLL(path)
        specs={
          'SDL_Init':([C.c_uint32],C.c_int),
          'SDL_GetError':([],C.c_char_p),
          'SDL_CreateWindow':([C.c_char_p,C.c_int,C.c_int,C.c_int,C.c_int,C.c_uint32],C.c_void_p),
          'SDL_CreateRenderer':([C.c_void_p,C.c_int,C.c_uint32],C.c_void_p),
          'SDL_RenderSetLogicalSize':([C.c_void_p,C.c_int,C.c_int],C.c_int),
          'SDL_SetRenderDrawColor':([C.c_void_p,C.c_uint8,C.c_uint8,C.c_uint8,C.c_uint8],C.c_int),
          'SDL_RenderClear':([C.c_void_p],C.c_int),
          'SDL_RenderFillRect':([C.c_void_p,C.POINTER(Rect)],C.c_int),
          'SDL_RenderFillRects':([C.c_void_p,C.POINTER(Rect),C.c_int],C.c_int),
          'SDL_RenderDrawRect':([C.c_void_p,C.POINTER(Rect)],C.c_int),
          'SDL_RenderPresent':([C.c_void_p],None),
          'SDL_PollEvent':([C.c_void_p],C.c_int),
          'SDL_RenderReadPixels':([C.c_void_p,C.c_void_p,C.c_uint32,C.c_void_p,C.c_int],C.c_int),
          'SDL_DestroyRenderer':([C.c_void_p],None),
          'SDL_DestroyWindow':([C.c_void_p],None),'SDL_Quit':([],None)}
        for name,(args,result) in specs.items():
            fn=getattr(self.lib,name);fn.argtypes=args;fn.restype=result
        self.window=self.renderer=None
        try:
            if self.lib.SDL_Init(0x20|0x4000):raise RuntimeError(self.error())
            self.window=self.lib.SDL_CreateWindow(b'GR-2 Launcher',0x2FFF0000,0x2FFF0000,1024,600,4)
            if not self.window:raise RuntimeError(self.error())
            # KMSDRM owns the full screen without an X11/Wayland dependency.
            self.renderer=self.lib.SDL_CreateRenderer(self.window,-1,2|4)
            if not self.renderer:self.renderer=self.lib.SDL_CreateRenderer(self.window,-1,1)
            if not self.renderer:raise RuntimeError(self.error())
            self.lib.SDL_RenderSetLogicalSize(self.renderer,1024,600)
        except BaseException:self.close();raise

    def error(self):return self.lib.SDL_GetError().decode(errors='replace')

    def color(self,color):self.lib.SDL_SetRenderDrawColor(self.renderer,*color,255)

    def rect(self,x,y,w,h,color,outline=False):
        self.color(color)
        getattr(self.lib,'SDL_RenderDrawRect' if outline else 'SDL_RenderFillRect')(
            self.renderer,C.byref(Rect(int(x),int(y),int(w),int(h))))

    def star(self,x,y,radius,color,filled=False):
        points=[]
        for i in range(10):
            angle=-math.pi/2+i*math.pi/5
            r=radius if i%2==0 else radius*.44
            points.append((x+math.cos(angle)*r,y+math.sin(angle)*r))
        # Scanline fill also gives the outline a consistent two-pixel weight.
        for py in range(int(y-radius),int(y+radius)+1):
            intersections=[]
            for i,(ax,ay) in enumerate(points):
                bx,by=points[(i+1)%10]
                if min(ay,by)<=py+.5<max(ay,by):
                    intersections.append(ax+(py+.5-ay)*(bx-ax)/(by-ay))
            intersections.sort()
            for left,right in zip(intersections[::2],intersections[1::2]):
                if filled:self.rect(math.ceil(left),py,max(1,math.floor(right)-math.ceil(left)+1),1,color)
        if not filled:
            for i,(ax,ay) in enumerate(points):
                bx,by=points[(i+1)%10]
                steps=max(1,math.ceil(max(abs(bx-ax),abs(by-ay))))
                for step in range(steps+1):
                    self.rect(round(ax+(bx-ax)*step/steps),round(ay+(by-ay)*step/steps),2,2,color)

    def text(self,text,x,y,size=2,color=(226,233,238),limit=100):
        text=unicodedata.normalize('NFKD',str(text)).encode('ascii','ignore').decode().upper()
        if len(text)>limit:text=text[:max(0,limit-3)]+'...'
        rectangles=[]
        for index,char in enumerate(text):
            rows=GLYPHS.get(char,GLYPHS['?'])
            for row,bits in enumerate(rows):
                for col in range(5):
                    if bits&(1<<(4-col)):rectangles.append(Rect(x+(index*6+col)*size,y+row*size,size,size))
        if rectangles:
            self.color(color)
            self.lib.SDL_RenderFillRects(self.renderer,(Rect*len(rectangles))(*rectangles),len(rectangles))

    def clear(self,color=(14,20,28)):self.color(color);self.lib.SDL_RenderClear(self.renderer)
    def present(self):self.lib.SDL_RenderPresent(self.renderer)

    def events(self):
        event=C.create_string_buffer(64)
        while self.lib.SDL_PollEvent(event):
            data=event.raw;kind=struct.unpack_from('=I',data)[0]
            if kind==0x100:yield ('quit',)
            elif kind in (0x300,0x301):
                # SDL_KeyboardEvent.keysym.sym offset 20, repeat offset 13.
                if not data[13]:yield ('key',struct.unpack_from('=i',data,20)[0],kind==0x300)
            elif kind in (0x401,0x402) and data[16]==1:
                yield ('touch','down' if kind==0x401 else 'up',*struct.unpack_from('=ii',data,20))
            elif kind==0x400:
                yield ('touch','move',*struct.unpack_from('=ii',data,20))
            elif kind in (0x700,0x701,0x702):
                x,y=struct.unpack_from('=ff',data,24)
                yield ('touch',{0x700:'down',0x701:'up',0x702:'move'}[kind],round(x*1023),round(y*599))

    def snapshot(self,path):
        pixels=(C.c_ubyte*(1024*600*4))()
        if self.lib.SDL_RenderReadPixels(self.renderer,None,0x16362004,pixels,4096):
            raise RuntimeError(self.error())
        raw=bytes(pixels);lines=[]
        for y in range(600):
            row=raw[y*4096:(y+1)*4096]
            lines.append(b'\0'+b''.join(row[i:i+3][::-1] for i in range(0,4096,4)))
        def chunk(name,data):return struct.pack('!I',len(data))+name+data+struct.pack('!I',zlib.crc32(name+data))
        Path(path).write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',1024,600,8,2,0,0,0))+
                               chunk(b'IDAT',zlib.compress(b''.join(lines)))+chunk(b'IEND',b''))

    def close(self):
        if self.renderer:self.lib.SDL_DestroyRenderer(self.renderer);self.renderer=None
        if self.window:self.lib.SDL_DestroyWindow(self.window);self.window=None
        self.lib.SDL_Quit()


def ctypes_path():
    found=C.util.find_library('SDL2')
    if found:return found
    for path in ('/opt/homebrew/lib/libSDL2.dylib','libSDL2-2.0.so.0'):
        try:C.CDLL(path);return path
        except OSError:pass
    raise RuntimeError('System SDL2 library is unavailable')
