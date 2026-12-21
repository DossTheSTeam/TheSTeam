# STS · pilote de lecture Firestore

Le pilote est indépendant du client FlutterFlow. Aucun déploiement automatique prévu.
Schéma de référence dans lib/backend/schema sur flutterflow au 060047c.
Vérifier la correspondance avec la production avant activation, en particulier les heures et la visibilité des titres de club.

| Identité | GET | Outil MCP |
| --- | --- | --- |
| Calendrier | /v1/events | get_events |
| Calendrier | /v1/duplicates | check_duplicates |
| Atlas | /v1/news | get_news |

Le calendrier couvre aujourd'hui et les six jours suivants à Paris, tous sports confondus.
Les doublons potentiels reposent sur la date locale, la compétition et les noms des deux équipes dans le même ordre. Vérifier les reports et les variantes de noms manuellement.
Les titres sur sept jours proviennent de posts et ne prouvent ni la publication dans le fil ni l'adhésion au club. Réserver cette lecture à un opérateur habilité à consulter tous ces titres. Aucun accès utilisateur final. Au-delà de 300 documents la lecture échoue explicitement. Les champs absents peuvent exclure des documents de la recherche. Ne jamais déduire une autorisation de création de ces résultats.

## Tests hors ligne

Python 3.12 dans ce dossier.

    python -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python -m unittest -v

Les tests simulent les réponses Firestore et passent par les deux transports. Ils ne valident pas IAM, le serveur de métadonnées ni la configuration de la base réelle.

## Préparation du pilote privé

1. Vérifier les règles publiées et le schéma dans Firebase. Le fichier firebase/firestore.rules du dépôt contient des écritures inconditionnelles. Ne pas le déployer tel quel.
2. Préparer un service Cloud Run privé, sans accès anonyme, avec une identité dédiée en lecture seule. La requête runQuery utilise le jeton du service de métadonnées et IAM, indépendamment des règles client. IAM peut donner accès à davantage de collections que les projections du code. Pour une isolation stricte, utiliser une base dédiée avec uniquement les données approuvées et adapter ROOT.
3. Injecter via Secret Manager STS_CALENDAR et STS_ATLAS, deux secrets distincts générés chacun avec secrets.token_urlsafe(32). STS_HOST doit être le nom d’hôte exact du service sans protocole. Ne pas stocker de clé JSON dans ce dépôt. Restreindre les appelants IAM, plafonner les instances et surveiller les coûts de lecture.
4. Lancer uvicorn server:application --factory --host 0.0.0.0 --port 8080 --no-access-log derrière le contrôle IAM. Le client serveur fournit un jeton d’identité Cloud Run et X-STS-Key pour son rôle. MCP utilise POST /mcp en HTTP sans état. Cette interface privée ne fournit pas OAuth pour ChatGPT.
5. Contrôler une rencontre et un titre connus, tester un accès croisé refusé, puis vérifier les journaux. Révoquer un accès en retirant le droit d’invocation et en remplaçant son secret sur toutes les révisions actives.

Aucune route d’écriture. Avant toute évolution, reproduire le fonctionnement du formulaire FlutterFlow, vérifier l’identité modératrice et les adhésions acceptées, garantir une seule création même en cas de relance, vérifier les notifications normales et relire le résultat. Ne pas modifier les cotes, résultats, points ou soldes.
