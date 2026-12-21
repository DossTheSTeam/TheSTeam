"""Owner-run repair: preserve existing Firestore indexes and add STS collection scope."""
import copy
import json
import subprocess
import time
import urllib.request
import urllib.error

PROJECT = "the-s-team-sport"
BASE = "https://firestore.googleapis.com/v1/projects/" + PROJECT + "/databases/(default)/collectionGroups/"
TARGETS = [("events", "date", "ASCENDING"), ("posts", "created_time", "DESCENDING")]

def revised(indexes, field, order):
    def matches(i, scope):
        return i.get("queryScope") == scope and any(
            f.get("fieldPath") in (field, "*") and f.get("order") == order
            for f in i.get("fields", []))
    if any(matches(i, "COLLECTION") for i in indexes):
        return None
    candidate = next((i for i in indexes if matches(i, "COLLECTION_GROUP")), None)
    if not candidate:
        raise ValueError(f"{field}: index existant inattendu, arrêt.")
    if any(i.get("state") not in (None, "READY") for i in indexes):
        raise ValueError(f"{field}: opération d'index préexistante, attendre.")
    result = copy.deepcopy(indexes)
    new = copy.deepcopy(candidate)
    new["queryScope"] = "COLLECTION"
    result.append(new)
    for i in result:
        i.pop("state", None)
        i.pop("name", None)
        for f in i.get("fields", []):
            if f.get("fieldPath") == "*":
                f["fieldPath"] = field
    return result

def main():
    token = subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()
    def request(url, body=None, method=None, auth=token, extra=None):
        headers = {"Authorization": "Bearer " + auth, "Content-Type": "application/json"}
        headers.update(extra or {})
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=60) as res:
            return json.load(res)
    fields = []
    for group, field, order in TARGETS:
        url = BASE + group + "/fields/" + field
        config = request(url)
        indexes = config["indexConfig"]["indexes"]
        new = revised(indexes, field, order)
        if new is not None:
            fields.append((group, field, url, indexes, new))
        print(f"{group}.{field}: " + ("ajout prévu, index existants conservés" if new is not None else "déjà présent"))
    if fields:
        if input("Saisir AJOUTER pour valider les index (stockage facturable possible) : ") != "AJOUTER":
            return
        for group, field, url, old, new in fields:
            if request(url)["indexConfig"]["indexes"] != old:
                raise RuntimeError(f"{group}.{field}: configuration modifiée entre-temps. Arrêt.")
            operation = request(url + "?updateMask=indexConfig", {"indexConfig": {"indexes": new}}, "PATCH")
            print(f"{group}.{field}: création demandée.")
            if operation.get("error"):
                raise RuntimeError(str(operation["error"]))
    for _ in range(60):
        ready = True
        for group, field, order in TARGETS:
            cfg = request(BASE + group + "/fields/" + field)["indexConfig"]["indexes"]
            for scope in ("COLLECTION", "COLLECTION_GROUP"):
                ready &= any(i.get("queryScope") == scope and i.get("state") == "READY" and
                             any(f.get("order")==order and f.get("fieldPath") in (field, "*")
                                 for f in i.get("fields", [])) for i in cfg)
        if ready:
            print("STS INDEX OK : les quatre index sont prêts.")
            break
        time.sleep(10)
    else:
        print("Index en cours de construction. Attendre leur état READY avant le test.")
        return
    url = subprocess.check_output(["gcloud","run","services","describe","sts-api-readonly",
                                   "--project="+PROJECT,"--region=europe-west1","--format=value(status.url)"], text=True).strip()
    import re
    if not re.fullmatch(r"https://[a-z0-9.-]+\.run\.app", url):
        raise RuntimeError("Hôte Cloud Run inattendu.")
    identity = subprocess.check_output(["gcloud","auth","print-identity-token"], text=True).strip()
    def status(path, headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(url+"/v1/"+path, headers=headers), timeout=60) as res:
                body = json.load(res)
                return res.status, len(body.get("items", []))
        except urllib.error.HTTPError as error:
            return error.code, 0
    assert status("events", {})[0] in (401,403), "Accès anonyme non refusé"
    for role, allowed, forbidden in [("calendar","events","news"),("atlas","news","events")]:
        key = subprocess.check_output(["gcloud","secrets","versions","access","1",
                                      "--secret=sts-"+role,"--project="+PROJECT], text=True).strip()
        assert status(allowed,{"X-STS-Key":key})[0] in (401,403), "Accès sans identité Google non refusé"
        headers = {"Authorization":"Bearer "+identity,"X-STS-Key":key}
        code, count = status(allowed,headers)
        print(f"{role}: HTTP {code}, {count} documents")
        if code != 200:
            raise RuntimeError(f"Lecture {role} indisponible")
        assert status(forbidden,headers)[0] == 403, "Accès croisé non refusé"
    print("STS PILOTE OK - " + url)

if __name__ == "__main__":
    main()
