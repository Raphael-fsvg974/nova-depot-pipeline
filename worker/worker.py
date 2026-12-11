"""Worker du pipeline : consomme la queue SQS, analyse le fichier S3, écrit le résultat dans DynamoDB.

Contrat : voir docs/CONTRAT.md (source de vérité partagée avec l'API).
"""

import hashlib
import json
import logging
import os
import signal
import time
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from prometheus_client import Counter, Histogram, start_http_server

BUCKET_NAME = os.environ.get("BUCKET_NAME", "uploads")
QUEUE_NAME = os.environ.get("QUEUE_NAME", "jobs")
TABLE_NAME = os.environ.get("TABLE_NAME", "results")
METRICS_PORT = int(os.environ.get("METRICS_PORT", "9100"))
SECRETS_DIR = os.environ.get("SECRETS_DIR", "/run/secrets")

logging.basicConfig(level=logging.INFO, format="%(asctime)s worker %(levelname)s %(message)s")
log = logging.getLogger("worker")

# Métriques du contrat (exposées sur :METRICS_PORT/metrics)
JOBS_PROCESSED = Counter("jobs_processed_total", "Jobs traités avec succès (status=DONE)")
JOBS_FAILED = Counter("jobs_failed_total", "Jobs en échec (FAILED définitif ou message retenté)")
PROCESSING_SECONDS = Histogram("job_processing_seconds", "Durée de traitement d'un message (secondes)")

NOT_FOUND_CODES = {"NoSuchKey", "404", "NotFound"}


class PermanentError(Exception):
    """Erreur définitive (fichier absent...) : inutile de réessayer le message."""


running = True


def stop(signum, _frame):
    """SIGTERM (docker stop, rolling update) : on finit le message en cours puis on sort."""
    global running
    log.info("signal %s reçu, arrêt après le message en cours", signum)
    running = False


def read_secret(name, env_var):
    """Lit un Docker secret (/run/secrets/<name>), sinon la variable d'environnement."""
    try:
        with open(os.path.join(SECRETS_DIR, name), encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return os.environ.get(env_var)


def aws(service, kind="client"):
    """Crée un client (ou une ressource) boto3 pointant vers Floci."""
    factory = boto3.client if kind == "client" else boto3.resource
    return factory(
        service,
        endpoint_url=os.environ.get("AWS_ENDPOINT_URL"),
        region_name=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
        aws_access_key_id=read_secret("aws_access_key_id", "AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=read_secret("aws_secret_access_key", "AWS_SECRET_ACCESS_KEY"),
        config=Config(connect_timeout=2, read_timeout=15, retries={"max_attempts": 2}),
    )


def now_iso() -> str:
    """Horodatage ISO 8601 UTC."""
    return datetime.now(UTC).isoformat()


def compute_stats(data: bytes) -> dict[str, Any]:
    """Calcule les statistiques du contrat pour le contenu `data` (bytes)."""
    text = data.decode("utf-8", errors="replace")  # ne plante jamais, même sur un binaire
    return {
        "lines": len(text.splitlines()),
        "words": len(text.split()),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def update_result(table: Any, job_id: str, attrs: dict[str, Any]) -> None:
    """Met à jour l'item du job sans écraser les attributs écrits par l'API (created_at...).

    Tous les noms passent par ExpressionAttributeNames : `status`, `bytes`... sont des mots
    réservés DynamoDB.
    """
    table.update_item(
        Key={"job_id": job_id},
        UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in attrs),
        ExpressionAttributeNames={f"#{k}": k for k in attrs},
        ExpressionAttributeValues={f":{k}": v for k, v in attrs.items()},
    )


def process(body: str, s3: Any, table: Any) -> dict[str, Any]:
    """Traite un message SQS. Lève PermanentError si le job ne pourra jamais réussir."""
    msg = json.loads(body)  # JSON invalide => exception qui remonte : retry puis DLQ
    job_id = msg["job_id"]  # champ obligatoire manquant => idem
    key = msg["key"]
    bucket = msg.get("bucket", BUCKET_NAME)

    try:
        obj = s3.get_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in NOT_FOUND_CODES:
            raise PermanentError(f"fichier introuvable : s3://{bucket}/{key}") from exc
        raise  # autre erreur S3 (Floci indisponible...) : on retentera

    stats = compute_stats(obj["Body"].read())
    attrs = {
        "status": "DONE",
        "filename": msg.get("filename") or key.rsplit("/", 1)[-1],
        **stats,
        "processed_at": now_iso(),
    }
    update_result(table, job_id, attrs)
    return {"job_id": job_id, **attrs}


def job_id_of(body: str) -> str | None:
    """Extrait le job_id d'un message, sans jamais lever d'exception."""
    try:
        return json.loads(body).get("job_id")
    except (ValueError, AttributeError):
        return None


def release(sqs: Any, queue_url: str, receipt: str) -> None:
    """Rend le message visible tout de suite : retry immédiat (la redrive policy gère la DLQ)."""
    try:
        sqs.change_message_visibility(QueueUrl=queue_url, ReceiptHandle=receipt, VisibilityTimeout=0)
    except Exception as exc:  # noqa: BLE001
        log.warning("change_message_visibility impossible (%s) : retry après le timeout", exc)


def handle(message, sqs, queue_url, s3, table):
    """Traite un message et décide de son sort : supprimé, FAILED, ou retenté (→ DLQ)."""
    receipt = message["ReceiptHandle"]
    body = message.get("Body", "")
    try:
        with PROCESSING_SECONDS.time():
            result = process(body, s3, table)
    except PermanentError as exc:
        JOBS_FAILED.inc()
        job_id = job_id_of(body)
        log.warning("job %s FAILED : %s", job_id, exc)
        try:
            if job_id:
                update_result(table, job_id, {"status": "FAILED", "error": str(exc), "processed_at": now_iso()})
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
        except Exception:  # noqa: BLE001
            log.exception("job %s : échec non enregistré, le message sera retenté", job_id)
    except Exception as exc:  # noqa: BLE001 - le worker ne doit JAMAIS planter
        JOBS_FAILED.inc()
        log.error("message %s en échec (%s: %s) : retry puis DLQ", message.get("MessageId"), type(exc).__name__, exc)
        release(sqs, queue_url, receipt)
    else:
        try:
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt)
        except Exception as exc:  # noqa: BLE001 - résultat déjà écrit : un retraitement est idempotent
            log.warning("job %s DONE mais delete_message impossible (%s)", result["job_id"], exc)
        JOBS_PROCESSED.inc()
        log.info("job %s DONE (%d mots, sha256=%s)", result["job_id"], result["words"], result["sha256"][:12])


def get_queue_url(sqs):
    """Attend que la queue existe (l'init infra peut être en retard au démarrage)."""
    while running:
        try:
            return sqs.get_queue_url(QueueName=QUEUE_NAME)["QueueUrl"]
        except Exception as exc:  # noqa: BLE001
            log.warning("queue %s indisponible (%s), nouvel essai dans 2 s", QUEUE_NAME, exc)
            time.sleep(2)
    return None


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    start_http_server(METRICS_PORT)
    sqs, s3 = aws("sqs"), aws("s3")
    table = aws("dynamodb", "resource").Table(TABLE_NAME)
    queue_url = get_queue_url(sqs)
    if queue_url is None:  # SIGTERM reçu avant que la queue soit prête
        log.info("arrêt propre")
        return
    log.info("en écoute sur %s, métriques sur :%d", queue_url, METRICS_PORT)
    while running:
        try:
            resp = sqs.receive_message(QueueUrl=queue_url, WaitTimeSeconds=10, MaxNumberOfMessages=5)
        except Exception as exc:  # noqa: BLE001 - Floci indisponible : on attend et on réessaie
            log.warning("receive_message impossible (%s), nouvel essai dans 2 s", exc)
            time.sleep(2)
            continue
        for message in resp.get("Messages", []):
            if not running:
                # Arrêt demandé : on rend les messages restants du lot au lieu d'attendre le timeout
                release(sqs, queue_url, message["ReceiptHandle"])
                continue
            handle(message, sqs, queue_url, s3, table)
    log.info("arrêt propre")


if __name__ == "__main__":
    main()
