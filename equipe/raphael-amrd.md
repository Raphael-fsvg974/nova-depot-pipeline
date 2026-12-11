# Fiche individuelle — @raphael-amrd

## Rôle(s)

API

## Ce que j'ai livré

| PR | Titre | Issue fermée |
|---|---|---|
| #2 | chore(team): add raphael-amrd as API | Refs #1 |
| #11 | feat(api): multi-stage non-root Dockerfile (1,75 Go → 264 Mo) | #5 |
| #19 | docs(docs): fill interface contract v1 | #18 |
| #24 | feat(api): add upload, status, healthz routes and metrics | #4 |
| #28 | docs(api): answer RENDU questions for API role | #27 |

## Les reviews que j'ai faites

| PR relue | Ce que j'ai vérifié / proposé |
|---|---|
| #3 | Inscription CI & Ops : placeholders et fiche ; signalé le conflit CODEOWNERS à venir |
| #6 | Inscription Plateforme, relue après rebase : 4 logins conservés sur les lignes communes |
| #12 | init-aws.sh lancé 2 fois (idempotent), RedrivePolicy et clé job_id vérifiées avec l'AWS CLI |
| #13 | Inscription Worker |
| #21 | Prometheus : dns_sd_configs, tasks.api/tasks.worker en Swarm |
| #22 | Build + Trivy : upload-sarif non épinglé, pas de continue-on-error sur le SARIF |
| #23 | Dashboard : noms des métriques API conformes au contrat, suggestion d'un panel par route |
| #25 | compose.yml testé : API sous user 10001, read_only, cap_drop ALL |
| #26 | Worker : pytest et ruff lancés, compatibilité avec le message SQS de l'API |
| #40 | Nettoyage ruff : ruff check api worker vert sans les per-file-ignores |

## Une difficulté rencontrée et comment je l'ai résolue

Ma première PR restait bloquée malgré l'approbation d'un coéquipier (`REVIEW_REQUIRED`). Avec `gh pr view --json reviews`, j'ai vu que l'approbation existait mais n'était pas comptée : le relecteur n'avait pas le rôle Write. Une fois ce rôle ajouté et l'approbation refaite, le merge est passé, sans contourner la protection avec `--admin`.

## Ce que j'ai appris d'un autre rôle

Côté Worker : un message SQS n'est supprimé qu'après le traitement. Si le worker plante avant, le message redevient visible et il est retenté. Au bout de 3 échecs, la redrive policy le déplace dans la DLQ. C'est pour ça que l'API doit écrire `PENDING` avant d'envoyer le message.

## Score `./scripts/check.sh api` en fin d'atelier

```text
━━ Rôle API (api/)
  ✅ Image localhost:5000/pipeline-api:1.0.0 construite
  ✅ L'image tourne avec un utilisateur non-root (USER 10001)
  ✅ Dockerfile multi-stage (≥ 2 FROM)
  ✅ Image < 200 Mo (actuellement 195 Mo)
  ✅ HEALTHCHECK présent dans l'image
  ✅ GET /healthz → 200 {"status": "ok"}
  ✅ POST /upload → 202 + job_id
  ✅ GET /status/<id> → 200 (et 404 si inconnu)
  ✅ GET /metrics expose uploads_total, http_requests_total, upload_bytes
  ✅ Tests unitaires api/ (pytest)

━━ Score
  api     10 / 10
```