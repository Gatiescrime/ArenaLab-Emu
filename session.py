"""Coordonnées de l'écran et session Android de la fenêtre ArenaLab."""
from dataclasses import dataclass
from pathlib import Path
import subprocess as sp


@dataclass(frozen=True)
class Viewport:
    left: int
    top: int
    width: int
    height: int
    native_w: int
    native_h: int

    @classmethod
    def fit(cls, w, h, native_w, native_h):
        if min(w,h,native_w,native_h)<=0:
            raise ValueError("Écran de taille nulle")
        scale=min(w/native_w,h/native_h)
        x,y=max(1,round(scale*native_w)),max(1,round(scale*native_h))
        return cls((w-x)//2,(h-y)//2,x,y,native_w,native_h)

    def convert(self,x,y,*,clamp=False):
        x-=self.left
        y-=self.top
        if not clamp and not (0<=x<self.width and 0<=y<self.height):
            return None
        def px(n,src,dst):
            return min(dst-1,max(0,round(n*(dst-1)/max(1,src-1))))
        return px(x,self.width,self.native_w),px(y,self.height,self.native_h)


def install_apk(info, apk):
    """Installer uniquement le fichier choisi, sans autorisations attribuées d'office."""
    path=Path(apk).resolve(strict=True)
    if not path.is_file() or path.suffix.lower()!='.apk':
        raise ValueError("Sélectionne un fichier APK.")
    if not info.get("booted") or not info.get("running"):
        raise RuntimeError("Appareil inactif.")
    if info['adb']!=5041 or info['serial']!='emulator-5610':
        raise RuntimeError("Appareil hors du profil dédié.")
    adb=Path(info['sdk'])/'platform-tools'/'adb.exe'
    args=[str(adb),'-P',str(info['adb']),'-s',info['serial']]
    def run(*cmd):
        return sp.run(args+list(cmd),stdin=sp.DEVNULL,capture_output=True,
                      encoding='utf8',errors='replace',timeout=120,
                      creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
    check=run('emu','avd','name')
    if check.returncode or info['avd'] not in check.stdout.splitlines():
        raise RuntimeError("L'identité de l'appareil a changé.")
    res=run('install','--no-incremental',str(path))
    if res.returncode or 'Success' not in res.stdout.splitlines():
        lines=(res.stderr+'\n'+res.stdout).strip().splitlines()
        reason=next((x for x in lines if 'Failure' in x or 'Error' in x or 'failed' in x),'Installation refusée')
        raise RuntimeError(reason[-220:])
    return path.name
