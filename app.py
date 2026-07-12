from flask import Flask, render_template, request, redirect, url_for
import sqlite3
import re
from datetime import datetime, date

app = Flask(__name__)
DB_PATH = "govalign.db"

POSITIVE_PATTERN = re.compile(r'\b(must|shall|required to|is required)\b', re.IGNORECASE)
NEGATIVE_PATTERN = re.compile(r'\b(must not|shall not|prohibited|not be required|not required|may not)\b', re.IGNORECASE)

TOPIC_KEYWORDS = {
    "password_rotation": ["password rotation", "rotate their password", "rotate passwords", "password expiry", "periodic credential"],
    "password_complexity": ["characters with uppercase", "at least 12 characters", "password complexity", "special characters", "reused"],
    "mfa": ["mfa", "multi-factor", "two-factor", "2fa"],
    "encryption": ["encrypt", "encryption", "cipher"],
    "data_retention": ["retention", "retain", "delete data", "data deletion"],
    "access_control": ["access control", "authorization", "permission"],
    "incident_response": ["incident", "breach", "report within"],
}

COMPLIANCE_MAP = {
    "password_rotation": ["NIST IA-5", "ISO 27001 A.9.4"],
    "password_complexity": ["NIST IA-5", "ISO 27001 A.9.4"],
    "mfa": ["NIST IA-2", "ISO 27001 A.9.4"],
    "encryption": ["ISO 27001 A.10.1", "NIST SC-13"],
    "data_retention": ["GDPR Article 5", "ISO 27001 A.18.1"],
    "access_control": ["ISO 27001 A.9.1", "NIST AC-1"],
    "incident_response": ["ISO 27001 A.16.1", "NIST IR-1"],
}

def extract_sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]

def find_topics(sentence):
    sentence_lower = sentence.lower()
    matched = []
    for topic, keywords in TOPIC_KEYWORDS.items():
        if any(kw in sentence_lower for kw in keywords):
            matched.append(topic)
    return matched

def get_polarity(sentence, topic):
    """Returns 'negative', 'positive', or None — now topic-aware to catch compliance double-negatives."""
    sentence_lower = sentence.lower()

    if re.search(r'\b(not required|exempt|not be required|shall not be required)\b', sentence_lower):
        return "negative"

    if NEGATIVE_PATTERN.search(sentence_lower):
        if topic == "mfa" and "bypass" in sentence_lower:
            return "positive"
        if topic == "data_retention" and "delet" in sentence_lower:
            return "positive"
        return "negative"

    if POSITIVE_PATTERN.search(sentence_lower):
        return "positive"

    return None

def extract_obligations(policy_id, policy_text):
    obligations = []
    for sentence in extract_sentences(policy_text):
        topics = find_topics(sentence)
        for topic in topics:
            polarity = get_polarity(sentence, topic)
            if polarity:
                obligations.append((policy_id, sentence, topic, polarity))
    return obligations

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS policies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            department TEXT NOT NULL,
            last_review_date TEXT NOT NULL,
            policy_text TEXT NOT NULL,
            status TEXT NOT NULL,
            uploaded_at TEXT NOT NULL
        )
    """)
    
    conn.execute("""
        CREATE TABLE IF NOT EXISTS obligations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            policy_id INTEGER NOT NULL,
            sentence TEXT NOT NULL,
            topic TEXT NOT NULL,
            polarity TEXT NOT NULL,
            FOREIGN KEY (policy_id) REFERENCES policies (id)
        )
    """)
    conn.commit()
    conn.close()

def calc_staleness(last_review_date_str):
    """Returns 'Stale' if > 18 months old, else 'Fresh'."""
    last_review = datetime.strptime(last_review_date_str, "%Y-%m-%d").date()
    today = date.today()
    months_diff = (today.year - last_review.year) * 12 + (today.month - last_review.month)
    return "Stale" if months_diff > 18 else "Fresh"

@app.route("/", methods=["GET"])
def index():
    return redirect(url_for("upload"))

@app.route("/upload", methods=["GET", "POST"])
def upload():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        department = request.form.get("department", "").strip()
        last_review_date = request.form.get("last_review_date", "").strip()
        policy_text = request.form.get("policy_text", "").strip()

        if not all([title, department, last_review_date, policy_text]):
            # Added active="upload"
            return render_template("upload.html", error="All fields are required.", active="upload")

        try:
            status = calc_staleness(last_review_date)
        except ValueError:
            # Added active="upload"
            return render_template("upload.html", error="Invalid date format.", active="upload")

        conn = sqlite3.connect(DB_PATH)
        cursor = conn.execute(
            """INSERT INTO policies (title, department, last_review_date, policy_text, status, uploaded_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (title, department, last_review_date, policy_text, status, datetime.now().isoformat())
        )
        policy_id = cursor.lastrowid

        obligations = extract_obligations(policy_id, policy_text)

        conn.executemany(
            "INSERT INTO obligations (policy_id, sentence, topic, polarity) VALUES (?, ?, ?, ?)",
            obligations
        )

        conn.commit()
        conn.close()

        return redirect(url_for("dashboard"))

    # Added active="upload"
    return render_template("upload.html", error=None, active="upload")

@app.route("/dashboard")
def dashboard():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    policies = conn.execute("SELECT * FROM policies ORDER BY uploaded_at DESC").fetchall()
    conn.close()
    # Added active="dashboard"
    return render_template("dashboard.html", policies=policies, active="dashboard")

@app.route("/conflicts")
def conflicts():
    data = compute_findings()
    # Added active="conflicts"
    return render_template("conflicts.html", findings=data["findings"], health=data["policy_health_score"], active="conflicts")

def compute_findings():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    obligations = conn.execute("""
        SELECT o.*, p.title, p.department, p.status
        FROM obligations o JOIN policies p ON o.policy_id = p.id
    """).fetchall()
    policies = {p["id"]: p for p in conn.execute("SELECT * FROM policies").fetchall()}
    conn.close()

    by_topic = {}
    for o in obligations:
        by_topic.setdefault(o["topic"], []).append(o)

    findings = []
    for topic, items in by_topic.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a["policy_id"] == b["policy_id"]:
                    continue  

                if a["polarity"] != b["polarity"]:
                    findings.append({
                        "finding_type": "CONFLICT",
                        "severity": "HIGH",
                        "policy_a": f"{a['title']}",
                        "policy_b": f"{b['title']}",
                        "topic": topic,
                        "description": f"'{a['title']}' states: \"{a['sentence']}\" while '{b['title']}' states: \"{b['sentence']}\" — these directly contradict on {topic.replace('_', ' ')}.",
                        "recommendation": f"Harmonize policies: clarify which rule takes precedence for {topic.replace('_', ' ')}, or scope one policy to exclude the other's context.",
                        "compliance_impact": COMPLIANCE_MAP.get(topic, [])
                    })
                else:
                    findings.append({
                        "finding_type": "PARTIAL_REDUNDANCY",
                        "severity": "LOW",
                        "policy_a": f"{a['title']}",
                        "policy_b": f"{b['title']}",
                        "topic": topic,
                        "description": f"Both '{a['title']}' and '{b['title']}' impose obligations on {topic.replace('_', ' ')}. Not a conflict, but overlapping governance.",
                        "recommendation": "Cross-reference policies and clarify which control is primary to reduce duplicate overhead.",
                        "compliance_impact": COMPLIANCE_MAP.get(topic, [])
                    })

    for pid, p in policies.items():
        if p["status"] == "Stale":
            findings.append({
                "finding_type": "STALE",
                "severity": "MEDIUM",
                "policy": p["title"],
                "description": f"'{p['title']}' was last reviewed on {p['last_review_date']} — over 18 months ago.",
                "recommendation": "Schedule immediate policy review.",
                "compliance_impact": ["ISO 27001 5.2", "NIST PL-1"]
            })

    health = {}
    for pid, p in policies.items():
        penalty = 0
        for f in findings:
            titles = [f.get("policy_a"), f.get("policy_b"), f.get("policy")]
            if p["title"] in titles:
                penalty += {"HIGH": 25, "MEDIUM": 15, "LOW": 8}.get(f["severity"], 5)
        health[p["title"]] = max(0, 100 - penalty)

    overall = round(sum(health.values()) / len(health), 0) if health else 100

    return {
        "findings": findings,
        "policy_health_score": {**health, "overall": overall}
    }

@app.route("/api/findings")
def api_findings():
    from flask import jsonify
    return jsonify(compute_findings())

@app.route("/debug/obligations")
def debug_obligations():
    from flask import jsonify
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT o.id, o.policy_id, p.title, o.sentence, o.topic, o.polarity
        FROM obligations o JOIN policies p ON o.policy_id = p.id
    """).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/debug/policies")
def debug_policies():
    from flask import jsonify
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, title, department, last_review_date, policy_text FROM policies").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=5000)