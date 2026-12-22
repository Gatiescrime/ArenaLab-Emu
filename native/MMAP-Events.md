# Déclenchement des captures en mémoire partagée

[Correctif 0002](0002-mmap-events.patch) · [Test Python](test_mmap_events.py) · [Test C++17](test_mmap_events.cpp) · [Apache 2.0](LICENSE-APACHE-2.0.txt)

## Effet recherché

Le [service AEMU amont](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/android/android-grpc/services/emulator-controller/server/src/android/emulation/control/EmulatorService.cpp) attend une notification de rendu jusqu’à 125 ms avant sa première tentative de capture. À chaque réveil, il interroge ensuite un second [compteur de notifications](https://android.googlesource.com/platform/external/qemu/+/6903ee982ca2367a4610f78a8c6a0c91bcab92e1/android/android-grpc/event-waiter/src/android/emulation/control/utils/EventWaiter.cpp) pour les changements de capteurs. Sur une image fixe, une rotation peut attendre la prochaine notification de rendu ou l’expiration de l’attente.

Le correctif propose une seule attente protégée par un mutex pour chaque flux. Une première tentative immédiate permet de récupérer un écran déjà dessiné. Ensuite, le premier événement de rendu ou de capteur en attente réveille le consommateur. Les notifications reçues pendant la préparation de l’image suivante sont traitées ensemble. Chaque rendu incrémente le compteur de séquence. Les changements de capteurs seuls permettent de rafraîchir l’image sans changer ce compteur. L’attente au repos reste bornée à 125 ms pour vérifier l’annulation du flux. En cas de première capture indisponible, la tentative suivante reprend l’attente normale.

La sélection exige un moteur graphique hôte, un transport MMAP et un format RGB888 ou RGBA8888. Les autres flux conservent leur chemin habituel. Les copies de pixels, les contrôles de taille et d’accès à la mémoire partagée, l’authentification et le protocole gRPC restent inchangés.

## Vérification et activation

Depuis ce dossier, définir `$sourceQemu` comme chemin d’un arbre amont à la révision `6903ee982ca2367a4610f78a8c6a0c91bcab92e1`. Le script teste les deux correctifs sur une copie temporaire du service. L’option `--check-only` s’arrête après leur application.

```powershell
python -B -X utf8 test_mmap_events.py --qemu $sourceQemu
if ($LASTEXITCODE -ne 0) { throw 'Échec du test natif' }
```

Dans un arbre de construction distinct, appliquer [0001](0001-stream-stats.patch) puis 0002 une seule fois chacun, avant la [reconstruction du moteur](README.md). Si 0001 est déjà présent, appliquer uniquement 0002.

```powershell
foreach ($file in '0001-stream-stats.patch', '0002-mmap-events.patch') {
    $patch = (Resolve-Path $file).Path
    git -C $sourceQemu apply --whitespace=error $patch
    if ($LASTEXITCODE -ne 0) { throw "Échec de l’application de $file" }
}
```

Au lancement du moteur recompilé, définir `ARENAEMU_MMAP_EVENTS=1` dans l’environnement de son processus. Toute autre valeur désactive ce mode. La journalisation `ARENAEMU_STREAM_STATS=1` reste indépendante.

## Interpréter le test

Le test compile le nouveau gestionnaire avec le gestionnaire amont comme témoin. Il vérifie le repos sans boucle active, un changement de capteur isolé, le regroupement de notifications, deux producteurs concurrents totalisant 40 000 rendus, les notifications de capteurs simultanées et le désabonnement. Deux mesures synthétiques distinguent l’ouverture sur écran statique du traitement de 1 024 rendus déjà disponibles. Elles portent exclusivement sur l’attente dans le processus hôte.

Pour mesurer l’effet utilisateur, comparer le même binaire avec activation et désactivation, à profil, résolution et charge identiques. Mesurer séparément le délai avant la première image fixe, le délai de rotation, la cadence et la distribution du délai entre geste et retour visible. L’attente de 125 ms concerne le cas sans événement de rendu. Elle ne s’ajoute pas systématiquement aux images d’une animation. Les compteurs de préparation et d’écriture de 0001 démarrent après cette attente.
