"""Owner-only verification from Cloud Shell. No data or credentials in terminal output."""
import subprocess
import sys
import httpx
import re

project = "the-s-team-sport"
url = sys.argv[1]
if not re.fullmatch(r"https://[a-z0-9.-]+\.run\.app", url):
    raise SystemExit("URL Cloud Run inattendue")
def gcloud(*args):
    return subprocess.check_output(["gcloud", *args], text=True).strip()

# User credentials stay in their Cloud Shell and never appear in command arguments.
token = gcloud("auth", "print-identity-token")
def check(condition, message):
    if not condition:
        raise SystemExit(message)
with httpx.Client(timeout=40, follow_redirects=False) as client:
    check(client.get(url + "/v1/events").status_code in (401, 403), "Accès anonyme non refusé")
    for role, resource, forbidden in (("calendar", "events", "news"), ("atlas", "news", "events")):
        key = gcloud("secrets", "versions", "access", "1", "--secret=sts-"+role, "--project="+project)
        headers = {"Authorization": "Bearer "+token, "X-STS-Key": key}
        check(client.get(url+"/v1/"+resource, headers={"X-STS-Key":key}).status_code in (401,403),
              "Invocation sans identité Google non refusée")
        response = client.get(url+"/v1/"+resource, headers=headers)
        check(response.status_code == 200, f"Lecture {role} : HTTP {response.status_code}")
        result = response.json()
        check(isinstance(result.get("items"), list), "Retour incomplet")
        check(client.get(url+"/v1/"+forbidden, headers=headers).status_code == 403, "Accès croisé non refusé")
        print(role + " : " + str(len(result["items"])) + " documents ; contrôle d'accès OK")
