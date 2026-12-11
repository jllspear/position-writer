# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Vue d'ensemble

`position-writer` est un pont MQTT → PostgreSQL. Il s'utilise de deux façons :

- **Comme librairie** : un projet consommateur fournit ses modèles `SQLModel` et un module de parsers (`MqttParser`), puis instancie `PositionWriter(parser_module=...)`. Exemple dans `examples/geobin_writer/`.
- **En standalone** (`STANDALONE=true`, image Docker `jllspear/mqtt-writer`) : chaque message JSON reçu est stocké tel quel dans `writer.generic_payload` (colonne JSONB), sans parser personnalisé.

## Commandes

Le projet utilise `uv` (Python >= 3.13). Il n'y a pas de suite de tests automatisés : `test/` ne contient qu'un environnement Docker (PostGIS + Mosquitto + writer) pour les tests manuels.

```bash
uv sync --extra standalone          # dépendances (alembic n'est que dans l'extra "standalone")
uv run ruff check .                 # lint
uv run ruff format .                # formatage

# Environnement local : PostGIS exposé sur le port 5431 (pas 5432), Mosquitto en TLS mutuel sur 8883
docker compose -f test/docker-compose.yml up -d postgis mosquitto
# Pile complète, writer standalone + TLS construit depuis les sources
docker compose -f test/docker-compose.yml up -d --build

uv run alembic upgrade head         # migrations du mode standalone (schéma "writer")
uv run python main_standalone.py    # lancer le writer en standalone

# Image Docker
docker buildx build --platform linux/amd64 -t registry.optimaize.fr/jllspear/mqtt-writer:<version> --load .
```

Toutes les commandes doivent être lancées **depuis la racine du dépôt** : `main_standalone.py`, `alembic/env.py` et l'exemple importent via `src.position_writer`, et le `.env` est lu depuis le répertoire courant.

## Architecture

Flux d'un message :

```
MqttClientManager (paho, thread loop_forever)
  └─ process_on_message → ThreadPoolExecutor(on_message_threads)
       └─ MqttReader.on_message : decode UTF-8 → json.loads → find_parser(topic).parse_message(topic, payload)
            └─ ParsedObjectBuffer.add(...)      (objet unique, ou list/tuple ; les None sont ignorés)
BatchWriter (thread daemon) : toutes les commit_interval secondes
  └─ buffer.get_and_clear() → session.add_all() dans une seule transaction
```

Points non évidents :

- **La configuration est chargée à l'import.** `settings/__init__.py` instancie `Settings()` au niveau module et `database/__init__.py` crée `db_manager` (et donc l'engine) à l'import. Importer le package sans `.env` / variables d'environnement valides échoue immédiatement.
- **Variables d'environnement imbriquées** via `pydantic-settings` avec le délimiteur `__` (`DATABASE__HOST`, `BROKER__TOPICS`…). Voir `.env.template`.
- **`BROKER__TOPICS` change de type selon le mode** : un dict JSON `{"topic": "NomClasseParser"}` en mode librairie (la classe est résolue par `getattr(parser_module, nom)`), une liste JSON `["topic_0", ...]` en standalone (un `GenericPayloadParser` par topic).
- **Jokers MQTT dans `BROKER__TOPICS`** (depuis 0.2.2) : `MqttReader.find_parser` cherche d'abord le topic exact, puis le premier filtre configuré (`+`, `#`) qui correspond, via `topic_matches_sub` de paho ; sans correspondance, le message est journalisé et ignoré. Le reader appelle `parse_message(topic, payload)`, qui délègue par défaut à `parse(payload)` : un parser qui a besoin du topic réel la surcharge (`GenericPayloadParser` le fait pour stocker le topic du message et non le filtre). Deux filtres qui se recouvrent peuvent faire livrer le même message deux fois par le broker.
- **`PositionWriter.add_ext_to_buffer()`** permet d'injecter des objets `SQLModel` dans le buffer depuis une autre source que MQTT ; ils sont commités par le même `BatchWriter`.
- **Gestion d'erreurs** : le reader n'intercepte que `JSONDecodeError` et `pydantic.ValidationError` ; toute autre exception levée par un parser est perdue silencieusement dans le future de l'executor. En cas d'erreur DB, le `BatchWriter` journalise et **abandonne** le lot (pas de remise en buffer).
- **Pool DB** : `pool_pre_ping` / `pool_recycle` sont activés par défaut (`settings/database.py`) pour éviter les connexions mortes après une longue inactivité du writer.
- **Seul `postgresql` + `psycopg` est supporté** (`DatabaseManager.validate_config`).
- **TLS MQTT** : `BROKER__TLS=true` active TLS ; `BROKER__PORT` devient alors optionnel (8883 avec TLS, 1883 sans). `BROKER__TLS_CA_CERT`, `BROKER__TLS_CLIENT_CERT` et `BROKER__TLS_CLIENT_KEY` sont des chemins de fichiers ; leur existence n'est vérifiée qu'à la connexion (`MqttClientManager._configure_tls`), pas dans les settings, car un consommateur peut importer le package sans se connecter au broker (l'API de `pandrone-writer`). Le TLS est réappliqué à chaque `connect()` puisque le client est recréé à la reconnexion. La vérification du nom d'hôte reste active par défaut ; `BROKER__TLS_INSECURE=true` (défaut `false`) la désactive via `tls_insecure_set` de paho, la chaîne de certificats restant vérifiée (brokers de test uniquement). `BROKER__USERNAME`/`BROKER__PASSWORD` sont optionnels.
- **Pile de test en TLS mutuel** : `test/docker-compose.yml` attend le kit du broker dans `certificats/` à la racine (ignoré par git, contient une clé privée). Deux autorités distinctes : le writer vérifie le broker local avec `test/mqtt/certs/server-ca.crt`, et Mosquitto vérifie le certificat client avec `certificats/ca.crt`. Le CN du certificat client devient l'utilisateur MQTT ; `test/mqtt/config/acl` ne lui autorise que `pandrone/#`.
- **Reconnexion MQTT** : `on_disconnect` boucle avec backoff exponentiel (`first_reconnect_delay`, `reconnect_rate`, `max_reconnect_delay`, `max_reconnect_count`), recrée le client et rappelle `loop_forever()` depuis le callback.
- Le logging se fait par `print` (lancer avec `python -u` en conteneur) ; `BROKER__VERBOSE=true` trace chaque message reçu.

## Alembic

Le dossier `alembic/` du dépôt ne gère que la table du mode standalone : schéma `writer`, table de versions `writer.alembic_version`. L'image Docker exécute `alembic upgrade head` via `entrypoint.sh` avant de démarrer. Un projet consommateur qui partage la même base doit utiliser son propre historique Alembic (versionnement séparé), pas celui-ci.

## Exemple `examples/geobin_writer`

Montre l'usage en librairie (modèles + parsers + validateurs Pydantic). Attention : ses parsers importent `position_writer.database.custom_models`, un module qui n'existe plus dans le package — les imports sont à corriger (vers `examples.geobin_writer.models...`) avant de l'exécuter.
