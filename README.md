# ArenaLab Emu

Un environnement Android pour tester des applications et des jeux sur Windows. Une fenêtre, trois appareils virtuels persistants, un écran RGB et des commandes manuelles. Interface en français.

**Version 0.1.0 expérimentale** · [Licence MIT](LICENSE) · [Instrumentation native facultative](native/README.md)

## Architecture

ArenaLab utilise le moteur [Android Emulator](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/README.md) du SDK Google. Le programme Windows gère lui-même les profils, la durée de vie de l’appareil, la réception des images et les gestes. Il fonctionne sans lancer Android Studio. Le binaire de virtualisation et l’image Android AOSP sont téléchargés séparément sur le poste.

| Composant | Rôle |
|---|---|
| `runtime.py` | Création des profils Android 16, accélération matérielle WHPX, démarrage, contrôle d’identité et arrêt |
| `display.py` | Flux gRPC local authentifié, mémoire partagée Win32, repli sur RGB dans le flux et transmission manuelle des entrées |
| `session.py` | Mise à l’échelle de l’écran, exclusion des marges et installation d’un fichier APK choisi |
| `app.py` | Interface Tk, sélection de profil, barre de navigation Android et télémétrie de réception |
| `sdk.py` | Téléchargement des paquets épinglés depuis Google et contrôle des empreintes SHA-256 |
| `native/` | Correctif optionnel du service C++ de capture d’Android Emulator, sous licence Apache-2.0 |

## Installation Windows x64

Prérequis — PowerShell 7, Python 3.13 x64 avec Tcl/Tk, curl, virtualisation matérielle et [Windows Hypervisor Platform](https://developer.android.com/studio/run/emulator-acceleration). Un profil utilise quatre processeurs virtuels, 4 Gio de mémoire et une partition de données extensible de 8 Gio. Le premier démarrage peut prendre plusieurs minutes. Les autres applications du PC se partagent le CPU et le GPU avec l’appareil.

Cloner le dépôt dans un dossier court, puis consulter la [licence du SDK Android](https://developer.android.com/studio/terms). Exécuter la commande suivante uniquement après acceptation de cette licence.

```powershell
git clone https://github.com/Gatiescrime/ArenaLab-Emu.git
Set-Location ArenaLab-Emu
.\Installer.ps1 -LicenceSdkAcceptee
.\ArenaLab-Emu.cmd
```

Si le SDK est déjà présent, utiliser `.\Installer.ps1 -Sdk $env:ANDROID_HOME -LicenceSdkAcceptee` avec un chemin valide. L’installation de référence utilise Android Emulator 37.3.10, platform-tools 37.0.3 et l’image `system-images;android-36;default;x86_64` révision 2. Le fichier `emulator/lib/emulator_controller.proto` du SDK est nécessaire. Le code Python correspondant est généré localement.

## Utilisation

1. Choisir **Portrait** (1 080 × 1 920), **Paysage** (1 920 × 1 080) ou **Compact** (720 × 1 280). Un seul profil fonctionne à la fois. Chaque profil possède son propre stockage.
2. Cliquer sur **Démarrer**. Attendre la fin du démarrage à froid puis interagir avec l’écran Android. Cliquer pour toucher, glisser pour effectuer un balayage, utiliser Échap pour revenir en arrière et la touche Début pour rejoindre l’accueil.
3. **Installer un APK** permet de choisir un paquet Android local de confiance. L’utilisateur confirme le fichier et le profil. Ouvrir ensuite l’application dans Android.
4. **Arrêter** ferme le profil. Fermer la fenêtre propose de garder l’appareil en arrière-plan ou de l’arrêter. Les données persistent entre les sessions.

L’image AOSP fournie ne contient ni Play Store ni services Google. Cette première version vise les APK compatibles x86_64 ou indépendants de l’architecture. Elle utilise un contact tactile, sans audio. Les jeux qui imposent une autre orientation, exigent des composants propriétaires ou emploient du multitouch peuvent présenter des limites. Choisir le profil adapté avant le démarrage.

## Choix techniques

Le service de rendu AEMU expose [un flux RGB et un transport par mémoire partagée](https://android.googlesource.com/platform/hardware/google/aemu/+/d6b17627b7d2b33fb618fdbc732349759350eef0/protos/services/emulator-controller/emulator_controller.proto). Sous Windows, [l’implémentation amont](https://android.googlesource.com/platform/hardware/google/aemu/+/d6b17627b7d2b33fb618fdbc732349759350eef0/base/SharedMemory_win32.cpp) donne aux régions de mémoire nommées le préfixe `SHM_`. Le client crée une région privée temporaire, récupère le dernier rendu complet et redimensionne l’image pour l’interface. Le transport direct économise l’étape d’encodage vidéo. Une copie non atomique reste possible pendant l’écriture du rendu suivant.

La cadence indique les images reçues par le client. Le délai affiché estime l’âge de la trame à la lecture par l’interface, à partir de l’horodatage AEMU. Il ne couvre ni tout le dessin Android, ni la présentation physique du moniteur, ni un aller-retour tactile. Pour limiter le coût sur l’hôte, le flux est demandé avec au maximum 960 pixels sur le grand côté. Les coordonnées transmises correspondent aux pixels natifs de l’appareil.

Le client contrôle les ports et les processus de l’instance avant de la reprendre ou de l’arrêter. ADB utilise 5041, la console 5610, le transport Android 5611 et gRPC 8560 en local. Ne pas exposer ces ports à distance. Les données d’appareil, les liaisons générées et les dépendances restent dans `local/`, ignoré par Git. Une application installée dans Android peut avoir accès à Internet. Installer uniquement des APK fiables et respecter les conditions d’utilisation des applications.

## Vérification

```powershell
.\local\venv\Scripts\python.exe -B -X utf8 -m unittest discover -q
```

Le profil Portrait a fait l’objet d’un essai d’intégration sur matériel Windows avec Android 16 AOSP. Démarrage, chargement d’un APK de calibration, lecture de la mémoire partagée, trois touchers, accueil, vue des applications récentes et arrêt de l’appareil ont été observés. Les deux autres profils sont couverts par des tests de rendu synthétique. Le changement d’orientation forcé par une application et le repli vidéo sur un appareil qui refuse la mémoire partagée restent à vérifier.

Les tests hors ligne vérifient les conversions de coordonnées, les trois formats de fenêtre, l’identification des processus, la gestion des ports, les commandes tactiles, les échecs du flux et la validation des archives. Un bureau Windows avec Tk est nécessaire pour le test de la fenêtre. La [procédure C++](native/README.md) est indépendante. L’installateur standard utilise l’émulateur officiel, sans le correctif C++.

## Licence

Le code original de l’interface et du lanceur est sous [licence MIT](LICENSE). Le dossier `native/` contient un correctif séparé et son test sous [licence Apache-2.0](native/LICENSE-APACHE-2.0.txt). Les composants du SDK, QEMU, les images système et les dépendances conservent leurs licences respectives. Ce projet indépendant ne distribue pas leurs binaires.
