"""ArenaLab Emu v0.1.0 — hôte Windows pour l'émulateur Android."""
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image,ImageTk
import runtime
from display import Display
from session import Viewport,install_apk

BG='#0c131d'
SIDE='#121e2c'
PANEL='#1c2b3c'
BRIGHT='#f1f6fc'
MUTE='#a0b2c7'
MINT='#5fe3bd'
DARK='#062c27'
LINE='#28394d'
RED='#ffac94'

def face(n=14,b=False):
    return ('Segoe UI',-n,'bold' if b else 'normal')

def label(parent,text='',size=14,fg=BRIGHT,bold=False,**kw):
    return tk.Label(parent,text=text,font=face(size,bold),fg=fg,bg=parent['bg'],anchor='w',**kw)

def button(parent,text,fn,primary=False):
    return tk.Button(parent,text=text,command=fn,bg=MINT if primary else PANEL,
                     activebackground='#91f4d6' if primary else '#31465c',
                     activeforeground=DARK if primary else BRIGHT,disabledforeground='#788ba0',
                     fg=DARK if primary else BRIGHT,padx=12,pady=9,relief='flat',bd=0,
                     cursor='hand2',font=face(14,True),takefocus=True)

def logo(c,x,y,scale):
    for i,color in enumerate((MINT,'#5897f7','#425d87')):
        points=[(0,0),(7,0),(18,20),(11,20)]
        c.create_polygon(*[v for px,py in points for v in (x+(px+9*i)*scale,y+py*scale)],fill=color)

class App:
    def __init__(self,root,profile='portrait'):
        self.root=root
        self.profiles=runtime.profiles()
        self.choice=profile
        self.events=queue.SimpleQueue()
        self.screen=None
        self.info=None
        self.busy=False
        self.closing=False
        self.viewport=None
        self.pressed=None
        self.last_seq=None
        self.pic=None
        root.title('ArenaLab Emu   /   0.1.0')
        root.configure(bg=BG)
        root.geometry('%dx%d'%(min(1160,root.winfo_screenwidth()-60),min(850,root.winfo_screenheight()-90)))
        root.minsize(800,600)
        root.protocol('WM_DELETE_WINDOW',self.on_close)
        self.sidebar=s=tk.Frame(root,bg=SIDE,width=285)
        s.pack(side='left',fill='y')
        s.pack_propagate(False)
        header=tk.Frame(s,bg=SIDE)
        header.pack(fill='x',padx=20,pady=(20,1))
        icon=tk.Canvas(header,width=43,height=32,highlightthickness=0,bg=SIDE)
        icon.pack(side='left')
        logo(icon,0,6,1)
        label(header,'ArenaLab',21,BRIGHT,True).pack(side='left')
        label(header,' Emu',21,MINT).pack(side='left')
        label(s,'ANDROID  16     /     API  36',12,MUTE,True).pack(fill='x',padx=20,pady=(0,22))
        label(s,'Appareil',16,BRIGHT,True).pack(fill='x',padx=20,pady=(0,8))
        self.selectors={}
        for key,p in self.profiles.items():
            text=f"{key.capitalize()}     {p['width']} × {p['height']}"
            b=button(s,text,lambda k=key:self.select(k))
            b.configure(anchor='w')
            b.pack(fill='x',padx=20,pady=3)
            self.selectors[key]=b
        self.power=button(s,'Démarrer',self.toggle,True)
        self.power.pack(fill='x',padx=20,pady=(18,7))
        self.apk=button(s,'Installer un APK…',self.install)
        self.apk.pack(fill='x',padx=20)
        foot=tk.Frame(s,bg=SIDE)
        foot.pack(side='bottom',fill='x',padx=20,pady=16)
        label(foot,'ÉCRAN',11,MUTE,True).pack(fill='x')
        self.stats=label(foot,'Hors ligne',14)
        self.stats.pack(fill='x',pady=(4,0))
        self.transfer=label(foot,'Aucun flux',13,MUTE)
        self.transfer.pack(fill='x',pady=(0,3))
        self.message=label(s,'',13,MUTE,wraplength=233,justify='left')
        self.message.pack(fill='x',padx=20,pady=12)
        body=tk.Frame(root,bg=BG)
        body.pack(side='right',fill='both',expand=True,padx=18,pady=14)
        bar=tk.Frame(body,bg=BG)
        bar.pack(fill='x',pady=(0,10))
        self.title=label(bar,'',16,BRIGHT,True)
        self.title.pack(side='left')
        self.state=label(bar,'●  Prêt',13,MINT,True)
        self.state.pack(side='right')
        nav=tk.Frame(body,bg=BG)
        nav.pack(side='bottom',pady=(13,0))
        self.nav=[]
        for t,k in [('Retour','back'),('Accueil','home'),('Applications','appswitch')]:
            b=button(nav,t,lambda key=k:self.key(key))
            b.pack(side='left',padx=4)
            self.nav.append(b)
        self.canvas=c=tk.Canvas(body,highlightthickness=1,highlightbackground=LINE,bg='#080f17')
        c.pack(fill='both',expand=True)
        c.bind('<Configure>',self.redraw)
        c.bind('<ButtonPress-1>',self.press)
        c.bind('<B1-Motion>',self.drag)
        c.bind('<ButtonRelease-1>',self.release)
        root.bind('<FocusOut>',lambda event:self.release() if event.widget==root else None)
        root.bind('<Escape>',lambda e:self.key('back'))
        root.bind('<Home>',lambda e:self.key('home'))
        self.select(self.choice)
        self.tick()
        self.inspect_active()

    def inspect_active(self):
        def probe():
            for key in self.profiles:
                info=runtime.status(key)
                if info['running']:
                    return key,info
            return None
        def found(pair):
            if pair:
                key,info=pair
                self.select(key)
                if info['booted']:self.attach(info)
                else:self.toggle()
            else:
                self.note('Sélectionne un profil et démarre Android. Les données de chaque profil sont conservées sur ce PC.')
        self.work(probe,found,'Recherche de l’appareil local…')

    def note(self,text,error=False):
        self.message.configure(text=str(text)[:240],fg=RED if error else MUTE)

    def update_controls(self):
        active=self.info is not None
        for key,b in self.selectors.items():
            selected=self.choice==key
            b.configure(bg='#143c3c' if selected else PANEL,fg=MINT if selected else BRIGHT,
                        disabledforeground=MINT if selected else '#8294a8',
                        state='disabled' if self.busy or active else 'normal')
        self.power.configure(text=('En cours…' if self.busy else ('Arrêter' if active else 'Démarrer')),
                             state='disabled' if self.busy else 'normal')
        for b in self.nav+[self.apk]:
            b.configure(state='normal' if self.screen and not self.busy else 'disabled')
        if not active and not self.busy:self.state.configure(text='●  Prêt',fg=MINT)

    def select(self,key):
        if self.busy or self.info:return
        self.choice=key
        self.title.configure(text=f"{key.capitalize()}    /    Android 16")
        self.note('Chaque profil conserve ses applications et ses données séparément.')
        self.redraw()
        self.update_controls()

    def work(self,fn,done,status):
        if self.busy:return
        self.release()
        self.busy=True
        self.note(status)
        self.state.configure(text='●  En cours',fg='#ffd38d')
        self.update_controls()
        def worker():
            try:self.events.put(('done',done,fn()))
            except Exception as e:self.events.put(('error',None,str(e)))
        threading.Thread(target=worker,daemon=True).start()

    def toggle(self):
        if self.busy:return
        if self.info:
            self.release()
            self.detach()
            self.work(lambda:runtime.stop(self.choice),self.stopped,'Arrêt de l’appareil…')
        else:
            def boot():
                return runtime.start(self.choice,log=lambda text:self.events.put(('note',None,text)))
            self.work(boot,self.attach,'Démarrage à froid. Le premier lancement peut prendre plusieurs minutes.')

    def attach(self,info):
        self.info=info
        p=self.profiles[self.choice]
        scale=min(1.,960/max(p['width'],p['height']))
        w,h=round(p['width']*scale),round(p['height']*scale)
        self.screen=Display(info,w,h)
        self.screen.start()
        self.canvas.delete('all')
        self.img=self.canvas.create_image(0,0,anchor='nw')
        self.note('Clic pour toucher, glisser pour balayer. Échap pour revenir en arrière.')
        self.state.configure(text='●  Connecté',fg=MINT)
        self.update_controls()

    def detach(self):
        if self.screen:self.screen.close()
        self.screen=None
        self.viewport=self.pic=self.last_seq=None
        self.stats.configure(text='Hors ligne')
        self.transfer.configure(text='Aucun flux')
        self.redraw()

    def stopped(self,_):
        self.info=None
        if self.closing:
            self.root.destroy()
            return
        self.note('Appareil arrêté. Les données restent sur ce PC.')
        self.update_controls()

    def redraw(self,event=None):
        self.last_seq=None
        if self.screen:return
        c=self.canvas
        c.delete('all')
        w,h=c.winfo_width(),c.winfo_height()
        if min(w,h)<50:return
        for x in range(w//2%36,w,36):
            for y in range(h//2%36,h,36):
                c.create_rectangle(x,y,x+1,y+1,fill='#1b2c40',outline='')
        p=self.profiles[self.choice]
        v=Viewport.fit(round(w*.76),round(h*.78),p['width'],p['height'])
        l,t=(w-v.width)//2,(h-v.height)//2
        c.create_rectangle(l,t,w-l,h-t,fill='#0e1a29',outline='#30475e',width=2)
        logo(c,w//2-36,h//2-64,2)
        c.create_text(w//2,h//2+12,text=self.choice.capitalize(),fill=BRIGHT,font=face(21,True))
        c.create_text(w//2,h//2+42,text=f"{p['width']} × {p['height']}  •  {p['density']} dpi",fill=MUTE,font=face(13))

    def point(self,e,clamp=False):
        if self.screen and self.viewport and not self.busy and not self.screen.error:
            return self.viewport.convert(e.x,e.y,clamp=clamp)

    def press(self,e):
        point=self.point(e)
        if point and not self.pressed:
            self.pressed=point
            self.screen.touch(*point,True)

    def drag(self,e):
        if not self.pressed:return
        point=self.point(e,True)
        if point and point!=self.pressed:
            self.pressed=point
            self.screen.touch(*point,True)

    def release(self,e=None):
        if not self.pressed:return
        point=(self.point(e,True) if e else None) or self.pressed
        self.pressed=None
        if self.screen:self.screen.touch(*point,False)

    def key(self,key):
        if self.screen and not self.busy:
            self.release()
            self.screen.key(key)

    def install(self):
        if not self.screen or self.busy:return
        path=filedialog.askopenfilename(filetypes=[('Application Android','*.apk')])
        if not path:return
        if not messagebox.askyesno('Installer sur Android',f"Installer {Path(path).name} dans le profil {self.choice} ?\nChoisis uniquement une source de confiance."):return
        def done(name):
            self.state.configure(text='●  Connecté',fg=MINT)
            self.note('Installation terminée. '+name)
        self.work(lambda:install_apk(self.info,path),done,'Installation en cours…')

    def frame(self):
        stream=self.screen
        if not stream:return
        if stream.error:
            self.state.configure(text='●  Flux interrompu',fg=RED)
            self.note(stream.error,True)
            self.release()
            return
        data=stream.latest()
        if not data:return
        seq,w,h,rgb,age=data
        if seq==self.last_seq:return
        self.last_seq=seq
        cw,ch=self.canvas.winfo_width()-2,self.canvas.winfo_height()-2
        if min(cw,ch)<1:return
        native=self.info
        v=Viewport.fit(cw,ch,native['width'],native['height'])
        self.viewport=Viewport(v.left+1,v.top+1,v.width,v.height,native['width'],native['height'])
        im=Image.frombytes('RGB',(w,h),rgb)
        if im.size!=(v.width,v.height):im=im.resize((v.width,v.height),Image.Resampling.BILINEAR)
        pic=ImageTk.PhotoImage(im,master=self.canvas)
        self.canvas.coords(self.img,v.left+1,v.top+1)
        self.canvas.itemconfigure(self.img,image=pic)
        self.pic=pic
        self.stats.configure(text=f"{stream.fps:.1f} images/s   ·   {age:.0f} ms")
        self.transfer.configure(text=f"{stream.transport}   /   {w} × {h}")

    def tick(self):
        try:
            while not self.events.empty():
                kind,callback,value=self.events.get_nowait()
                if kind=='note':
                    self.note(value)
                    continue
                self.busy=False
                if kind=='done':
                    callback(value)
                    if self.closing and not self.info:return
                else:
                    self.closing=False
                    self.note(value,True)
                self.update_controls()
                if kind=='error':self.state.configure(text='●  Vérifier',fg=RED)
            self.frame()
        except Exception as e:
            self.note(e,True)
            self.update_controls()
        self.root.after(16 if self.screen else 100,self.tick)

    def on_close(self):
        if self.busy:
            self.note('Attendre la fin de l’opération en cours.')
            return
        if self.info:
            answer=messagebox.askyesnocancel('Fermer ArenaLab Emu','Arrêter aussi l’appareil Android ?\nNon le laissera en arrière-plan.')
            if answer is None:return
            if answer:
                self.closing=True
                self.toggle()
                return
        self.release()
        self.detach()
        self.root.destroy()

def main():
    root=tk.Tk()
    App(root)
    root.mainloop()

if __name__=='__main__':main()
