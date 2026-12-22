# Construire le moteur Windows x64

La version locale ArenaLab 410001 associe le cœur Android Emulator 37.4.4, le moteur graphique gfxstream et les bibliothèques de la même compilation. Le lanceur Google 37.3.10, les outils annexes et l’image Android AOSP restent nécessaires. Le SDK de référence est conservé séparément.

## Préparer Windows

Utiliser un dossier court dédié à la compilation sur un volume NTFS. Le fichier [projects.json](projects.json) fixe les 44 révisions de travail des projets du [manifeste Android Emulator](https://android.googlesource.com/platform/manifest/+/2692acc620f6563b21995540656674faeb536cdc/default.xml). Chaque champ `repo` désigne un dépôt de `https://android.googlesource.com/`. Extraire le commit indiqué dans le sous-dossier `path`, sans conversion des fins de ligne. Pour les précompilés, les motifs `sparse` définissent la partie utile de l’arbre. La liste ne contient aucun binaire.

La [procédure Windows amont](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/android/docs/WINDOWS-DEV.md) décrit les outils. Les prérequis locaux testés sont Visual Studio 2022 Build Tools avec MSVC 14.44 x64, Windows SDK 10.0.26100.0, DIA, ATL x64, JDK 17, Python 3.13 et Clang Android r596125. Le dossier `atl` à la racine de l’arbre permet aussi d’utiliser les en-têtes et bibliothèques ATL de Visual Studio hors de son répertoire global. Les cibles choisies ne nécessitent pas la construction de l’utilitaire de diagnostic DISM.

Depuis la racine de l’arbre source, créer l’environnement Python du compilateur si nécessaire.

```powershell
python -m venv py
.\py\Scripts\python.exe -m pip install -r "$Emu\native\build-requirements.txt"
```

`$Emu` doit désigner ce dépôt et `$Jdk` le dossier du JDK. Vérifier la résolution des liens symboliques avant de compiler. Windows peut les avoir extraits comme des fichiers contenant le nom de la cible. Dans la copie locale, les fichiers de Clang et QEMU utilisent des liens physiques et les répertoires des jonctions NTFS. Aucun changement de stratégie Windows n’est nécessaire.

## Construire

Sur un arbre déjà configuré, la commande suivante vérifie les révisions sans modifier les sources.

```powershell
python "$Emu\native\rebuild.py" . --check
```

Lors du premier passage sur une copie de travail neuve, ajouter `--apply --configure` à la commande ci-dessous. Ne pas réappliquer les deux correctifs sur un arbre déjà préparé. Pour une compilation incrémentale, conserver le dossier `out` et utiliser simplement la commande suivante.

```powershell
python "$Emu\native\rebuild.py" . --jdk $Jdk --jobs 8
```

Les cibles Ninja sont le cœur x86_64 sans interface Qt, gfxstream, android-emu-shared et image_converter. Le mode Release utilise les optimisations de production de l’amont. La compilation des autres architectures et des fenêtres Qt est écartée. Le code modifié dans le service d’émulation implémente [les mesures de capture](README.md) et [l’attente commune des événements](MMAP-Events.md).

## Intégrer et revenir au SDK

Avec l’appareil arrêté, le premier assemblage crée un dossier privé sous `local/engines/arena-410001`. Il refuse d’écraser une distribution antérieure. Il faut conserver tout le répertoire `out` jusqu’à l’assemblage, qui inclut les bibliothèques, en particulier le backend graphique compilé avec le même code.

```powershell
$python = "$Emu\local\venv\Scripts\python.exe"
& $python "$Emu\engine.py" --stage .\out\qemu\windows-x86_64\qemu-system-x86_64-headless.exe
& $python "$Emu\engine.py" --use arena-410001
```

Le choix est enregistré localement. Pour revenir au moteur Google, fermer Android et passer `--use sdk`. Une variable `ARENALAB_ENGINE` explicite a priorité pour la session. Le moteur et les bibliothèques sont vérifiés par empreinte avant chaque démarrage. La compilation de la machine locale, son manifeste et la validation de la mire sont distincts. Un nouvel assemblage doit être testé avant activation.

Les fichiers produits par les composants Google, QEMU et les tiers conservent leurs licences respectives. Cette procédure sert à une construction locale. Le dépôt ne fournit aucun exécutable.
