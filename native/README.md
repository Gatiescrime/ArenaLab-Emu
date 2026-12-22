# Mesurer le service vidéo natif d’Android Emulator

[Correctif C++](0001-stream-stats.patch) · [Test reproductible](test_patch.py) · [Source AEMU épinglée](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/)

**Ce correctif nécessite une recompilation de l’émulateur.** Les mesures prises avec Android Emulator 37.3.10, build 16970787 du SDK, ne bénéficient pas de ce code. La révision testée pour l’application du correctif est `6903ee982ca2367a4610f78a8c6a0c91bcab92e1`, instantané QEMU Android 17187113.

## À quoi sert ce changement ?

Une image peut tarder à arriver parce que le serveur prépare les pixels trop lentement ou parce qu’il reste bloqué pendant l’écriture gRPC. Le code amont mesure une durée commune à ces deux opérations. Le correctif les sépare et compte les notifications que le serveur traite ensemble. La mesure est indépendante du jeu, du pilote et des applications Android.

Dans [EmulatorService.cpp](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/android/android-grpc/services/emulator-controller/server/src/android/emulation/control/EmulatorService.cpp), `streamScreenshot` attend les notifications de rendu et de capteurs. La ligne 889 déclenche une capture si une notification arrive ou si le flux démarre. Le compteur `seq` augmente du nombre de notifications de rendu. Un changement de capteur peut produire une image sans incrément. Dans `getScreenshot`, l’horodatage hôte `timestampUs` est attribué avant la copie des pixels. Pour MMAP, le serveur utilise la région du client. L’image ne contient donc pas nécessairement les pixels dans le message gRPC.

Le correctif ajoute `ArenaEmuStreamStats.h` dans le même dossier que le service. Un compteur par RPC produit une seule ligne sur la sortie d’erreur du processus hôte à la fin du flux. Le constructeur ne s’exécute que si la variable hôte `ARENAEMU_STREAM_STATS` vaut exactement `1`. Sans activation, le service conserve les mêmes appels de mesure de temps qu’en amont. Le protocole, l’authentification, les contrôles de taille de mémoire, les données des images et le comportement des entrées restent inchangés. Aucun chemin, jeton, nom d’application ou contenu d’image n’est inclus dans cette ligne.

| Champ | Interprétation |
|---|---|
| `v`, `display`, `format`, `mmap` | Version du format de sortie, écran et format demandés, transport mémoire partagée actif ou non |
| `attempts`, `events` | Nombre d’appels de capture et somme des notifications de rendu traitées |
| `coalesced` | Somme des notifications au-delà de la première dans chaque lot. Ce compte ne permet pas de déduire le nombre exact d’images perdues par l’application. |
| `preconditions` | Tentatives aboutissant à `FAILED_PRECONDITION`, par exemple écran sans nouvelle image ou mémoire trop petite |
| `writes`, `empty`, `write_errors` | Écritures gRPC réussies, dont les réponses de largeur nulle, et échecs d’écriture |
| `prepare_us`, `prepare_peak_us` | Somme et maximum du temps avant écriture pour les réponses écrites avec succès. Inclut capture, transformations et gestion de la mémoire, après attente des événements. |
| `write_us`, `write_peak_us` | Somme et maximum du temps passé dans l’écriture synchrone pour ces mêmes réponses. Le retour de l’API ne garantit pas la réception ni la présentation par le client. |

Si `writes > 0`, calculer les moyennes en divisant chacune des sommes par `writes`. Les maxima ne sont pas des percentiles. Les échecs de capture, les annulations et certaines images vides peuvent rendre `attempts` supérieur à la somme des écritures et préconditions. Comparer les modes avec la même application de calibration, une seule requête active par essai et le même format de pixels. Conserver en parallèle des mesures au niveau du client.

## Vérification sans reconstruire Android Emulator

Les vérifications nécessitent Python 3, Git et un compilateur C++17. Sous Windows, le script recherche MSVC x64 via Visual Studio Build Tools. Sous Linux, il appelle `c++`. Exécuter les commandes depuis `native`.

```powershell
python -B -X utf8 test_patch.py --check-only
python -B -X utf8 test_patch.py
```

Le chemin implicite est `local/sources/external/qemu` à la racine du dépôt. L’option `--qemu` accepte un autre arbre propre à la révision épinglée. Le premier mode contrôle la révision, l’absence de modifications et l’application à blanc avec `git apply --check --whitespace=error`. Le second applique le correctif à une copie temporaire du fichier, compile et exécute le compteur C++ isolé, puis supprime cette copie temporaire. Aucune modification du dépôt amont.

Vérifié sur ce poste avec MSVC 14.44 x64, C++17, niveau d’avertissements 4 et avertissements traités comme erreurs. Le test vérifie deux lignes synthétiques de quinze champs chacune, dont la gestion d’un flux sans compteur, les notifications regroupées, les tentatives sans image disponible, l’écriture vide, l’échec d’écriture, la non-régression des durées et un compteur dépassant 32 bits. Le test n’établit pas que le service complet se compile ni que les durées sont exactes en exécution réelle.

## Intégration

La [procédure Windows](BUILD.md) reprend les deux correctifs et le moteur graphique de la même révision. Voir aussi le [second correctif natif](MMAP-Events.md).

La [procédure Windows du projet amont](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/android/docs/WINDOWS-DEV.md) suppose un arbre de construction complet. Prévoir les dépendances du manifeste, les outils Windows, les composants ATL et MFC, les en-têtes DISM de l’ADK et la gestion des liens symboliques.

Dans un arbre **distinct** de construction Windows avec ces dépendances et cette révision, définir `$sourceQemu` comme chemin de son sous-dossier `external/qemu`. Depuis `native`, appliquer le correctif une seule fois après contrôle.

```powershell
$patch = (Resolve-Path .\0001-stream-stats.patch).Path
python -B -X utf8 test_patch.py --check-only --qemu $sourceQemu
if ($LASTEXITCODE -ne 0) { throw 'Révision ou arbre à contrôler' }
git -C $sourceQemu apply --whitespace=error $patch
if ($LASTEXITCODE -ne 0) { throw 'Application du correctif impossible' }
Push-Location $sourceQemu
try {
    & .\android\rebuild.cmd
    if ($LASTEXITCODE -ne 0) { throw 'Compilation incomplète' }
} finally {
    Pop-Location
}
```

Lancer ensuite le binaire reconstruit en conservant les contrôles d’accès de l’émulateur. Définir `ARENAEMU_STREAM_STATS=1` dans l’environnement de ce processus hôte. Recueillir uniquement les lignes de sa sortie d’erreur commençant par `ARENAEMU_STREAM_STATS `. Le lanceur qui redirige cette sortie vers `DEVNULL` ne les expose pas. Pour revenir au comportement initial, omettre la variable au prochain lancement.

## Licence

Le fichier modifié porte la mention **Copyright (C) 2018 The Android Open Source Project**, sous [Apache License 2.0](LICENSE-APACHE-2.0.txt). Les ajouts du correctif et le test de ce dossier suivent cette même licence. Le correctif signale explicitement les modifications. La licence du reste du projet ArenaLab ne s’étend pas à ces éléments. Le [fichier LICENSE de QEMU](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/LICENSE) indique GPL version 2 pour QEMU dans son ensemble et des mentions propres aux fichiers. Avant toute redistribution d’une construction complète, examiner les différentes licences des composants inclus et les obligations de distribution du code source. Ce dossier ne distribue aucun binaire ni image système Google.
