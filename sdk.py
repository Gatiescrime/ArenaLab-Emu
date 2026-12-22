"""Téléchargement explicite depuis les serveurs du fournisseur, sans copie dans Git."""
import argparse
import hashlib
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import zipfile

BUNDLES=[
    {
        "url": "https://dl.google.com/android/repository/platform-tools_r37.0.3-win.zip",
        "size": 8188601,
        "dest": "platform-tools",
        "sha256": "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d"
    },
    {
        "url": "https://dl.google.com/android/repository/emulator-windows_x64-16970787.zip",
        "size": 456613348,
        "dest": "emulator",
        "sha256": "d069eab462ea1da4a18e21b0887c4f95ea240ffba26a1760db056a6f1b0c0338"
    },
    {
        "url": "https://dl.google.com/android/repository/sys-img/android/x86_64-36_r02.zip",
        "size": 844217077,
        "dest": "system-images/android-36/default/x86_64",
        "sha256": "e1b9d9fb665001ef27b16e57d8762a2d54aec6bff617e17506edb8676667b9da"
    }
]
ROOT=Path(__file__).resolve().parent/'local'

def unpack(path,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp, zipfile.ZipFile(path) as z:
        staging=Path(tmp)/'sdk'
        top=None
        for item in z.infolist():
            parts=item.filename.split('/')
            if top is None:top=parts[0]
            if (not top or parts[0]!=top or '..' in parts or ':' in item.filename or
                chr(92) in item.filename or stat.S_ISLNK(item.external_attr>>16)):
                raise ValueError('Chemin inattendu')
            if item.is_dir():continue
            if len(parts)<2:raise ValueError('Arborescence incorrecte')
            p=staging.joinpath(*parts[1:])
            if not p.resolve().is_relative_to(staging.resolve()):raise ValueError('Dossier hors SDK')
            p.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as fi,p.open('xb') as fo:
                shutil.copyfileobj(fi,fo,1048576)
        if not (staging/'source.properties').is_file():raise ValueError('Paquet incomplet')
        staging.rename(dest)

def install():
    cache=ROOT/'cache'
    cache.mkdir(parents=True,exist_ok=True)
    for entry in BUNDLES:
        dest=ROOT/'sdk'/entry['dest']
        if (dest/'source.properties').is_file():continue
        if dest.exists():raise FileExistsError(dest)
        path=cache/entry['url'].split('/')[-1]
        print('Préparation de',path.name,flush=True)
        if not path.exists() or path.stat().st_size!=entry['size']:
            subprocess.run(['curl.exe','--fail','--location','--proto','=https','--retry','2',
                            '-o',str(path),entry['url']],check=True)
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=entry['sha256']:
                raise ValueError('SHA-256 incorrect pour '+path.name)
        unpack(path,dest)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--accept-sdk-license',action='store_true',required=True,
                   help='Confirmer avoir accepté https://developer.android.com/studio/terms')
    p.parse_args()
    install()
