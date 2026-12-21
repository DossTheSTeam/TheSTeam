#!/usr/bin/env bash
# First installation only. No account creation, IAM grants or secret creation.
set -euo pipefail
cd "$(dirname "$0")"
project=the-s-team-sport
service=sts-api-readonly
identity="sts-reader@$project.iam.gserviceaccount.com"
region=${1:-}
if [[ ! $region =~ ^[a-z]+-[a-z]+[0-9]+$ ]]; then
  echo 'Usage: bash deploy.sh REGION [--apply]' >&2
  exit 2
fi
scope=(--project="$project" --region="$region")
printf 'Project %s, region %s, service %s, identity %s\n' "$project" "$region" "$service" "$identity"
if [[ ${2:-} != --apply ]]; then
  echo 'Preview only. No network calls. Requires reviewed IAM, two secrets, Cloud Build and Artifact Registry.'
  exit 0
fi
command -v gcloud >/dev/null
python -m unittest -q
python smoke.py
services=$(gcloud run services list "${scope[@]}" --format='value(metadata.name)')
if grep -Fxq "$service" <<< "$services"; then
  echo 'Service already exists. Review it before any update.' >&2
  exit 1
fi
gcloud iam service-accounts describe "$identity" --project="$project" --format='value(email)'
refs=()
for role in calendar atlas; do
  name=sts-$role
  version=$(gcloud secrets versions describe latest --secret="$name" --project="$project" --format='value(name)')
  version=${version##*/}
  [[ $version =~ ^[0-9]+$ ]]
  refs+=("STS_${role^^}=$name:$version")
done
# Upload only the three runtime files. First revision denies every external Host.
src=$(mktemp -d)
trap 'rm -rf -- "$src"' EXIT
cp Dockerfile server.py requirements.txt "$src/"
gcloud run deploy "$service" "${scope[@]}" --source="$src" \
  --service-account="$identity" --no-allow-unauthenticated --invoker-iam-check \
  --min-instances=0 --max-instances=1 --cpu=1 --memory=512Mi --timeout=45s \
  --set-env-vars=STS_HOST=disabled.invalid --set-secrets="${refs[0]},${refs[1]}"
url=$(gcloud run services describe "$service" "${scope[@]}" --format='value(status.url)')
[[ $url =~ ^https://[a-z0-9.-]+\.run\.app$ ]]
gcloud run services update "$service" "${scope[@]}" --update-env-vars="STS_HOST=${url#https://}"
policy=$(gcloud run services get-iam-policy "$service" "${scope[@]}" --format=json)
if grep -Eq 'allUsers|allAuthenticatedUsers' <<< "$policy"; then
  echo 'Unexpected broad access. Review IAM immediately.' >&2
  exit 1
fi
printf 'Private service %s. Verify inherited IAM, then perform authorized read tests.\n' "$url"
