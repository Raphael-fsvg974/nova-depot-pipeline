# Fiche individuelle — @KAYAM444

## Rôle(s)

Plateforme

## Ce que j'ai livré

| PR | Titre | Issue fermée |
|---|---|---|
| #6  | chore(team): ajout de KAYAM444 au rôle Plateforme | Refs #1 |
| #12 | feat(infra): init AWS idempotente | #10 |
| #25 | feat(infra): réseaux front/back, volumes et durcissement | #20 |
| #31 | feat(infra): stack Swarm (secrets, replicas, rollback) | #29 |
| #37 | docs(infra): réponses du rôle Plateforme dans RENDU.md | Refs #1 |
| #42 | fix(infra): stop_grace_period 14s pour le worker | #41 |
| #43 | docs(team): réponse E1 (rolling update et rollback) | Refs #1 |

## Les reviews que j'ai faites

| PR relue | Ce que j'ai vérifié / proposé |
|---|---|
| #11 | Dockerfile API : USER 10001 cohérent avec compose, PYTHONDONTWRITEBYTECODE compatible read_only, gunicorn n'écrit que dans /tmp |
| #13 | Équipe Worker : les 4 @LOGIN_WORKER remplacés, signalé le conflit à venir avec ma #6 |
| #19 | Contrat : ressources AWS, secrets et ports vérifiés contre init-aws.sh et compose.yml, case Plateforme cochée |
| #26 | Worker : testé en local main + #26 + #30 avec le compose durci, e2e réussi ; lecture S3 en mémoire (compatible read_only), long polling 10 s < stop_grace_period 14 s, retry via RedrivePolicy |
| #30 | Dockerfile worker : USER 10001, HEALTHCHECK :9100/metrics joignable par Prometheus via back |
| #33 | Job e2e : c'est mon compose qui tourne en CI ; proposé --wait-timeout pour éviter un job bloqué |
| #35 | Badge CI : owner/repo exacts |

## Une difficulté rencontrée et comment je l'ai résolue

Conflits sur EQUIPE.md et CODEOWNERS : les 4 membres modifiaient les mêmes lignes. Résolu par
`git pull --rebase origin main`, reprise de la version de main (`git checkout --ours`) puis
réapplication de mes seuls changements, sans écraser les logins des autres. J'ai aussi appris
qu'un push après approbation annule la review (dismiss_stale_reviews).

## Ce que j'ai appris d'un autre rôle

Worker : un message illisible n'est pas supprimé mais rendu visible (VisibilityTimeout=0) ;
après 3 réceptions, la RedrivePolicy que j'ai créée dans init-aws.sh l'envoie en DLQ.
L'infra et le code applicatif sont donc liés par le contrat.

## Score `./scripts/check.sh infra` en fin d'atelier

```text
infra   11 / 11
```
