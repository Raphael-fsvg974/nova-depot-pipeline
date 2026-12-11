# Fiche individuelle — @fdittoo-sys

## Rôle(s)

Worker

## Ce que j'ai livré

| PR | Titre | Issue fermée |
|---|---|---|
| #13 | chore(team): add fdittoo-sys as worker | Refs #1 |
| #26 | feat(worker): compute stats, process messages and poll SQS | #14, #15, #16 |
| #30 | feat(worker): multi-stage non-root Dockerfile with healthcheck | #17 |
| #50 | docs(worker): answer RENDU questions for worker role | #49 |

## Les reviews que j'ai faites

| PR relue | Ce que j'ai vérifié / proposé |
|---|---|
| #2 | CODEOWNERS et EQUIPE.md (rôle API) ; proposé de compléter la ligne Dépôt et de retirer les consignes du modèle ; signalé le conflit à venir avec la #3 |
| #3 | Résolution du conflit CODEOWNERS après rebase (logins conservés sur les lignes communes), attribution /.github/ et /observability/ |
| #12 | Testé init-aws.sh en local (3 runs, idempotent), RedrivePolicy maxReceiveCount=3 vérifiée via get-queue-attributes ; proposé VisibilityTimeout explicite et une rétention DLQ de 14 j |
| #19 | Contrat confronté à worker.py (message SQS, item results, gestion d'erreurs, métriques :9100) ; case Worker cochée |
| #45 | Fiche raphael-amrd : PR citées vérifiées (gh pr view), incohérence 264 Mo / 195 Mo signalée, précision sur le retry DLQ côté worker |

## Une difficulté rencontrée et comment je l'ai résolue

Arrêt propre du worker : avec le long polling `WaitTimeSeconds=10`, `docker compose stop worker` prenait 9,9 s, à la limite du SIGKILL envoyé par Docker au bout de 10 s par défaut. J'ai vérifié dans les logs que l'arrêt restait propre (`signal 15 reçu` puis `arrêt propre`). J'ai aussi ajouté un comportement où, au SIGTERM, les messages restants du lot sont rendus immédiatement (`VisibilityTimeout=0`) au lieu d'attendre le timeout. Enfin, j'ai demandé à la Plateforme un `stop_grace_period: 14s`, appliqué dans compose.yml et stack.yml, pour garder une marge sous les 15 s exigés.

## Ce que j'ai appris d'un autre rôle

Côté Plateforme : `create-queue` n'est idempotent qu'avec des attributs identiques. Il faut donc créer la queue sans attributs, puis appliquer la RedrivePolicy avec `set-queue-attributes` (une chaîne JSON imbriquée dans du JSON). Le `stop_grace_period` montre aussi qu'une contrainte du Worker (durée du long polling) se règle côté Plateforme : c'est l'intérêt du contrat d'interface.

## Score `./scripts/check.sh worker` en fin d'atelier

```text
━━ Rôle Worker (worker/)
  ✅ Image localhost:5000/pipeline-worker:1.0.0 construite
  ✅ L'image tourne avec un utilisateur non-root (USER 10001)
  ✅ Dockerfile multi-stage (≥ 2 FROM)
  ✅ Image < 200 Mo (actuellement 187 Mo)
  ✅ HEALTHCHECK présent dans l'image
  ✅ Un message valide produit un item DONE avec les bonnes valeurs
  ✅ Un message invalide finit en FAILED ou en DLQ (sans planter le worker)
  ✅ Le worker est toujours en vie après le message invalide
  ✅ :9100/metrics expose jobs_processed_total
  ✅ Tests unitaires worker/ (pytest)

━━ Score
  worker  10 / 10
```
