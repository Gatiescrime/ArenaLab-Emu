"""ArenaLab Emu v0.3.0 — hôte Windows pour l'émulateur Android."""
import argparse
from pathlib import Path
import queue
import threading
import time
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

class RenderBudget:
    """Throttle only presentation during sustained overload, never Android input."""
    def __init__(self):
        self.until = 0.
        self.slow = 0
        self.last = 0.

    def ready(self, now, pressed):
        return pressed or now >= self.until or now-self.last >= 1/30

    def record(self, start, end):
        self.last = start
        self.slow = min(6, self.slow+1) if end-start > .016 else max(0,self.slow-2)
        if self.slow >= 6:
            self.until = end+1.5


class App:
    view=False
    package=None

    def __init__(self,root,profile='portrait',*,view=False,package=None):
        self.root=root
        self.package=package
        self.view=view=view or package is not None
        if package is not None:
            self._solo_hidden=self._solo_paused=False
            self._epoch=self._misses=0
            self._end=threading.Event()
            self._probe=threading.Event()
        self._dismiss=False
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
        self.pic=self._back_pic=None
        self._resize_due=None
        self._active_until=self._stats_due=0.
        self.budget=RenderBudget()
        self._stream_error=''
        engine = runtime._config(profile)['engine']
        badge = 'SDK Google' if engine == 'sdk' else 'ArenaLab 410001'
        title=f'ArenaLab Emu   /   0.3.0   /   {badge}'
        if package is not None:title=f'{package}   /   {badge}'
        root.title(f'{title}   /   {profile.capitalize()}' if view else title)
        root.configure(bg=BG)
        if view:
            p=self.profiles[profile]
            w,h=Viewport.stream_size(root.winfo_screenwidth()-62,root.winfo_screenheight()-128,
                                     p['width'],p['height'])
            if package is not None:
                root.geometry(f'{w+2}x{h+2}')
                root.minsize(180,240)
            else:
                root.geometry(f'{max(360,w+2)}x{h+38}')
                root.minsize(360,250)
        else:
            root.geometry('%dx%d'%(min(1160,root.winfo_screenwidth()-60),min(850,root.winfo_screenheight()-90)))
            root.minsize(800,600)
        root.protocol('WM_DELETE_WINDOW',self.on_close)
        self.sidebar=s=tk.Frame(root,bg=SIDE,width=285)
        if not view:s.pack(side='left',fill='y')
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
        body.pack(side='right',fill='both',expand=True,padx=0 if view else 18,pady=0 if view else 14)
        bar=tk.Frame(body,bg=BG)
        if not view:bar.pack(fill='x',pady=(0,10))
        self.title=label(bar,'',16,BRIGHT,True)
        self.title.pack(side='left')
        nav=tk.Frame(body,bg=BG)
        if view:
            nav.configure(height=36)
            nav.pack_propagate(False)
            if package is None:nav.pack(side='bottom',fill='x')
            self.power=button(nav,'Arrêter',self.stop_view)
            self.power.configure(font=face(12,True),padx=6,pady=5,fg=RED)
            self.power.pack(side='right',padx=3)
        else:
            nav.pack(side='bottom',pady=(13,0))
        self.state=label(nav if view else bar,'●  Prêt',11 if view else 13,MINT,True)
        self.state.pack(side='right',padx=5 if view else 0)
        self.nav=[]
        for t,k in [('Retour','back'),('Accueil','home'),('Récents' if view else 'Applications','appswitch')]:
            b=button(nav,t,lambda key=k:self.key(key))
            if view:b.configure(font=face(12,True),padx=7,pady=5)
            b.pack(side='left',padx=2 if view else 4)
            self.nav.append(b)
        self.canvas=c=tk.Canvas(body,highlightthickness=1,highlightbackground=LINE,bg='#080f17')
        c.pack(fill='both',expand=True)
        c.bind('<Configure>',self.redraw)
        c.bind('<ButtonPress-1>',self.press)
        c.bind('<B1-Motion>',self.drag)
        c.bind('<ButtonRelease-1>',self.release)
        root.bind('<FocusOut>',lambda event:self.release() if event.widget==root else None)
        root.bind('<Escape>',lambda e:self.key('back'))
        if package is None:
            root.bind('<Home>',lambda e:self.key('home'))
        else:
            root.bind('<Unmap>',lambda e:self.visibility(e,False))
            root.bind('<Map>',lambda e:self.visibility(e,True))
        self.select(self.choice)
        self.tick()
        # runtime.start reprend uniquement l'appareil demandé après contrôle de
        # ses ports, de son processus, de son disque et du nom annoncé par ADB.
        if view:self.toggle()
        else:self.inspect_active()

    def visibility(self,event,visible):
        if event.widget is not self.root or self._solo_hidden == (not visible):return
        self._solo_hidden=not visible
        self._epoch+=1
        self._misses=0
        if not self.screen:return
        if visible:
            # Contrôler le premier plan avant d'accepter de nouvelles images.
            self._probe.set()
        else:
            self._pause_solo(True)

    def _pause_solo(self,paused):
        if not self.screen or self._solo_paused==paused:return
        self._solo_paused=paused
        if paused:
            self.release()
            self.canvas.itemconfigure(self.img,image='')
            self.viewport=self.pic=self._back_pic=self.last_seq=None
        else:
            self.budget=RenderBudget()
            self._active_until=time.monotonic()+.2
        self.screen.set_visible(not paused)

    def _monitor(self,info):
        while not self._end.is_set():
            self._probe.wait(4. if self._solo_hidden else 1.5)
            self._probe.clear()
            if self._end.is_set():return
            epoch=self._epoch
            try:present=self._foreground(info,self.package)
            except Exception:present=False
            self.events.put(('presence',epoch,present))

    def _presence(self,epoch,present):
        if not self.screen or self.closing or self._epoch!=epoch:return
        self._misses=0 if present else self._misses+1
        self._pause_solo(self._solo_hidden or not present)
        if self._misses>=2:
            self.root.after_idle(self.on_close)

    def _stop_owned(self,info):
        if info and info.get('started_here') and info.get('instance_pid'):
            runtime.stop(self.choice,expected_pid=info['instance_pid'])

    def stop_view(self):
        if self.busy:return
        self.closing=self.info is not None
        self.toggle()

    def watch_view(self,stream):
        """Après interruption du flux, fermer la vue dès que le profil disparaît."""
        if self.screen is not stream or not self.view:return
        try:
            runtime.discovery(self.choice)
        except (OSError,ValueError,RuntimeError):
            self.on_close()
            return
        self.root.after(750,lambda:self.watch_view(stream))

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
        if self.view and not self.screen:self.redraw()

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
                info=runtime.start(self.choice,log=lambda text:self.events.put(('note',None,text)))
                if self.package is not None and not self._dismiss:
                    try:
                        from single_app import launch, is_foreground
                        self._foreground=is_foreground
                        self.events.put(('note',None,f'Ouverture de {self.package}…'))
                        launch(info,self.package)
                    except Exception as exc:
                        reason=f'Ouverture impossible de {self.package}. {exc}'
                        try:self._stop_owned(info)
                        except Exception:
                            raise RuntimeError(reason+' Arrêt d’Android non confirmé.') from exc
                        raise RuntimeError(reason) from exc
                return info
            self.work(boot,self.attach,'Démarrage à froid. Le premier lancement peut prendre plusieurs minutes.')

    def attach(self,info):
        self.info=info
        p=self.profiles[self.choice]
        w,h=Viewport.stream_size(self.canvas.winfo_width()-2,self.canvas.winfo_height()-2,
                                 p['width'],p['height'])
        self._active_until=time.monotonic()+.15
        self._stats_due=0.
        self._stream_error=''
        self.screen=Display(info,w,h)
        if self.package is not None and self._solo_hidden:
            self._solo_paused=True
            self.screen.set_visible(False)
        self.screen.start()
        self.canvas.delete('all')
        self.img=self.canvas.create_image(0,0,anchor='nw')
        self.note('Clic pour toucher, glisser pour balayer. Échap pour revenir en arrière.')
        self.state.configure(text='●  Connexion' if self.view else '●  Connecté',fg=MINT)
        self.update_controls()
        if self.package is not None:
            threading.Thread(target=self._monitor,args=(info,),name='AEMU-application',daemon=True).start()

    def detach(self):
        if self.screen:self.screen.close()
        self.screen=None
        self.viewport=self.pic=self._back_pic=self.last_seq=None
        self._resize_due=None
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
        if self.screen:
            # Pendant le geste, réutiliser le flux courant. Un seul réabonnement
            # redimensionne ensuite le flux côté AEMU.
            self._resize_due=time.monotonic()+.18
            return
        c=self.canvas
        c.delete('all')
        w,h=c.winfo_width(),c.winfo_height()
        if min(w,h)<50:return
        if self.view:
            c.create_text(w//2,h//2,text=self.message['text'],width=w-40,justify='center',
                          fill=self.message['fg'],font=face(14))
            return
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
        if point and not self.pressed and self.screen.touch(*point,True):
            self._active_until=time.monotonic()+.15
            self.pressed=point

    def drag(self,e):
        if not self.pressed:return
        point=self.point(e,True)
        if point and point!=self.pressed and self.screen.touch(*point,True):
            self.pressed=point

    def release(self,e=None):
        if not self.pressed:return
        point=(self.point(e,True) if e else None) or self.pressed
        self.pressed=None
        if self.screen:
            self._active_until=time.monotonic()+.15
            self.screen.touch(*point,False)

    def key(self,key):
        if self.package is not None and (key!='back' or self._solo_paused):return
        if self.screen and not self.busy:
            self.release()
            self._active_until=time.monotonic()+.15
            self.screen.key(key)
            if self.package is not None:
                self.root.after(200,self._probe.set)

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
            if self._stream_error!=stream.error:
                self._stream_error=stream.error
                self.state.configure(text='●  Flux interrompu',fg=RED)
                self.note(stream.error,True)
                self.release()
                if self.view:self.root.after(200,lambda:self.watch_view(stream))
                if self.package is not None:
                    self.canvas.delete('all')
                    self.viewport=None
                    self.canvas.create_text(self.canvas.winfo_width()//2,self.canvas.winfo_height()//2,
                                            text=stream.error,fill=RED,width=self.canvas.winfo_width()-20)
            return
        if self.package is not None and self._solo_paused:return
        now=time.monotonic()
        native=self.info
        if self._resize_due is not None and now>=self._resize_due:
            self._resize_due=None
            cw,ch=self.canvas.winfo_width()-2,self.canvas.winfo_height()-2
            if min(cw,ch)>1:
                stream.resize(*Viewport.stream_size(cw,ch,native['width'],native['height']))
        data=stream.latest()
        if not data:return
        seq,w,h,rgb,age=data
        if not self.view and now>=self._stats_due:
            self._stats_due=now+.25
            self.stats.configure(text=f"{stream.fps:.1f} images/s   ·   {age:.0f} ms")
            self.transfer.configure(text=f"{stream.transport}   /   {w} × {h}")
        if seq==self.last_seq or not self.budget.ready(now,self.pressed is not None):return
        self._active_until=now+.15
        cw,ch=self.canvas.winfo_width()-2,self.canvas.winfo_height()-2
        if min(cw,ch)<1:return
        v=Viewport.for_frame(cw,ch,native['width'],native['height'],w,h)
        im=Image.frombytes('RGB',(w,h),rgb)
        if im.size!=(v.width,v.height):
            im=im.resize((v.width,v.height),Image.Resampling.BILINEAR)
        # Alterner deux surfaces Tk. Éviter la réallocation par trame et la
        # modification de l'image actuellement visible pendant le transfert.
        pic=self._back_pic
        if pic is not None and (pic.width(),pic.height())==im.size:
            pic.paste(im)
        else:
            pic=ImageTk.PhotoImage(im,master=self.canvas)
        viewport=Viewport(v.left+1,v.top+1,v.width,v.height,native['width'],native['height'])
        if viewport!=self.viewport:
            self.canvas.coords(self.img,viewport.left,viewport.top)
        self.canvas.itemconfigure(self.img,image=pic)
        self._back_pic,self.pic=self.pic,pic
        if self.view and self.viewport is None:
            self.state.configure(text='●  Connecté',fg=MINT)
        self.viewport=viewport
        self.last_seq=seq
        self.budget.record(now,time.monotonic())

    def tick(self):
        try:
            while not self.events.empty():
                kind,callback,value=self.events.get_nowait()
                if kind=='note':
                    self.note(value)
                    continue
                if kind=='presence':
                    self._presence(callback,value)
                    continue
                self.busy=False
                if self.view and self._dismiss:
                    if self.package is not None and kind=='done' and value:
                        self.info=value
                        self._dismiss=False
                        self.root.after_idle(self.on_close)
                        continue
                    self.root.destroy()
                    return
                if kind=='done':
                    callback(value)
                    if self.closing and not self.info:return
                else:
                    if self.package is not None and self.closing:
                        self.info=None
                        self.root.deiconify()
                    self.closing=False
                    self.note(value,True)
                self.update_controls()
                if kind=='error':self.state.configure(text='●  Vérifier',fg=RED)
            # Keep the latest frame available for control without repainting a hidden window.
            if self.root.winfo_ismapped():
                self.frame()
            elif self.screen and self.screen.error:
                self.frame()
        except Exception as e:
            self.note(e,True)
            self.update_controls()
        # Le délai de Tk s'ajoute au temps de rendu. Raccourcir l'attente tant
        # que l'écran bouge et la relâcher quand le contenu devient statique.
        active=self.pressed is not None or time.monotonic()<self._active_until
        delay=(1 if active else 12) if self.screen else 100
        if self.pressed is None and time.monotonic()<self.budget.until:delay=max(delay,5)
        self.root.after(delay if self.root.winfo_ismapped() else 100,self.tick)

    def on_close(self):
        if self.package is not None:
            if self.closing:return
            self._end.set()
            self._probe.set()
            self.root.withdraw()
            if self.busy:
                self._dismiss=True
                return
            self.release()
            self.detach()
            info=self.info
            if info and info.get('started_here') and info.get('instance_pid'):
                self.closing=True
                self.work(lambda:self._stop_owned(info),self.stopped,'Arrêt d’Android…')
            else:
                self.root.destroy()
            return
        if self.view:
            # La croix détache uniquement le visuel. Laisser une éventuelle
            # opération du lanceur finir avant de détruire la boucle Tk.
            if self.busy:
                self._dismiss=True
                self.root.withdraw()
                return
            self.release()
            self.detach()
            self.root.destroy()
            return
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

def main(argv=None):
    parser=argparse.ArgumentParser(description='Ouvrir ArenaLab Emu')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--view',action='store_true',help='Ouvrir uniquement l’écran et les commandes Android')
    mode.add_argument('--app',metavar='PACKAGE',help='Ouvrir une application seule dans sa fenêtre')
    parser.add_argument('--profile',choices=runtime.profiles(),help='Profil Android à afficher')
    args=parser.parse_args(argv)
    if args.app is not None and not args.app.strip():parser.error('Paquet Android manquant')
    root=tk.Tk()
    if args.app is not None:App(root,args.profile or 'play',package=args.app)
    else:App(root,args.profile or 'portrait',view=args.view)
    root.mainloop()

if __name__=='__main__':main()
