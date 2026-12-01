"""
TuniSkill-DID programmatic command center (Streamlit + Plotly).
Everything goes through the backend's public interfaces: GraphQL (map), REST (telemetry, agent, receipts),
WebSocket (live feed). Run:  streamlit run dashboard/streamlit_command_center.py
"""
import json
import os
import sys

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

API = os.getenv("DJANGO_URL", "http://localhost:8000")
WS = API.replace("http", "ws", 1) + "/ws/live/"
USER = os.getenv("DASHBOARD_USERNAME", "admin")
PASSWORD = os.getenv("DASHBOARD_PASSWORD", os.getenv("DEMO_PASSWORD", "Demo@2026!"))
SERVICE_TOKEN = os.getenv("N8N_SERVICE_TOKEN", "")
COORDS = {"Tunis": (36.81, 10.18), "Sfax": (34.74, 10.76), "Sousse": (35.83, 10.64), "Monastir": (35.77, 10.83),
          "Gafsa": (34.43, 8.78), "Kairouan": (35.68, 10.10), "Gabès": (33.88, 10.10), "Bizerte": (37.27, 9.87),
          "Nabeul": (36.45, 10.73), "Jendouba": (36.50, 8.78), "Kasserine": (35.17, 8.83), "Médenine": (33.35, 10.50)}

st.set_page_config(page_title="TuniSkill-DID Command Center", layout="wide")


@st.cache_resource(ttl=3000)
def jwt():
    res = requests.post(f"{API}/api/auth/login/", data={"username": USER, "password": PASSWORD}, timeout=10)
    res.raise_for_status()
    return res.json()["access"]


def get(path, **params):
    res = requests.get(f"{API}{path}", params=params, headers={"Authorization": f"Bearer {jwt()}"}, timeout=15)
    res.raise_for_status()
    return res.json()


def post(path, payload, headers=None):
    headers = headers or {"Authorization": f"Bearer {jwt()}"}
    return requests.post(f"{API}{path}", json=payload, headers=headers, timeout=120)


st.title("TuniSkill-DID — University-to-Industry Skills Auditor & W3C Credential Ledger")
st.caption(f"DS2 2026–2027 · Track 6 · ISG Tunis — backend {API} (logged in as {USER})")
try:
    jwt()
except requests.RequestException as exc:
    st.error(f"Backend unreachable or login failed: {exc}")
    st.stop()

tab_map, tab_live, tab_agent, tab_chain, tab_ml = st.tabs(
    ["1. Carte des gouvernorats", "2. Télémétrie & anomalies", "3. Console agent (Darja)",
     "4. Vérificateur blockchain", "5. Métriques ML"])

# ------------------------------------------------------------------ 1. Governorate geo-map (GraphQL)
with tab_map:
    query = """{ universities { name governorate minCompetencyThreshold
                 projects { projectCode isCredentialActive anomalies { severity } } } }"""
    res = requests.post(f"{API}/graphql/", json={"query": query},
                        headers={"Authorization": f"Bearer {jwt()}"}, timeout=15).json()
    rows = []
    for u in res["data"]["universities"]:
        lat, lon = COORDS.get(u["governorate"], (34.0, 9.5))
        projects = u["projects"]
        rows.append({"université": u["name"], "gouvernorat": u["governorate"], "lat": lat, "lon": lon,
                     "projets": len(projects),
                     "certificats": sum(p["isCredentialActive"] for p in projects),
                     "anomalies critiques": sum(a["severity"] == "CRITICAL" for p in projects for a in p["anomalies"])})
    df = pd.DataFrame(rows)
    fig = px.scatter_map(df, lat="lat", lon="lon", size=df["projets"].clip(lower=1) * 8, color="anomalies critiques",
                         hover_name="université", hover_data=["gouvernorat", "projets", "certificats"],
                         color_continuous_scale="OrRd", zoom=5.3, center={"lat": 34.8, "lon": 9.8}, height=520,
                         map_style="carto-positron")
    st.plotly_chart(fig, width="stretch")
    st.dataframe(df.drop(columns=["lat", "lon"]), width="stretch", hide_index=True)

# ------------------------------------------------------------------ 2. Live telemetry & anomalies
with tab_live:
    projects = get("/api/v1/projects/")
    codes = [p["project_code"] for p in projects]
    code = st.selectbox("Projet", codes, key="live_project")

    @st.fragment(run_every="5s")
    def telemetry_panel():
        readings = pd.DataFrame(get("/api/v1/telemetry/", project__project_code=code))
        if readings.empty:
            st.info("Aucune mesure : lancez le simulateur gRPC.")
            return
        readings["timestamp"] = pd.to_datetime(readings["timestamp"])
        wide = readings.pivot_table(index="timestamp", columns="metric_type", values="value").reset_index()
        c1, c2 = st.columns(2)
        c1.plotly_chart(px.line(wide, x="timestamp", y=[c for c in ("TEST_PASS",) if c in wide], markers=True,
                                title="Taux de tests réussis (%) — seuil 85%").add_hline(y=85, line_dash="dash"),
                        width="stretch")
        c2.plotly_chart(px.line(wide, x="timestamp", y=[c for c in ("AST_SIMILARITY",) if c in wide], markers=True,
                                title="Similarité AST max (%) — plagiat ≥ 80%").add_hline(y=80, line_dash="dash"),
                        width="stretch")
        anomalies = get("/api/v1/anomalies/", project__project_code=code)
        st.subheader(f"Anomalies ({len(anomalies)})")
        if anomalies:
            st.dataframe(pd.DataFrame(anomalies)[["detected_at", "severity", "anomaly_type", "isolation_forest_score",
                                                  "z_score", "forecasted_test_pass_next"]],
                         width="stretch", hide_index=True)

    @st.fragment(run_every="3s")
    def live_feed():
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect

        events = st.session_state.setdefault("events", [])
        try:
            with connect(f"{WS}?token={jwt()}", open_timeout=3) as ws:
                try:
                    while True:
                        events.insert(0, json.loads(ws.recv(timeout=1)))
                except TimeoutError:
                    pass
        except (OSError, WebSocketException) as exc:
            st.warning(f"WebSocket indisponible : {exc}")
        del events[30:]
        st.subheader("Flux temps réel (WebSocket /ws/live/)")
        st.dataframe(pd.DataFrame([{"event": e["event"], **e["payload"]} for e in events]),
                     width="stretch", hide_index=True)

    telemetry_panel()
    live_feed()

# ------------------------------------------------------------------ 3. Darja agent console & loop trace
with tab_agent:
    owners = {p["project_code"]: p["owner"] for p in projects}
    with st.form("darja"):
        c1, c2 = st.columns([1, 3])
        target = c1.selectbox("Projet", codes)
        text = c2.text_input("Message de l'étudiant (darja / arabizi / français)",
                             "3malt projet Django, n7eb na3ref chnowa ynaqesni bech nekhdem f Europe")
        send = st.form_submit_button("Lancer l'agent LangGraph")
    if send:
        if not SERVICE_TOKEN:
            st.error("N8N_SERVICE_TOKEN manquant : la console envoie le message au nom de l'étudiant comme n8n.")
        else:
            with st.spinner("Agent en cours : audit AST → ML → MCP → politique..."):
                r = post("/api/v1/darja-intent/", {"project_code": target, "text": text,
                                                   "student_username": owners[target]},
                         headers={"X-Service-Token": SERVICE_TOKEN})
            (st.success if r.ok else st.error)(r.json().get("final_recommendation") or r.json())

    executions = get("/api/v1/agent-executions/")
    if executions:
        labels = {f"{e['project_code']} · {e['status']} · {e['thread_id']}": e for e in executions}
        e = labels[st.selectbox("Exécution", list(labels))]
        c1, c2, c3 = st.columns(3)
        c1.metric("Statut", e["status"])
        c2.metric("Couverture marché", f"{e['confidence_score']:.0%}")
        c3.metric("Déclencheur", e["trigger_source"])
        st.write("**Trace des nœuds (LangGraph)**")
        st.dataframe(pd.DataFrame(e["node_trace"]), width="stretch", hide_index=True)
        st.write("**Outils MCP :**", ", ".join(e["mcp_tools_invoked"]), " — **Skills :**", ", ".join(e["skills_executed"]))
        if e["socratic_questions"]:
            st.write("**Questions socratiques :**")
            for q in e["socratic_questions"]:
                st.write(f"- {q}")
        st.info(e["final_recommendation"])
        url = f"/api/v1/agent-executions/{e['thread_id']}/resume/"
        if e["status"] == "AWAITING_MENTOR":
            b1, b2 = st.columns(2)
            if b1.button("✅ Approuver (encadrant)"):
                st.write(post(url, {"approved": True, "comment": "Validé depuis le dashboard"}).json()["status"])
            if b2.button("❌ Rejeter"):
                st.write(post(url, {"approved": False, "comment": "Rejeté depuis le dashboard"}).json()["status"])
        elif e["status"] == "AWAITING_RESUBMISSION" and st.button("🔁 Code corrigé : relancer l'audit"):
            st.write(post(url, {"resubmitted": True}).json()["status"])

# ------------------------------------------------------------------ 4. Blockchain & ZK proof verifier
with tab_chain:
    receipts = get("/api/v1/zk-receipts/")
    if receipts:
        st.dataframe(pd.DataFrame(receipts)[["block_number", "tx_hash", "zk_commitment_hash", "network_name",
                                             "subject_did"]], width="stretch", hide_index=True)
        chosen = st.selectbox("Certificat", [r["tx_hash"] for r in receipts])
        vc_default = json.dumps(next(r for r in receipts if r["tx_hash"] == chosen)["verifiable_credential"], indent=2)
    else:
        st.info("Aucun certificat émis pour l'instant.")
        vc_default = ""
    vc_text = st.text_area("Verifiable Credential (JSON) — modifiez un champ pour tester la falsification",
                           vc_default, height=320)
    if st.button("Vérifier sur la blockchain") and vc_text:
        result = post("/api/v1/credentials/verify/", {"verifiable_credential": json.loads(vc_text)}, headers={}).json()
        (st.success if result.get("valid") else st.error)("✅ Authentique" if result.get("valid") else "❌ Invalide")
        st.json(result)

# ------------------------------------------------------------------ 5. ML evaluation
with tab_ml:
    from backend.tunisovereign_core.ml_anomaly import TunisianTelemetryAnomalyEngine

    @st.cache_data
    def benchmark():
        return TunisianTelemetryAnomalyEngine().evaluate_benchmark()

    m = benchmark()
    st.write(f"{m['samples']} soumissions simulées, {m['injected_anomalies']} anomalies injectées (étiquetées).")
    st.dataframe(pd.DataFrame({"IsolationForest seul": m["isolation_forest_only"],
                               "Détecteur hybride (production)": m["hybrid_detector"]}).T, width="stretch")
