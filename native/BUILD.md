# Construire le moteur Windows x64

La version ArenaLab 410001 associe Android Emulator 37.4.4, gfxstream et les bibliothèques de la même compilation. L’assemblage utilise le lanceur du SDK Google 37.3.10, ses outils annexes et une image Android AOSP installés séparément. Le SDK de référence reste intact.

## Préparer un nouveau PC

1. Installer Git pour Windows, Python 3.13 x64 et Visual Studio 2022 Build Tools avec MSVC x64, Windows SDK, DIA et ATL x64. La machine de référence utilise MSVC 14.44, le SDK 10.0.26100.0 et un JDK 17 x64. Un JDK portable convient. La [procédure amont](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/android/docs/WINDOWS-DEV.md) couvre aussi des cibles non construites ici. La cible de diagnostic DISM reste exclue.
2. Préparer un dossier **vide, court et sans espaces** sur un volume NTFS local disposant de plusieurs dizaines de Go libres. Le placer en dehors du dépôt public pour garder les sources tierces et les produits de compilation sur ce PC.
3. Depuis la racine du dépôt ArenaLab Emu, adapter ces chemins et lancer la préparation.

```powershell
$Emu = (Get-Location).Path
$Tree = 'D:\ae'
$Jdk = 'D:\jdk17'
python -B "$Emu\native\prepare.py" $Tree --jdk $Jdk --fetch --jobs 3
```

En l’absence d’ATL avec MSVC 14.44, l’option explicite `--local-atl` autorise le téléchargement de deux archives VSIX Microsoft via `curl.exe`. Le script contrôle leurs empreintes SHA-256, puis extrait uniquement les fichiers ATL sous `$Tree\atl`. Utiliser cette option si votre licence Visual Studio autorise ces composants. Avec une autre version de MSVC, ajouter ATL dans Visual Studio.

### Ce que fait la préparation

- [projects.json](projects.json) fixe les 44 commits du [manifeste Android Emulator](https://android.googlesource.com/platform/manifest/+/2692acc620f6563b21995540656674faeb536cdc/default.xml) retenus pour ce moteur. Git récupère chaque commit par son identifiant sur Android Git, en historique superficiel. Cinq dépôts utilisent une extraction partielle, dont Clang Android r596125.
- Le script crée `py` dans le dossier dédié et y installe les versions de [build-requirements.txt](build-requirements.txt), dont CMake et Ninja. Ces versions sont fixées, les roues Python ne sont pas verrouillées par empreinte. Les commandes Git utilisent leurs propres paramètres. La configuration globale, le mode développeur et les protections du système restent inchangés.
- Les 39 liens de QEMU et 15 de Clang requis par cette extraction sont matérialisés par des liens physiques NTFS. Les cibles sont lues dans les objets Git des révisions sélectionnées. Un fichier témoin modifié est refusé. Git peut ensuite signaler ces liens physiques comme modifiés. Ne pas éditer ces alias, ils partagent leur contenu avec le fichier cible.
- Une nouvelle invocation de `--fetch` peut reprendre un dépôt initialisé dont la récupération a échoué avant l’extraction. Le script refuse un autre commit ou un dossier déjà occupé sans son marqueur. Si une extraction est interrompue au milieu de l’écriture de l’arbre de travail, utiliser un nouveau dossier vide. Un fichier `.arena-prepare.lock` indique une préparation en cours ou interrompue brutalement.

### Contrôler sans télécharger

```powershell
python -B "$Emu\native\prepare.py" $Tree --jdk $Jdk --check
python -B -m unittest tests.test_native_prepare
```

Le contrôle hors ligne vérifie les origines Git, les commits, les motifs d’extraction, les fichiers suivis manquants, les liens, l’environnement et plusieurs précompilés essentiels. Il accepte aussi les miroirs Git locaux rattachés aux mêmes origines lors du contrôle. Il ne garantit pas l’absence de modifications du contenu de chaque fichier. Les tests emploient des dépôts temporaires avec un commit plus récent que celui demandé, sans accès à Android ni à Internet.

## Compiler

Sur un arbre neuf, appliquer une fois les deux correctifs et configurer Ninja.

```powershell
python -B "$Emu\native\rebuild.py" $Tree --jdk $Jdk --apply --configure --jobs 4
```

Pour une reprise après application des correctifs, omettre `--apply`. Garder `--configure` si la configuration était incomplète. Pour une compilation incrémentale après configuration réussie, conserver le dossier `out` et exécuter la commande suivante.

```powershell
python -B "$Emu\native\rebuild.py" $Tree --jdk $Jdk --jobs 4
```

Le script configure l’environnement MSVC dans le processus de compilation et crée au besoin la jonction NTFS des en-têtes `asm`. Les cibles Ninja sont le cœur x86_64 sans interface Qt, gfxstream, android-emu-shared et image_converter. Le mode Release utilise les optimisations de production de l’amont. Le service d’émulation implémente [les mesures de capture](README.md) et [l’attente commune des événements](MMAP-Events.md).

## Intégrer et revenir au SDK

Suivre d’abord [l’installation d’ArenaLab Emu](../README.md) pour disposer du SDK et de l’environnement local. Arrêter l’appareil. Le premier assemblage crée un dossier privé sous `local/engines/arena-410001` et refuse d’écraser une distribution antérieure. Conserver le répertoire `out` jusqu’à l’assemblage pour inclure les bibliothèques de la même compilation.

```powershell
$python = "$Emu\local\venv\Scripts\python.exe"
& $python "$Emu\engine.py" --stage "$Tree\out\qemu\windows-x86_64\qemu-system-x86_64-headless.exe"
& $python "$Emu\engine.py" --use arena-410001
```

Tester le démarrage et le rendu sur une application de calibration. Pour revenir au moteur Google, fermer Android et passer `--use sdk`. Une variable `ARENALAB_ENGINE` explicite a priorité pour la session. Le moteur et les bibliothèques sont vérifiés par empreinte avant chaque démarrage.

Cette procédure permet une construction locale. Les composants Google, QEMU et les tiers conservent leurs licences respectives. Le dépôt ne fournit aucun exécutable.
