# 📜 Contrat d'interface — v1

> Source de vérité partagée par l'API, le worker, la plateforme et la CI.
> À remplir **ensemble** en séquence 0, puis à valider dans l'issue « Contrat d'interface v1 »
> (template `📜 Contrat d'interface`). Toute modification ultérieure passe par une PR relue
> par les rôles concernés.
>
> Validé par : API ☑ · Worker ☐ · Plateforme ☑ · CI & Ops ☑

## Ressources AWS (Floci)

| Élément | Valeur |
|---|---|
| Endpoint (dans le réseau Docker) | `http://floci:4566` |
| Région | `us-east-1` |
| Bucket S3 | `uploads` |
| Queue SQS | `jobs` |
| Dead-letter queue | `jobs-dlq`, `maxReceiveCount=3` (RedrivePolicy sur `jobs`) |
| Table DynamoDB | `results`, clé de partition `job_id` (S), `PAY_PER_REQUEST` |
| Clé S3 d'un fichier | `<job_id>/<nom de fichier>` (nom passé dans `secure_filename`, `fichier` s'il est vide) |

## Message SQS (JSON, publié par l'API)

```json
{
  "job_id": "a6f330b7-dd64-45c6-8a1e-744b8b79e76e",
  "bucket": "uploads",
  "key": "a6f330b7-dd64-45c6-8a1e-744b8b79e76e/rapport.txt",
  "submitted_at": "2026-12-11T14:05:38.173762+00:00"
}
```

Tous les champs sont des chaînes. `job_id` est un UUID v4, `submitted_at` une date ISO 8601 en UTC.

## Item DynamoDB (`results`)

| Attribut | Type | Écrit par | Remarque |
|---|---|---|---|
| `job_id` | S | API | clé de partition |
| `status` | S | API puis worker | valeurs possibles : `PENDING` (API), `DONE` ou `FAILED` (worker) |
| `filename` | S | API (repris par le worker) | nom de fichier nettoyé |
| `submitted_at` | S | API | ISO 8601 UTC |
| `processed_at` | S | worker | ISO 8601 UTC, à la fin du traitement |
| `lines` | N | worker | `DONE` uniquement : `str.splitlines()` |
| `words` | N | worker | `DONE` uniquement : `str.split()` |
| `bytes` | N | worker | `DONE` uniquement : taille en octets |
| `sha256` | S | worker | `DONE` uniquement : empreinte hexadécimale du fichier |
| `error` | S | worker | `FAILED` uniquement : raison de l'échec |

## API HTTP (port 8000)

| Route | Requête | Réponses |
|---|---|---|
| `POST /upload` | multipart/form-data, champ `file`, 10 Mo max | `202 {"job_id"}` · `400 {"error"}` si `file` absent · `413` si > 10 Mo |
| `GET /status/<job_id>` | — | `200` avec l'item DynamoDB · `404 {"error", "job_id"}` si inconnu |
| `GET /healthz` | — | `200 {"status": "ok", "version"}` · `503 {"status": "error", "version"}` si Floci ou le bucket est injoignable |
| `GET /metrics` | — | `200`, format texte Prometheus |

## Gestion des erreurs du worker

| Cas | Décision |
|---|---|
| Succès | item `DONE` complet, `delete_message`, `jobs_processed_total` +1 |
| Fichier S3 absent (`NoSuchKey`) | erreur définitive : item `FAILED` avec `error`, `delete_message`, `jobs_failed_total` +1 |
| Message illisible (JSON invalide, champ manquant) | erreur passagère : visibilité remise à 0, message retenté puis déplacé en `jobs-dlq` après 3 réceptions, `jobs_failed_total` +1. Le worker ne plante jamais. |

## Métriques Prometheus

| Service | Port | Métriques |
|---|---|---|
| API | 8000, `/metrics` | `uploads_total` (Counter), `http_requests_total{route,code}` (Counter), `upload_bytes` (Histogram) |
| Worker | 9100, `/metrics` | `jobs_processed_total` (Counter), `jobs_failed_total` (Counter), `job_processing_seconds` (Histogram) |

## Configuration commune

| Variable | Défaut |
|---|---|
| `AWS_ENDPOINT_URL` | `http://floci:4566` |
| `AWS_DEFAULT_REGION` | `us-east-1` |
| `BUCKET_NAME` | `uploads` |
| `QUEUE_NAME` | `jobs` |
| `TABLE_NAME` | `results` |
| `METRICS_PORT` (worker) | `9100` |
| `APP_VERSION` (API) | valeur de `ARG APP_VERSION` à la construction de l'image |

**Secrets** : Docker secrets `aws_access_key_id` et `aws_secret_access_key` (Swarm uniquement), lus dans `/run/secrets/<nom>` par l'API, le worker et l'init. S'ils sont absents (compose, tests), repli sur les variables `AWS_ACCESS_KEY_ID` et `AWS_SECRET_ACCESS_KEY` (`test` / `test` avec Floci).