# 🇹🇳 TuniSkill-DID — Auditeur de compétences Université→Industrie & certificats W3C vérifiables

> **DS2 2026–2027 · Track 6** · ISG Tunis · basé sur le starter template officiel `tunisovereign-ds2-starter-template`
> Django 6 · DRF + SimpleJWT · Strawberry GraphQL + DataLoader · gRPC proto3 · Django Channels · IsolationForest ·
> LangGraph + PostgresSaver · FastMCP · Solidity / Foundry Anvil · Web3.py · n8n · Streamlit

Un·e étudiant·e soumet son projet Python et écrit en darja *« 3malt projet Django, n7eb na3ref chnowa ynaqesni bech
nekhdem f Europe »*. Voici ce qui se passe ensuite :
1. L'agent **audite le code sans l'exécuter** : complexité, secrets en clair, injections SQL, plagiat.
2. Il croise ce résultat avec les **métriques des sandboxes**, reçues par gRPC, et le **ML** (IsolationForest + z-score).
3. Il mesure l'**écart avec le marché de l'emploi** (UE / Tunisie) via le serveur **MCP**.
4. Si le projet est refusé, il demande une correction et **reboucle**.
5. Sinon, il pose **3 questions d'oral socratiques** puis **attend la validation de l'encadrant**.
6. Après validation, il émet un **certificat W3C** dont seule l'empreinte (commitment salé) est ancrée sur la
   blockchain. Un employeur peut ensuite le vérifier publiquement.

---

## ✅ État vérifié

| Vérification | Résultat |
|---|---|
| `python -m pytest` (SQLite + Foundry Anvil) | **61 tests OK** (sans Anvil : 49 OK, 12 tests blockchain ignorés) |
| Même suite sur **PostgreSQL 16** (checkpointing `PostgresSaver`) | **61 tests OK** |
| Bout en bout natif : PostgreSQL + Redis + **Anvil réel** + Daphne + serveur gRPC + simulateur + n8n factice | OK : 288 lectures gRPC, plagiat détecté, agent lancé, certificat ancré (tx réelle), vérification publique OK, falsification détectée |
| WebSocket entre processus (serveur gRPC → Redis → Daphne → client) | OK (télémétrie, anomalies, étapes de l'agent) |
| Dashboard Streamlit (smoke test `AppTest` contre le backend réel) | 5 onglets, 0 exception |
| `docker compose config` | valide (8 services) |
| `docker compose up` | ⚠️ **non exécuté ici** : Docker Hub était inaccessible depuis l'environnement de développement. À tester chez vous en premier. |
| Workflows n8n | JSON validés (connexions cohérentes), ⚠️ **non importés dans un vrai n8n**. Identifiants Telegram/SMTP à configurer. |

---

## 🏗️ Architecture

```text
 Sandbox simulator ──gRPC stream (HMAC)──► gRPC server ──► EvaluationReading ──signal──► ML (IsolationForest + z-score)
                                                                                          │ CRITICAL
 Étudiant (darja) ──REST /darja-intent/──┐                                                ▼
 n8n Telegram ──────REST (X-Service-Token)┴──────────────► LangGraph agent (checkpoint PostgreSQL)
                                                            intake → code_audit → ml_verification → market_alignment
                                                               ▲                                       │ MCP (stdio)
                                                               └── await_resubmission ◄── resubmission ◄┤ refusé
                                                                                                        ▼ éligible
                                                            socratic_questions → mentor_gate (interrupt) → mint_credential
                                                                                                        │ Web3.py
 Dashboard Streamlit ◄── GraphQL / REST / WebSocket ──── Django 6 ◄──────────────────────────── TuniSovereignLedger.sol (Anvil)
 n8n ◄── webhook sortant (CRITICAL_ANOMALY, CREDENTIAL_MINTED, ...) ── Django          n8n cron 06:00 ──► /external-jobmarket/
```

| Couche | Fichiers |
|---|---|
| 1. Modèles, 4 rôles, JWT, REST | `backend/tunisovereign_core/models.py`, `api_rest.py`, `authentication.py`, `config/urls.py` |
| 2. GraphQL + DataLoader | `backend/tunisovereign_core/schema_graphql.py` |
| 2. gRPC | `protos/tunisovereign.proto` (inchangé), `grpc_service/server.py` |
| 3. Simulateur + ML | `simulator/tunisian_simulator.py`, `backend/tunisovereign_core/ml_anomaly.py`, `signals.py` |
| 4. Agent + MCP + skills | `agent/langgraph_agent.py`, `mcp_server/tunisovereign_mcp.py`, `agent/skills/`, `AGENTS.md` |
| 5. Blockchain + ZK + VC | `contracts/TuniSovereignLedger.sol`, `contracts/web3_zk_client.py`, `agent/skills/…` (minter) |
| 6. Dashboard, WebSocket, n8n, Docker | `dashboard/`, `consumers.py`, `notifications.py`, `workflows/`, `docker-compose.yml` |

---

## 🚀 Démarrage avec Docker (une commande)

```bash
cp .env.example .env          # changez DJANGO_SECRET_KEY, GRPC_HMAC_SECRET, N8N_SERVICE_TOKEN
docker compose up --build
```

Au démarrage, le conteneur `django` exécute `migrate`, puis `deploy_contract` (sur Anvil), puis `seed_demo`, puis Daphne.
Le `simulator` envoie ensuite une fois les données des sandboxes, avec un plagiat injecté sur `PRJ-SFX-001`.

| Service | URL |
|---|---|
| API REST / admin | http://localhost:8000/api/v1/ · http://localhost:8000/admin/ |
| GraphQL (GraphiQL) | http://localhost:8000/graphql/ (header `Authorization: Bearer <JWT>`) |
| WebSocket | ws://localhost:8000/ws/live/?token=<JWT> |
| gRPC | localhost:50051 |
| Dashboard | http://localhost:8501 |
| n8n | http://localhost:5678 : importez les 3 fichiers de `workflows/` (menu *Import from file*) |
| Anvil | http://localhost:8545 (ChainID 31337) |

LLM : renseignez `GROQ_API_KEY` (gratuit) **ou** lancez `docker compose --profile ollama up` et définissez `OLLAMA_MODEL`.
Sans LLM, l'agent fonctionne quand même : questions et feedback sont alors générés de façon déterministe.

## 💻 Démarrage local (sans Docker, « Option B » du template)

Il faut Python ≥ 3.12, PostgreSQL et Redis (ou rien du tout pour SQLite), et [Foundry Anvil](https://getfoundry.sh).

```bash
python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env                  # POSTGRES_HOST= (vide) => SQLite
anvil &                                # blockchain locale
python manage.py migrate && python manage.py deploy_contract && python manage.py seed_demo
daphne -b 0.0.0.0 -p 8000 config.asgi:application &      # REST + GraphQL + WebSocket
python grpc_service/server.py &                          # gRPC
python simulator/tunisian_simulator.py --inject PRJ-SFX-001:PLAGIARISM:9
streamlit run dashboard/streamlit_command_center.py
```

## 👥 Comptes de démo (`seed_demo`, mot de passe `DEMO_PASSWORD`, par défaut `Demo@2026!`)

| Utilisateur | Rôle | Remarque |
|---|---|---|
| `admin` | NATIONAL_ADMIN | superuser Django |
| `mentor_tunis`, `mentor_sfax`, `mentor_sousse`, `mentor_monastir`, `mentor_gafsa` | MENTOR_AUDITOR | un par université |
| `amira` (PRJ-TUN-001, code propre) · `youssef` (PRJ-TUN-002, code avec failles) | STUDENT | ISG Tunis, archives `.zip` réelles |
| `salma`, `mehdi`, `ines`, `karim` | STUDENT | projets alimentés uniquement par le simulateur |
| `agent` | AGENT_SERVICE | compte technique |

Les employeurs **n'ont pas de compte** : ils vérifient un certificat via `POST /api/v1/credentials/verify/`.

---

## 🎬 Scénario de la vidéo (5–10 min)

1. `docker compose up` : montrer les 8 services.
2. **gRPC** : `python simulator/tunisian_simulator.py --seed 7 --inject PRJ-GAF-001:SECRET_LEAK:5`. Montrer `IngestAck`, puis le dashboard (onglet 2) : courbes, anomalie CRITICAL et flux WebSocket.
3. **Agent (darja)** : dans l'onglet 3, sur `PRJ-TUN-001`, envoyer le message darja. Montrer la trace des nœuds, les outils MCP, les skills et les 3 questions socratiques.
4. **Boucle d'auto-correction** : sur `PRJ-TUN-002` (secret + injection SQL), on obtient `AWAITING_RESUBMISSION` avec le feedback.
   Envoyer la version corrigée (`demo_data/submissions/leaky_shop_fixed/`), puis cliquer « relancer » dans le dashboard.
   Le nœud `code_audit` apparaît **deux fois** dans la trace :
   ```bash
   (cd demo_data/submissions/leaky_shop_fixed && zip -q /tmp/fixed.zip *.py)
   TOKEN=$(curl -s -X POST localhost:8000/api/auth/login/ -d "username=youssef&password=Demo@2026!" | python -c "import sys,json;print(json.load(sys.stdin)['access'])")
   ID=$(curl -s -H "Authorization: Bearer $TOKEN" localhost:8000/api/v1/projects/ | python -c "import sys,json;print(json.load(sys.stdin)[0]['id'])")
   curl -X PATCH -H "Authorization: Bearer $TOKEN" -F source_archive=@/tmp/fixed.zip localhost:8000/api/v1/projects/$ID/
   ```
5. **Porte humaine** : l'encadrant approuve. On obtient `CREDENTIAL_MINTED`, avec le tx hash Anvil.
6. **Vérificateur** (onglet 4) : vérifier le certificat (✅), puis modifier le score dans le JSON (❌ falsification détectée).
7. **GraphQL** : la requête imbriquée université → projets → anomalies → exécutions → reçus fait **6 requêtes SQL**, quel que soit le volume.
8. **ML** (onglet 5) : tableau Precision / Recall / F1.

## 🔌 Endpoints principaux

| Méthode | Endpoint | Rôle requis |
|---|---|---|
| POST | `/api/auth/register/` · `/api/auth/login/` · `/api/auth/refresh/` | public (l'inscription crée toujours un STUDENT, sauf si c'est un admin qui crée le compte) |
| GET/POST | `/api/v1/universities/` | lecture : connecté · écriture : NATIONAL_ADMIN |
| GET/POST/PATCH | `/api/v1/projects/` (upload `.zip`) | données filtrées par rôle · création : STUDENT · resoumission : propriétaire |
| GET/POST | `/api/v1/telemetry/` | lecture filtrée · écriture REST : encadrant / admin / agent |
| GET | `/api/v1/anomalies/` | MENTOR_AUDITOR, NATIONAL_ADMIN, AGENT_SERVICE |
| GET, POST `…/resume/` | `/api/v1/agent-executions/<thread_id>/` | approbation : encadrant / admin · resoumission : propriétaire |
| GET | `/api/v1/zk-receipts/` | filtré par rôle |
| POST | `/api/v1/darja-intent/` (`text` ou `audio`) | STUDENT (son projet) ou n8n (`X-Service-Token` + `student_username`) |
| POST | `/api/v1/external-jobmarket/` | n8n (`X-Service-Token`) ou NATIONAL_ADMIN |
| POST | `/api/v1/credentials/verify/` | **public** |

---

## 📊 Correspondance avec le barème

| Critère | Où / comment | Test(s) |
|---|---|---|
| 1.1 REST | ViewSets, filtres `django-filter`, validation, codes 201/400/401/403/404/409 | `test_auth_and_rest.py` |
| 1.2 GraphQL + DataLoader | 4 DataLoaders, **6 requêtes constantes** (≈25 et en hausse sans DataLoader) | `test_graphql.py` |
| 1.3 gRPC | client-streaming + unaire, signature HMAC vérifiée, paquets forgés rejetés | `test_grpc_and_simulator.py` |
| 2.1 Modèles + UML | `TextChoices`, index et contraintes `Meta` (Check / Unique) | `test_admin_creates_university…` |
| 2.2 JWT + 4 rôles | claims personnalisés, refresh, permissions, `.env` | `test_auth_and_rest.py` |
| 3.1 Simulateur | cycle journalier, rapprochement de la deadline, courbe d'apprentissage, seed fixe, injection étiquetée | `test_grpc_and_simulator.py` |
| 3.2 ML + P/R/F1 | hybride : **P = 0,83 · R = 1,00 · F1 = 0,91** sur 960 soumissions, 24 anomalies | `test_ml_benchmark…` |
| 4.1 LangGraph | `StateGraph`, arêtes conditionnelles, **cycle**, 2 `interrupt()`, `PostgresSaver`, Groq/Ollama | `test_agent_mcp_ml.py` |
| 4.2 FastMCP | 2 ressources, 2 outils, 1 prompt, appelés **via le protocole MCP** (stdio) | `test_mcp_server_exposes…` |
| 4.3 Skills | 4 skills (darja, AST, marché, VC) + `SKILL.md` + `AGENTS.md` | `test_skills.py` (14 tests) |
| 5.1 Solidity + Web3 | vrai déploiement, vraies transactions, `tx_hash` stocké | `test_blockchain.py` |
| 5.2 ZK / commitment | `SHA256(did ‖ skill ‖ level ‖ score ‖ seuil ‖ sel aléatoire)`, aucune donnée personnelle on-chain | `test_clean_project_flow…` |
| 6.1 Dashboard + WS + n8n | 4 blocs + onglet ML, `/ws/live/`, 3 workflows | `test_websocket…` |
| 6.2 Docker + README | `docker-compose.yml`, ce README | `docker compose config` |

## 🧠 Choix techniques et limites (à connaître pour l'oral)

- **IsolationForest seul obtient F1 = 0 sur ce benchmark.** Une valeur extrême sur *une seule* variable, hors de la
  plage d'entraînement (par exemple une similarité de 90 % alors que les valeurs normales vont de 0 à 50 %), finit
  dans la même feuille que les points du bord : elle n'est presque pas « isolée ». C'est pourquoi le détecteur
  combine les règles du tableau 2 de l'énoncé (plagiat ≥ 80 %, faille ≥ 1), un z-score sur les **hausses** du taux de
  tests (plancher de bruit = 5 points), et IsolationForest pour les cas atypiques non couverts par les règles.
- **L'agent est un pipeline Plan-and-Solve avec boucle d'auto-correction et portes humaines**, pas une boucle ReAct
  libre où le LLM choisit ses outils. Les décisions (éligibilité, seuils) sont déterministes, via les outils MCP. Le LLM
  sert aux questions d'oral et au feedback. Ce choix est volontaire : une décision de certification doit être auditable.
- **Le commitment salé n'est pas une preuve à divulgation nulle complète** : le score et le seuil sont publics sur la
  chaîne (le contrat les vérifie), mais l'identité ne l'est pas. Un circuit Circom prouvant `score ≥ seuil` sans
  révéler le score serait l'étape suivante.
- **Le code des étudiants n'est jamais exécuté** (audit AST seulement). Le taux de tests réussis vient des sandboxes,
  jouées ici par le simulateur.
- **Notes vocales** : prises en charge par l'API (`audio` → Groq Whisper, clé requise). Le workflow n8n Telegram ne
  transmet que le texte.
- **Telegram** : le mapping utilisateur Telegram = nom d'utilisateur de la plateforme est une hypothèse du workflow 02.
- La clé privée de `.env.example` est la clé **publique de test** d'Anvil (compte #0). Ne l'utilisez jamais sur un vrai réseau.

## 📦 Dépendances : uniquement ce que demande l'énoncé

Django 6, DRF, SimpleJWT, Strawberry GraphQL, Channels (+ Daphne, channels-redis), grpcio / protobuf, scikit-learn,
LangGraph (+ checkpoint PostgreSQL), langchain-groq / langchain-ollama, mcp (FastMCP), Web3.py, Streamlit + Plotly,
pytest / pytest-django pour les tests, et python-dotenv pour lire `.env` en local. Les tests de blockchain utilisent
**Foundry Anvil** (l'outil demandé), pas une blockchain simulée.

## 🔧 Problèmes du template corrigés

1. Le **projet Django n'existait pas** (pas de `manage.py`, `settings.py`, `urls.py`, migrations) : créé.
2. `langgraph_agent.py` **plantait** (`TypeError: soil_moisture_pct`) et n'utilisait ni `StateGraph`, ni checkpointer, ni LLM : réécrit.
3. Le serveur gRPC **n'enregistrait pas le service** et renvoyait des `dict` au lieu de messages protobuf : corrigé ; le simulateur envoie maintenant réellement par gRPC.
4. GraphQL renvoyait des **données écrites en dur**, avec un DataLoader jamais utilisé : remplacé par de vraies requêtes batchées.
5. Le `tx_hash` était **simulé** (un SHA-256) : il y a maintenant un vrai déploiement et de vraies transactions signées.
6. Le `Dockerfile` utilisait **Python 3.11, incompatible avec Django 6** (qui exige Python ≥ 3.12) : passage à `python:3.13-slim`.
7. `docker-compose` n'avait **pas de service Django, gRPC ni simulateur**, utilisait `.env.example` et `localhost` entre conteneurs : corrigé.
8. Le workflow n8n n'avait **aucune connexion** entre ses nœuds : 3 workflows reliés.
9. `mcp>=1.1` installe aujourd'hui **mcp 2.x, où `FastMCP` a été renommé** : version fixée à `mcp<2`.

## 🧪 Tests

```bash
python -m pytest -q                                      # 61 tests ; Anvil requis pour les 12 tests blockchain
                                                         # (anvil dans le PATH, ou ANVIL_BIN=C:\foundry\anvil.exe dans .env)
POSTGRES_HOST=localhost python -m pytest -q              # sur PostgreSQL (PostgresSaver)
docker compose run --rm django python -m pytest -q       # dans le conteneur
```
