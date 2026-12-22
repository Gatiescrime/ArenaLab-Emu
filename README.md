# ArenaLab Emu

Un environnement Android pour tester des applications et des jeux sur Windows. Une fenêtre, quatre profils persistants, un écran RGB et des commandes locales. Interface en français.

**Version 0.3.0 expérimentale** · [Licence MIT](LICENSE) · [Instrumentation native facultative](native/README.md)

## Démarrage rapide

1. Sur Windows x64, préparer PowerShell 7, Python 3.13 x64 avec Tcl/Tk, curl, la virtualisation et Windows Hypervisor Platform.
2. Télécharger le [ZIP v0.3.0](https://github.com/Gatiescrime/ArenaLab-Emu/archive/refs/tags/v0.3.0.zip), le décompresser dans un dossier court et lancer **Installer.cmd**. Lire la licence du SDK Android avant de confirmer. L’installation complète télécharge environ 3,2 Go d’archives Android en plus des dépendances Python. Prévoir de la place pour les images décompressées et les données des profils.
3. **Vue-Play.cmd** ouvre Android avec le Play Store. **ArenaLab-Emu.cmd** donne accès aux quatre profils, aux réglages de la fenêtre et à l’installation d’un APK local. Les applications, sauvegardes et comptes restent sur chaque ordinateur.

Le moteur officiel du SDK est utilisé sur un PC neuf. Le [guide de compilation locale](native/BUILD.md) permet ensuite de reconstruire le moteur ArenaLab 410001 à partir des 44 révisions épinglées. Aucun binaire Android ou jeu n’est inclus.

## Une seule application à l’écran

Pour une application déjà installée, remplacer l’identifiant dans cette commande.

```powershell
.\local\venv\Scripts\python.exe -B -X utf8 app.py --profile play --app com.exemple.application
```

La fenêtre attend la confirmation du premier plan, masque les commandes de téléphone et suit l’application sélectionnée. Échap envoie Retour. Réduire la fenêtre suspend le flux de ce client et libère ses images. Android continue à tourner. Fermer la fenêtre arrête uniquement le profil créé par ce lancement. Un profil déjà actif est conservé. Un arrêt brutal du processus Windows peut laisser le profil en cours.

Le contrôle périodique du premier plan peut laisser apparaître brièvement une transition ou une boîte de dialogue. Après deux absences consécutives, la fenêtre se ferme. Il ne s’agit pas d’un verrouillage Android. Pour autoriser une demande système ou changer d’application, utiliser la vue complète.

**Clash-Royale.cmd** cible le paquet installé sur Play. La version 17.456.261206 testée quitte au chargement natif sur l’image Android 16 de référence, avec les deux moteurs. Ce raccourci ne télécharge aucun jeu et la compatibilité n’est pas acquise.

## Vue compacte et contrôle

Lancer `Vue.cmd` pour ouvrir l’écran Android en portrait. La croix détache la vue et laisse Android tourner. Le bouton **Arrêter** ferme aussi l’appareil. `ArenaLab-Emu.cmd` conserve le choix des profils, la télémétrie et l’installation d’APK. Le titre indique le moteur sélectionné.

Le client `control.py` accepte un objet JSON par ligne sur l’entrée standard et renvoie un objet par ligne. Le processus réutilise le canal gRPC local et vérifie l’appareil à chaque commande. Il ne crée pas de service réseau supplémentaire. Les actions disponibles sont `status`, `start`, `stop`, `view`, `frame`, `tap`, `swipe`, `key`, `launch` et `install`. La vue en direct utilise le flux vidéo. Seule la demande explicite `frame` produit un PNG ponctuel en mémoire. Éviter les écrans de saisie confidentiels. Ne pas piloter simultanément le doigt depuis deux clients.

```powershell
'{"action":"status","profile":"portrait"}' | .\local\venv\Scripts\python.exe -B -X utf8 -u control.py
```

Les gestes utilisent les coordonnées natives de l’appareil, avec l’origine en haut à gauche. Un toucher attend `x,y`. Un balayage ajoute `x2,y2,ms`. Les touches disponibles sont `home`, `back` et `appswitch` via le champ `key`. Le lancement d’une application prend un identifiant `package` et l’installation un chemin absolu Windows `path`. Chaque commande porte sur le profil indiqué. Un acquittement gRPC confirme le transport. Vérifier l’effet dans l’application avant de répéter un geste.

## Réglages

- Le [guide de compilation](native/BUILD.md) décrit le moteur local et le retour au SDK. L’installation standard conserve le SDK. Le choix du moteur compilé demande une distribution locale vérifiée.
- `ARENALAB_UNARY_INPUT=1` force les commandes unitaires dans la fenêtre. Le flux persistant est activé par défaut. Les mouvements consécutifs peuvent être regroupés.
- `ARENAEMU_MMAP_EVENTS=0` désactive le regroupement natif des événements de rendu et de rotation dans le moteur local.
- `ARENALAB_HZ` accepte 60, 90 ou 120 pour le démarrage suivant. Le débit réellement observé dépend de la charge de la machine, de l’application et de son orientation.
- La fenêtre adapte la taille du flux à sa surface visible. Si aucune première image ne parvient en cinq secondes, le client essaie le transport RGB gRPC. Le délai s’arrête dès qu’un premier rendu est disponible.

## Architecture

ArenaLab utilise le moteur [Android Emulator](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-main-dev/README.md) du SDK Google. Le programme Windows gère lui-même les profils, la durée de vie de l’appareil, la réception des images et les gestes. Il fonctionne sans lancer Android Studio. Le binaire de virtualisation et les images Android sont téléchargés séparément sur le poste.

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
git clone --branch v0.3.0 https://github.com/Gatiescrime/ArenaLab-Emu.git
Set-Location ArenaLab-Emu
.\Installer.ps1 -LicenceSdkAcceptee -Play
.\ArenaLab-Emu.cmd
```

Pour limiter l’installation au profil Play, remplacer `-Play` par `-PlayOnly`. Sans ces options, seuls les profils AOSP sont préparés. Le profil Play utilise l’image Google Play Android 16 révision 7. Le sélecteur conserve les quatre profils même si une seule image a été installée.

`-Archives` accepte un dossier contenant les ZIP Google sous leurs noms d’origine. `-PlayArchive` permet de désigner son ZIP séparément. `-Offline` coupe les téléchargements de l’installateur et nécessite aussi toutes les roues Python dans le dossier des archives, ou des dépendances déjà installées. L’installateur vérifie les tailles et empreintes des ZIP avant extraction. Les fichiers d’un SDK existant sont contrôlés sans nouvelle extraction.

Si le SDK est déjà présent, utiliser `.\Installer.ps1 -Sdk $env:ANDROID_HOME -LicenceSdkAcceptee` avec un chemin valide. L’installation de référence utilise Android Emulator 37.3.10, platform-tools 37.0.3 et l’image `system-images;android-36;default;x86_64` révision 2. Le fichier `emulator/lib/emulator_controller.proto` du SDK est nécessaire. Le code Python correspondant est généré localement.

## Utilisation

1. Choisir **Portrait** (1 080 × 1 920), **Paysage** (1 920 × 1 080), **Compact** ou **Play** (720 × 1 280). Un seul profil fonctionne à la fois. Chaque profil possède son propre stockage.
2. Cliquer sur **Démarrer**. Attendre la fin du démarrage à froid puis interagir avec l’écran Android. Cliquer pour toucher, glisser pour effectuer un balayage, utiliser Échap pour revenir en arrière et la touche Début pour rejoindre l’accueil.
3. **Installer un APK** permet de choisir un paquet Android local de confiance. L’utilisateur confirme le fichier et le profil. Ouvrir ensuite l’application dans Android.
4. **Arrêter** ferme le profil. Fermer la fenêtre propose de garder l’appareil en arrière-plan ou de l’arrêter. Les données persistent entre les sessions.

L’image AOSP ne contient ni Play Store ni services Google. Cette version vise les APK compatibles x86_64 ou indépendants de l’architecture. Elle utilise un contact tactile, sans audio. Les jeux qui imposent une autre orientation, exigent des composants propriétaires ou emploient du multitouch peuvent présenter des limites. Choisir le profil adapté avant le démarrage.

## Choix techniques

Le service de rendu AEMU expose [un flux RGB et un transport par mémoire partagée](https://android.googlesource.com/platform/hardware/google/aemu/+/d6b17627b7d2b33fb618fdbc732349759350eef0/protos/services/emulator-controller/emulator_controller.proto). Sous Windows, [l’implémentation amont](https://android.googlesource.com/platform/hardware/google/aemu/+/d6b17627b7d2b33fb618fdbc732349759350eef0/base/SharedMemory_win32.cpp) donne aux régions de mémoire nommées le préfixe `SHM_`. Le client crée une région privée temporaire, récupère le dernier rendu disponible et redimensionne l’image pour l’interface. Le transport direct économise l’étape d’encodage vidéo. Une copie non atomique reste possible pendant l’écriture du rendu suivant.

La cadence indique les images reçues par le client. Le délai affiché estime l’âge de la trame à la lecture par l’interface, à partir de l’horodatage AEMU. Il ne couvre ni tout le dessin Android, ni la présentation physique du moniteur, ni un aller-retour tactile. Pour limiter le coût sur l’hôte, le flux est demandé avec au maximum 960 pixels sur le grand côté. Les coordonnées transmises correspondent aux pixels natifs de l’appareil.

Le client contrôle les ports et les processus de l’instance avant de la reprendre ou de l’arrêter. ADB utilise 5041, la console 5610, le transport Android 5611 et gRPC 8560 en local. Ne pas exposer ces ports à distance. Les données d’appareil, les liaisons générées et les dépendances restent dans `local/`, ignoré par Git. Une application installée dans Android peut avoir accès à Internet. Installer uniquement des APK fiables et respecter les conditions d’utilisation des applications.

## Vérification

```powershell
.\local\venv\Scripts\python.exe -B -X utf8 -m unittest discover -q
```

Le profil Portrait a fait l’objet d’un essai d’intégration sur matériel Windows avec Android 16 AOSP. Démarrage, chargement d’un APK de calibration, lecture de la mémoire partagée, trois touchers, accueil, vue des applications récentes et arrêt de l’appareil ont été observés. Le profil Play a été testé en fenêtre mono-application sur une mire Android avec deux réductions, deux reprises et un arrêt automatique. Compact et Paysage sont couverts par des tests de rendu synthétique. Le changement d’orientation forcé par une application et le repli vidéo sur un appareil qui refuse la mémoire partagée restent à vérifier.

Les tests hors ligne vérifient les conversions de coordonnées, les trois formats de fenêtre, l’identification des processus, la gestion des ports, les commandes tactiles, les échecs du flux et la validation des archives. Un bureau Windows avec Tk est nécessaire pour le test de la fenêtre. La [procédure C++](native/README.md) est indépendante. L’installateur standard utilise l’émulateur officiel, sans le correctif C++.

## Licence

Le code original de l’interface et du lanceur est sous [licence MIT](LICENSE). Le dossier `native/` contient deux correctifs et leurs tests sous [licence Apache-2.0](native/LICENSE-APACHE-2.0.txt). Les composants du SDK, QEMU, les images système et les dépendances conservent leurs licences respectives. Ce projet indépendant ne distribue pas leurs binaires.
