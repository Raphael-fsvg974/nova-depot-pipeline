# 📝 Rendu de l'équipe

> Chaque section est rédigée par le(s) titulaire(s) du rôle, **dans une PR relue par un autre
> membre**. Réponses courtes et précises : 3 à 6 lignes, avec une commande ou un extrait de
> code quand c'est utile. Le post-mortem est rédigé ensemble.

**Équipe** : … · **Dépôt** : … · **Release** : `v1.0.0`

---

## 1. Rôle API — @raphael-amrd

**Q1.** Pourquoi `POST /upload` renvoie-t-il `202 Accepted` et pas `200 OK` ? Que doit faire le client ensuite ?

> `202 Accepted` signifie « reçu, traitement en cours » : au moment de la réponse, le fichier est seulement archivé dans S3 et mis en file dans SQS. Le comptage et le SHA-256 se font plus tard, côté worker. Un `200` laisserait croire que tout est terminé. Le client garde le `job_id` et interroge `GET /status/<job_id>` jusqu'à obtenir `DONE` ou `FAILED`.

**Q2.** Dans quel ordre l'API écrit-elle dans S3, DynamoDB et SQS ? Que se passerait-il si on envoyait le message SQS **avant** d'écrire `PENDING` ?

> L'ordre est S3 → DynamoDB `PENDING` → SQS. Le fichier doit exister avant que le worker le lise, et l'item doit exister avant le message. Si le message partait avant `PENDING`, un worker rapide pourrait écrire `DONE`, puis l'API écraserait cet item avec `PENDING` : le job resterait bloqué en `PENDING` pour toujours.

**Q3.** Comment l'API obtient-elle ses identifiants AWS en compose, puis en Swarm ? Pourquoi garder un « repli » sur les variables d'environnement ?

> `read_secret()` lit d'abord le fichier `/run/secrets/aws_access_key_id` (Docker secret, monté en Swarm), puis, à défaut, la variable `AWS_ACCESS_KEY_ID` (définie dans `compose.yml` et dans les tests). Le repli permet au même code et à la même image de tourner partout, car les Docker secrets n'existent qu'en mode Swarm.

**Q4.** Comparez `docker history` de votre image avant / après le multi-stage. Qu'est-ce qui a disparu de l'image finale, et pourquoi la taille ne baisse-t-elle pas autant qu'espéré ?

> Avant : 1,75 Go (463 Mo compressée), base `python:3.12` complète. Après : 264 Mo (68,7 Mo compressée, 195 Mo selon `check.sh`). Les outils de compilation de l'image complète et le cache pip ont disparu : seuls le venv `/opt/venv` et `app.py` sont copiés depuis l'étape `builder` (`diff /tmp/history-avant.txt /tmp/history-apres.txt`). La taille ne baisse pas davantage, parce que l'image de base `python:3.12-slim` (environ 120 Mo) et les dépendances (boto3/botocore surtout) restent nécessaires à l'exécution.

## 2. Rôle Worker — @fdittoo-sys

**Q1.** Que se passe-t-il si le worker plante **entre** `receive_message` et `delete_message` ? Le fichier est-il perdu ? Peut-il être traité deux fois ?

> Le fichier n'est **pas perdu**. Un message reçu n'est pas supprimé de SQS, il devient seulement invisible pendant le `VisibilityTimeout` (30 s sur `jobs`). Si le worker plante avant `delete_message`, le message redevient visible et un autre worker (ou le même, une fois redémarré) le reçoit à nouveau. Le fichier, lui, est toujours dans S3. En revanche, le message **peut être traité deux fois** : SQS standard garantit une livraison *at-least-once*, pas *exactly-once*. Par exemple, si le worker écrit `DONE` puis plante juste avant le `delete_message`, le job sera retraité. Ce n'est pas grave parce que le traitement est **idempotent** : le même fichier donne les mêmes `lines`, `words`, `bytes` et le même `sha256`, et `update_item` réécrit les mêmes valeurs (seul `processed_at` change). Au SIGTERM, le worker termine le message en cours, rend immédiatement les autres messages du lot (`VisibilityTimeout=0`) et dispose de `stop_grace_period: 14s` pour s'arrêter sans être tué.

**Q2.** Quelle différence faites-vous entre une erreur « définitive » (→ `FAILED`) et une erreur « passagère » (→ retry puis DLQ) ? Donnez un exemple de chaque.

> Une erreur **définitive** ne disparaîtra pas en réessayant. Exemple : le fichier S3 est absent (`NoSuchKey`). Le worker lève `PermanentError`, écrit l'item `FAILED` avec `error = "fichier introuvable : s3://…"`, puis supprime le message. Le réessayer ne ferait que gaspiller 3 réceptions. Une erreur **passagère** peut réussir au prochain essai. Exemple : Floci ou DynamoDB momentanément injoignable (timeout réseau, `ClientError` autre que `NoSuchKey`). Le worker ne supprime pas le message et remet sa visibilité à 0 pour un retry immédiat. Un message **illisible** (JSON invalide, `job_id` ou `key` manquant) suit le même chemin, comme le prévoit le contrat : sans `job_id` fiable, on ne peut pas écrire de `FAILED`. Après 3 réceptions (`maxReceiveCount=3`), la RedrivePolicy le place dans `jobs-dlq` pour examen humain, sans jamais bloquer la file. Dans tous les cas, le worker ne plante pas : chaque message est traité dans un `try/except`, et `jobs_failed_total` est incrémenté.

**Q3.** Pourquoi un long polling (`WaitTimeSeconds=10`) plutôt qu'une boucle `receive_message` + `sleep(1)` ?

> - **Moins d'appels inutiles** : une boucle courte fait environ 60 appels par minute même quand la file est vide. Le long polling en fait environ 6, et SQS ne répond que lorsqu'il a un message ou que les 10 s sont écoulées. Sur un vrai AWS, chaque requête est facturée.
> - **Moins de latence** : le message est rendu dès son arrivée, au lieu d'attendre jusqu'à 1 s de `sleep`. C'est utile le soir de la date limite.
> - **Pas de faux vide** : le short polling n'interroge qu'un sous-ensemble des serveurs SQS et peut répondre « vide » alors qu'un message existe. Le long polling les interroge tous.
>
> La contrepartie : un `docker stop` peut attendre jusqu'à 10 s, le temps que l'appel en cours se termine. Mesuré : `docker compose stop worker` prenait 9,9 s, à la limite du SIGKILL envoyé par Docker au bout de 10 s. D'où le `stop_grace_period: 14s` demandé à la Plateforme, sous les 15 s exigés.

**Q4.** Avec 2 replicas du worker en Swarm, comment SQS évite-t-il qu'un même message soit traité par les deux en même temps ? Montrez-le avec une requête PromQL.

> Grâce au **VisibilityTimeout**. Quand un replica reçoit un message, SQS le rend invisible pour tous les autres consommateurs pendant 30 s. Seul ce replica possède le `ReceiptHandle` qui permet de le supprimer. L'autre replica reçoit donc d'autres messages : ils se **partagent** la file au lieu de se la disputer. Un doublon reste possible si un traitement dépasse le timeout (le message redevient visible), mais nos jobs prennent moins d'une seconde, et le traitement est idempotent (voir Q1).
>
> Répartition par replica (chacun est découvert via `tasks.worker`) :
> ```promql
> sum by (instance) (increase(jobs_processed_total[5m]))
> ```
> Pas de double traitement : le total traité égale le nombre d'uploads.
> ```promql
> sum(increase(jobs_processed_total[5m]))  ==  sum(increase(uploads_total[5m]))
> ```
> Mesuré pendant `./scripts/load.sh 200 8` : replica 1 → … jobs, replica 2 → … jobs, total … pour … uploads.

## 3. Rôle Plateforme — @KAYAM444

**Q1.** Pourquoi le worker n'est-il **pas** sur le réseau `front` ? Quel risque concret cela évite-t-il ?

> `front` est le réseau exposé aux clients (API :8000, Grafana :3000, Prometheus :9090). Le worker ne reçoit aucune requête entrante : il ne fait que consommer SQS et écrire dans S3/DynamoDB, tous joignables via `back`. Principe du moindre privilège et segmentation : un service compromis sur `front` (Grafana par exemple, qui n'est que sur `front`) ne peut ni joindre le worker et son `/metrics` non authentifié, ni Floci, dont les identifiants sont factices (`test`/`test`). Sans cette séparation, un attaquant pourrait lire ou vider le bucket `uploads`, injecter des messages dans `jobs` ou modifier la table `results`. Vérifié à l'exécution par `check.sh infra` (`docker inspect` : worker absent de `pipeline_front`).

**Q2.** Named volume ou bind mount : lequel avez-vous utilisé pour quoi, et pourquoi ?

> **Named volumes** pour les données à conserver : `floci-data` (état S3/SQS/DynamoDB avec `FLOCI_STORAGE_MODE=persistent`), `prometheus-data` et `grafana-data`. Ils sont gérés par Docker, indépendants de l'arborescence de l'hôte, survivent à `docker compose down` (sauf `-v`) et fonctionnent aussi en Swarm. **Bind mounts en lecture seule (`:ro`)** pour la configuration versionnée dans le dépôt en dev : `infra/init`, `prometheus.yml` et le provisioning Grafana. Une modification du fichier est prise en compte sans rebuild. En Swarm, ces bind mounts sont remplacés par des `configs`, car un chemin de l'hôte n'existe pas forcément sur chaque nœud.

**Q3.** Pourquoi `docker stack deploy` a-t-il besoin d'une registry, alors que `docker compose` non ?

> `docker compose` construit les images (`build:`) et les exécute sur la même machine, qui les a dans son cache local. `docker stack deploy` ignore `build:` : le Swarm planifie les tâches sur n'importe quel nœud du cluster, et chaque nœud doit pouvoir **tirer** l'image par son nom. Il faut donc une registry accessible par tous les nœuds. D'où la registry `localhost:5000` lancée par `swarm-up.sh`, et le `build` + `push` avant le déploiement.

**Q4.** Les Docker secrets n'existent qu'en mode Swarm. Où se trouve le secret dans le conteneur, et en quoi est-ce mieux qu'une variable d'environnement ?

> Le secret est monté comme un fichier dans `/run/secrets/<nom>` (ici `/run/secrets/aws_access_key_id` et `/run/secrets/aws_secret_access_key`), sur un **tmpfs** : en mémoire, jamais écrit sur le disque. Il est chiffré dans le journal Raft des managers, transmis en TLS uniquement aux nœuds qui exécutent une tâche qui en a besoin, et seuls les services qui le déclarent (init, api, worker) y ont accès. Une variable d'environnement, elle, est visible en clair dans `docker inspect`, dans `/proc/<pid>/environ`, héritée par les processus enfants, souvent recopiée dans les logs ou les rapports d'erreur, et écrite dans les fichiers compose. Nos services lisent `/run/secrets/<nom>` et ne se replient sur `AWS_ACCESS_KEY_ID` qu'en mode compose (dev et tests).

## 4. Rôle CI & Ops — @…

**Q1.** Pourquoi scanner l'image **avant** de la pousser sur GHCR, et pas après ?

> …

**Q2.** Pourquoi la protection de `main` exige-t-elle le job `ci-ok` plutôt que directement `e2e` ? (Indice : que vaut un job *sauté* pour GitHub ?)

> …

**Q3.** Pourquoi Prometheus utilise-t-il `tasks.api` en Swarm et pas `api` ?

> …

**Q4.** Collez une capture (ou la requête PromQL) du panel Grafana le plus utile pendant `./scripts/load.sh`, et expliquez ce qu'il montre.

> …

## 5. Questions d'équipe

**E1.** Décrivez le rolling update de l'API (version affichée par `/healthz` avant/après) et le rollback sur l'image cassée : commandes, durée, y a-t-il eu une coupure ?

> **Observation** : boucle `while true; do curl -s localhost:8000/healthz; echo; sleep 0.5; done` dans un terminal séparé pendant toute la séquence.
>
> **Rolling update 1.0.0 → 1.1.0**
> ```bash
> TAG=1.1.0 docker compose build api && TAG=1.1.0 docker compose push api
> docker service update --image localhost:5000/pipeline-api:1.1.0 pipeline_api
> ```
> Avant : `{"status":"ok","version":"1.0.0"}`. Pendant environ 15 s, les réponses alternent entre `1.0.0` et `1.1.0` : avec `order: start-first` et `parallelism: 1`, chaque nouveau replica démarre et devient healthy **avant** l'arrêt de l'ancien, et le routing mesh répartit les requêtes entre les deux versions. Après : `1.1.0` uniquement. **Aucune coupure** : aucune réponse vide ou en erreur sur environ 255 requêtes.
>
> **Rollback automatique sur une image cassée**
> ```bash
> printf 'FROM localhost:5000/pipeline-api:1.1.0
CMD ["false"]
' | docker build -t localhost:5000/pipeline-api:broken -
> docker push localhost:5000/pipeline-api:broken
> docker service update --image localhost:5000/pipeline-api:broken pipeline_api
> docker service inspect pipeline_api --format '{{.UpdateStatus.State}} {{.Spec.TaskTemplate.ContainerSpec.Image}}'
> ```
> Rollback complet en **6 s** (UpdateStatus : 15:05:48 → 15:05:54 UTC). Sortie : `rollback: update rolled back due to failure or early termination of task …`, puis `rollback_completed localhost:5000/pipeline-api:1.1.0`. Le nouveau conteneur s'arrête immédiatement, `failure_action: rollback` déclenche le retour à `1.1.0`. Grâce à `start-first`, les replicas `1.1.0` n'ont jamais été arrêtés : `/healthz` a répondu `1.1.0` en continu, **sans coupure**.

**E2.** Quelle modification du contrat (`docs/CONTRAT.md`) avez-vous dû négocier entre rôles ? Lien vers l'issue ou la PR.

> …

**E3.** Quelle review vous a fait trouver un vrai problème ? Lien vers le commentaire.

> …

**E4.** Si vous deviez passer de 1 à 3 nœuds Swarm, que faudrait-il changer (registry, volumes, Floci…) ?

> - **Initialisation du cluster** : `swarm-up.sh` fait `docker swarm init --advertise-addr 127.0.0.1`. Il faut annoncer une vraie IP joignable par les autres nœuds, puis les joindre avec `docker swarm join --token …`. Idéalement 3 managers, car Raft a besoin d'un quorum (2/3) et le cluster tolère alors la perte d'un nœud. Ports à ouvrir entre nœuds : 2377/tcp (gestion), 7946/tcp+udp (gossip), 4789/udp (VXLAN des réseaux overlay `front`/`back`). L'option `encrypted` peut chiffrer `back`.
> - **Registry** : la nôtre écoute sur `127.0.0.1:5000` du seul manager. Les autres nœuds ne pourraient pas tirer `localhost:5000/pipeline-api`. Il faut une registry joignable par tous : la déployer comme service Swarm avec TLS (ou la déclarer en `insecure-registries` sur chaque démon), ou utiliser directement **GHCR**, où la CI publie déjà les images scannées (`docker stack deploy --with-registry-auth`).
> - **Volumes** : un named volume est **local à un nœud**. Si Swarm replanifie Floci, Prometheus ou Grafana ailleurs, ils repartent sur un volume vide, et les données (`uploads`, `results`, l'historique des métriques) sont perdues. Il faut soit épingler ces services avec des contraintes de placement (`node.labels.storage == true`), soit utiliser un stockage partagé (NFS, plugin de volume ou volumes CSI de cluster).
> - **Floci** : service à état unique, non répliquable (son état est dans `floci-data`). Il reste à `replicas: 1`, épinglé sur le nœud qui porte son volume. C'est un point unique de défaillance : en vraie production, on le remplacerait par les services AWS managés (S3, SQS, DynamoDB).
> - **Services sans état** : l'API et le worker se répartissent naturellement. On peut augmenter `replicas` et ajouter `placement.preferences: [spread: node.id]` pour ne pas tout concentrer sur un nœud. Le routing mesh publie `:8000` sur **chaque** nœud.
> - **Rien à changer** pour les **secrets** et les **configs** (répliqués par Raft et chiffrés, distribués uniquement aux nœuds qui en ont besoin), ni pour Prometheus, dont `tasks.api` / `tasks.worker` résolvent les replicas quel que soit le nœud. Portainer reste contraint sur un manager ; on ajouterait son agent en mode `global`, et cAdvisor / node-exporter en `global` pour avoir des métriques par nœud.

## 6. Post-mortem d'incident (séquence 4)

| | |
|---|---|
| Issue | #… |
| PR de correction | #… |
| Détecté à / résolu à | … / … |

**Résumé** (2 lignes, compréhensible par un non-technicien) :

> …

**Chronologie** :

| Heure | Événement |
|---|---|
| | |

**Cause racine** (les « 5 pourquoi ») :

> …

**Ce qui a bien marché / ce qui a mal marché** :

> …

**Actions pour que ça ne se reproduise pas** (avec un responsable chacune) :

- [ ] …