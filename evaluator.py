import pandas as pd
import re
import os
from sklearn.metrics import precision_score, recall_score, f1_score

# --- 1. Your Custom NLP Logic ---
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

def extract_sentences(text):
    if not isinstance(text, str):
        return []
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]

def get_obligations(text):
    """Returns a dictionary of topics and their polarities found in the text."""
    obligations = {}
    for sentence in extract_sentences(text):
        sentence_lower = sentence.lower()

        for topic, keywords in TOPIC_KEYWORDS.items():
            if not any(kw in sentence_lower for kw in keywords):
                continue

            polarity = None

            # 1. Explicit exemptions are always negative
            if re.search(r'\b(not required|exempt|not be required|shall not be required)\b', sentence_lower):
                polarity = "negative"

            # 2. Prohibitions — handle compliance double-negatives
            elif NEGATIVE_PATTERN.search(sentence_lower):
                if topic == "mfa" and "bypass" in sentence_lower:
                    polarity = "positive"  # "must not bypass MFA" = enforcing MFA
                elif topic == "data_retention" and "delet" in sentence_lower:
                    polarity = "positive"  # "shall not delete" = enforcing retention
                else:
                    polarity = "negative"

            # 3. Standard mandatory language
            elif POSITIVE_PATTERN.search(sentence_lower):
                polarity = "positive"

            if polarity:
                obligations[topic] = polarity

    return obligations

def predict_conflict(policy_a_text, policy_b_text):
    """Returns 1 if a direct conflict is found, otherwise 0."""
    obs_a = get_obligations(policy_a_text)
    obs_b = get_obligations(policy_b_text)

    for topic in obs_a:
        if topic in obs_b and obs_a[topic] != obs_b[topic]:
            return 1  # CONFLICT DETECTED
    return 0  # NO CONFLICT


# --- 2. The Hackathon Evaluation Block ---
if __name__ == "__main__":
    print("Initializing evaluation sequence...\n")

    if not os.path.exists('findings_labels.csv'):
        print("⚠️ 'findings_labels.csv' not found. Generating a synthetic test dataset...")
        mock_data = pd.DataFrame({
            'policy_a_text': [
                # 1. Real conflict — rotation required vs. exempted
                "All employees must rotate their passwords every 90 days.",
                # 2. No conflict — both require encryption (same polarity)
                "Systems must be encrypted.",
                # 3. No conflict — double negative: MFA enforced both ways
                "Multi-factor authentication is required.",
                # 4. No conflict — double negative: retention enforced both ways
                "Data must be retained for 7 years.",
                # 5. Real conflict — encryption required vs. prohibited
                "All customer data must be encrypted at rest.",
                # 6. Real conflict — MFA required vs. explicit exemption
                "Multi-factor authentication is required for all admin accounts.",
                # 7. No conflict — unrelated topics, nothing should match
                "Incident response teams must report breaches within 24 hours.",
                # 8. No conflict — same topic, same polarity, different wording (redundant, not conflicting)
                "Passwords must contain at least 12 characters with uppercase and special characters.",
                # 9. Real conflict — access control required vs. prohibited
                "Access control authorization is required for all sensitive systems.",
                # 10. No conflict — both require incident reporting within same timeframe
                "Any security incident must be reported within 24 hours of discovery.",
                # 11. Real conflict — direct prohibition, not an exemption
                "Employees must rotate their passwords every 60 days.",
                # 12. No conflict — genuinely unrelated policies, no shared topics at all
                "Visitors must sign in at the front desk before entering the building.",
                # 13. Real conflict, buried in a multi-sentence policy with noise
                "This policy applies to all full-time staff. Employees must rotate their passwords quarterly. Violations will be reported to HR.",
                # 14. No conflict — both policies independently prohibit MFA bypass (redundant, not conflicting)
                "Multi-factor authentication must not be bypassed under any circumstances.",
                # 15. No conflict — different sensitivity topics only superficially similar
                "Encryption keys must be rotated annually for compliance purposes.",
            ],
            'policy_b_text': [
                # 1
                "Password rotation shall not be required for cloud systems.",
                # 2
                "Encryption is required for all databases.",
                # 3
                "MFA must not be bypassed.",
                # 4
                "Data deletion shall not occur before 7 years.",
                # 5
                "Encryption of customer records is prohibited on legacy systems.",
                # 6
                "MFA is not required for internal service accounts.",
                # 7
                "Passwords must be rotated every 90 days.",
                # 8
                "Password complexity requires a minimum of 12 characters including special characters.",
                # 9
                "Access authorization to sensitive systems is prohibited without manager approval.",
                # 10
                "Security breaches must be reported within 24 hours to the compliance team.",
                # 11
                "Employees must not rotate their passwords more than once per quarter.",
                # 12
                "All cloud-hosted systems must enforce multi-factor authentication.",
                # 13
                "Password rotation shall not be required for privileged accounts.",
                # 14
                "Circumventing multi-factor authentication is strictly prohibited.",
                # 15
                "Physical access badges must be renewed every 12 months.",
            ],
            'is_finding': [1, 0, 0, 0, 1, 1, 0, 0, 1, 0, 1, 0, 1, 0, 0]
        })
        mock_data.to_csv('findings_labels.csv', index=False)
        print("✅ Synthetic dataset created successfully.\n")

    labels = pd.read_csv('findings_labels.csv')

    print("Running NLP Engine against policy pairs...")
    labels['predicted_finding'] = labels.apply(
        lambda row: predict_conflict(row['policy_a_text'], row['policy_b_text']),
        axis=1
    )

    y_true = labels['is_finding'].astype(int)
    y_pred = labels['predicted_finding'].astype(int)

    print("-" * 30)
    print(f"Precision: {precision_score(y_true, y_pred, zero_division=0):.2%}")
    print(f"Recall:    {recall_score(y_true, y_pred, zero_division=0):.2%}")
    print(f"F1 Score:  {f1_score(y_true, y_pred, zero_division=0):.2f}")
    print("-" * 30)
    print("Target: Precision > 70%, Recall > 65%")

    # Show any mismatches for debugging
    mismatches = labels[labels['is_finding'] != labels['predicted_finding']]
    if not mismatches.empty:
        print("\n⚠️  Mismatched rows (review these):")
        print(mismatches[['policy_a_text', 'policy_b_text', 'is_finding', 'predicted_finding']].to_string(index=False))