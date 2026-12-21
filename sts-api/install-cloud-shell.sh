#!/usr/bin/env bash
# First deployment of the STS read-only pilot by the project owner.
set -euo pipefail
cd "$(dirname "$0")"
project=the-s-team-sport
region=europe-west1
service=sts-api-readonly
reader="sts-reader@$project.iam.gserviceaccount.com"
builder="sts-builder@$project.iam.gserviceaccount.com"
scope=(--project="$project" --region="$region")

if [[ ${1:-} == --preview ]]; then
  printf '%s\n' "Projet : $project" "Région proposée : $region" "Service privé : $service" \
    "Identité Firestore : $reader (lecture seule, base (default) entière)" \
    "Identité de compilation : $builder (roles/run.builder)" \
    "Secrets : sts-calendar, sts-atlas (créés chez Google)" \
    "Cloud Run : 0 instance minimale, 1 maximale. Frais possibles." \
    "Aucune règle Firestore ni donnée de l'application modifiée."
  exit 0
fi

command -v gcloud >/dev/null || { echo "Lancer ce script dans Google Cloud Shell."; exit 1; }
command -v python3 >/dev/null
account=$(gcloud auth list --filter=status:ACTIVE --format='value(account)')
[[ -n "$account" && "$account" != *$'\n'* ]] || { echo "Compte Google actif introuvable ou ambigu."; exit 1; }
gcloud projects describe "$project" --format='table(projectId,name,lifecycleState)'
printf 'Compte connecté : %s\n' "$account"
bash "$0" --preview
echo "Le compte technique peut lire toutes les collections de la base par défaut via IAM ; l'API se limite aux champs prévus des événements et des titres. Les lectures, builds, secrets et le stockage peuvent être facturés. Le plafond d'instances ne constitue pas un plafond de dépenses."
read -r -p "Pour autoriser cette première installation, saisir INSTALLER STS : " consent
[[ $consent == "INSTALLER STS" ]] || { echo "Annulé, aucun changement."; exit 0; }

# Test dependencies and server before creating any cloud resources.
python3 -c 'import sys; assert sys.version_info >= (3,11), "Python 3.11+ requis"'
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
python3 -m venv "$tmp/venv"
"$tmp/venv/bin/python" -m pip install -q -r requirements.txt
"$tmp/venv/bin/python" -m unittest -q
"$tmp/venv/bin/python" smoke.py

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com iam.googleapis.com --project="$project"
services=$(gcloud run services list "${scope[@]}" --format='value(metadata.name)')
if grep -Fxq "$service" <<< "$services"; then
  echo "Le service existe déjà. Arrêt sans modification du service ; conserver son URL et demander un diagnostic."
  exit 1
fi
# Fail closed on pre-existing identities or secrets. Do not silently reuse credentials.
existing=$(gcloud iam service-accounts list --project="$project" --format='value(email)')
for identity in "$reader" "$builder"; do
  if grep -Fxq "$identity" <<< "$existing"; then
    echo "Identité $identity déjà présente : demander un diagnostic avant reprise."
    exit 1
  fi
done
existing=$(gcloud secrets list --project="$project" --format='value(name)')
for secret in sts-calendar sts-atlas; do
  if grep -Eq "(^|/)($secret)$" <<< "$existing"; then
    echo "Secret $secret déjà présent : demander un diagnostic avant reprise."
    exit 1
  fi
done
gcloud iam service-accounts create sts-reader --project="$project" --display-name="STS pilot read-only"
gcloud iam service-accounts create sts-builder --project="$project" --display-name="STS pilot Cloud Run builder"
condition='expression=resource.name=="projects/the-s-team-sport/databases/(default)",title=sts-default-db-read,description=STS read access to default Firestore database'
gcloud projects add-iam-policy-binding "$project" --member="serviceAccount:$reader" --role=roles/datastore.viewer --condition="$condition" --quiet >/dev/null
gcloud projects add-iam-policy-binding "$project" --member="serviceAccount:$builder" --role=roles/run.builder --condition=None --quiet >/dev/null

for role in calendar atlas; do
  # Generated on this machine; never printed or written to disk.
  python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' |
    gcloud secrets create "sts-$role" --project="$project" --replication-policy=automatic --data-file=-
  gcloud secrets add-iam-policy-binding "sts-$role" --project="$project" \
    --member="serviceAccount:$reader" --role=roles/secretmanager.secretAccessor --condition=None --quiet >/dev/null
done

# Wait a short period for IAM bindings before invoking new identities.
sleep 30
mkdir "$tmp/source"
cp Dockerfile server.py requirements.txt "$tmp/source/"
# No access until the real hostname is set, even if an IAM binding were overly broad.
gcloud run deploy "$service" "${scope[@]}" --source="$tmp/source" \
  --build-service-account="projects/$project/serviceAccounts/$builder" \
  --service-account="$reader" --no-allow-unauthenticated --invoker-iam-check \
  --min-instances=0 --max-instances=1 --cpu=1 --memory=512Mi --timeout=45s \
  --set-env-vars=STS_HOST=disabled.invalid --set-secrets=STS_CALENDAR=sts-calendar:1,STS_ATLAS=sts-atlas:1

url=$(gcloud run services describe "$service" "${scope[@]}" --format='value(status.url)')
[[ $url =~ ^https://[a-z0-9.-]+\.run\.app$ ]]
policy=$(gcloud run services get-iam-policy "$service" "${scope[@]}" --format=json)
if grep -Eq 'allUsers|allAuthenticatedUsers' <<< "$policy"; then
  echo "Service toujours désactivé : droit d'invocation public détecté."
  exit 1
fi
# Also reject public grants at project level; inherited org/folder IAM may need independent review.
policy=$(gcloud projects get-iam-policy "$project" --format=json)
if ! python3 -c 'import json,sys
for b in json.load(sys.stdin).get("bindings", []):
    if not set(b.get("members", [])) & {"allUsers","allAuthenticatedUsers"}:
        continue
    role = b.get("role","")
    if role.startswith(("roles/run.","projects/","organizations/")) or role in {"roles/owner","roles/editor"}:
        sys.exit(1)
' <<< "$policy"; then
  echo "Service toujours désactivé : droit public détecté au niveau du projet, aucune politique existante modifiée."
  exit 1
fi
gcloud run services update "$service" "${scope[@]}" --update-env-vars="STS_HOST=${url#https://}"
echo "Service privé créé : $url"
echo "Test réel : uniquement des comptes de documents, aucun titre ni secret à l'écran."
"$tmp/venv/bin/python" cloud-check.py "$url"
printf '\nSTS PILOTE OK - %s\n' "$url"
