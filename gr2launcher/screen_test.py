"""Static display patterns and a touch-position check for the Tools screen."""

CYAN=(71,210,197)
MUTED=(143,160,174)
WHITE=(255,255,255)
PATTERNS=('COLOUR BARS','BLACK','WHITE','RED','GREEN','BLUE','GRAYSCALE','GRID','TOUCH')
SOLIDS={1:(0,0,0),2:WHITE,3:(255,0,0),4:(0,255,0),5:(0,0,255)}


class ScreenTest:
    def __init__(self):
        self.index=0
        self.position=None
        self.trail=[]
        self.start=None

    def step(self,delta=1):
        self.index=(self.index+delta)%len(PATTERNS)
        self.start=None;self.position=None;self.trail=[]

    def tap(self,x,y):
        if 806<=x<=992 and 20<=y<=90:
            return dict(type='screen-test',enabled=False)
        if self.index==8:
            if 32<=x<=218 and 518<=y<=580:self.step(-1)
            elif 806<=x<=992 and 518<=y<=580:self.step(1)
        else:self.step(-1 if x<340 else 1)

    def contact(self,kind,x,y):
        if kind=='cancel':self.start=None;return None
        if kind=='down':self.start=(x,y)
        if self.index==8 and kind in ('down','move','up') and self.start is not None:
            self.position=(x,y)
            self.trail=(self.trail+[(x,y)])[-160:]
        if kind=='up':
            start=self.start;self.start=None
            if start and abs(x-start[0])+abs(y-start[1])<40:return self.tap(x,y)

    def draw(self,sdl):
        if self.index in SOLIDS:
            # Clear the entire output, including any logical-size letterboxing.
            sdl.clear(SOLIDS[self.index])
            return
        sdl.clear()
        if self.index==0:
            colors=(WHITE,(255,255,0),(0,255,255),(0,255,0),
                    (255,0,255),(255,0,0),(0,0,255),(0,0,0))
            for i,color in enumerate(colors):sdl.rect(i*128,0,128,600,color)
        elif self.index==6:
            for i in range(16):sdl.rect(i*64,0,64,600,(i*17,)*3)
        elif self.index==7:
            for x in range(0,1024,64):sdl.rect(x,0,1,600,WHITE)
            for y in range(0,600,60):sdl.rect(0,y,1024,1,WHITE)
            sdl.rect(0,0,1024,600,WHITE,True)
            sdl.rect(511,0,2,600,CYAN);sdl.rect(0,299,1024,2,CYAN)
        elif self.index==8:
            for x in range(0,1024,64):sdl.rect(x,0,1,600,(35,46,58))
            for y in range(0,600,60):sdl.rect(0,y,1024,1,(35,46,58))
            for x,y in self.trail:sdl.rect(x-2,y-2,4,4,CYAN)
            if self.position:
                x,y=self.position
                sdl.rect(x,0,1,600,CYAN);sdl.rect(0,y,1024,1,CYAN)
                sdl.rect(x-12,y-12,25,25,WHITE,True)
                sdl.rect(310,445,404,45,(14,20,28))
                sdl.text('X '+str(x)+' / Y '+str(y),330,460,3,CYAN)
            else:sdl.text('TOUCH AND DRAG TO CHECK ALIGNMENT',200,290,3,CYAN)
        sdl.rect(20,18,770,76,(14,20,28))
        sdl.text('SCREEN TEST / '+PATTERNS[self.index],32,32,3,CYAN)
        sdl.text('OP: CHANGE   PLAY: NEXT   TOP RIGHT: TOOLS',32,70,2,MUTED)
        sdl.rect(806,24,186,55,(25,34,45));sdl.text('< TOOLS',824,42,3,CYAN)
        sdl.rect(20,510,984,78,(14,20,28))
        sdl.text('< PREV',42,538,3,WHITE)
        sdl.text('NEXT >',865,538,3,WHITE)
        sdl.text(str(self.index+1)+' / '+str(len(PATTERNS)),467,528,2,MUTED)
        sdl.text('SOLID COLOURS: TAP LEFT / RIGHT TO CHANGE',250,560,2,MUTED)
