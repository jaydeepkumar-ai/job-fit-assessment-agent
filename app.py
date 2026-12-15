import streamlit as st
from agent import run_assessment
from fixtures import REMOTE, DENVER, REVIEWED_REMOTE, REVIEWED_DENVER
from fixtures import (
    FIXTURES,
    candidate_profile,
    candidate_preferences,
    evidence_registry
)

st.set_page_config(
    page_title="Job-Fit Assessment Agent",
    page_icon="🎯",
    layout="wide"
)

st.title("🎯 Job-Fit Assessment Agent")
st.caption("V1 | Evidence-Based Job-Fit Assessment")
with st.expander("About this application"):
    st.write(
        "This educational prototype demonstrates structured "
        "extraction, evidence matching, hard-rule evaluation, "
        "bounded investigation and decision-making."
    )
    st.write(
        "Extraction and matching use reviewed synthetic "
        "responses. Live LLM performance remains unverified."
    )
    st.write(
        "Original benchmark: 6/8 verdicts correct (75%). "
        "Hard-disqualifier detection: 2/3. "
        "General-purpose job assessment is not supported."
    )

st.info(
    "Offline simulation using reviewed synthetic data. "
    "No live LLM or API requests."
)

# Candidate profile
with st.sidebar:
    st.header("Candidate Profile")
    st.write(candidate_profile["current_role"])
    st.write(candidate_profile["education"])

    st.metric(
        "Analytics Experience",
        "3 years"
    )

    st.metric(
        "Minimum Salary",
        f"${candidate_preferences['minimum_annual_base_salary_usd']:,}"
    )

    st.write("Preferred employment: Full-time")
    st.write("Remote work accepted")
    st.write("Hybrid location: Columbus, Ohio")

    with st.expander("Candidate Evidence"):
        for evidence_id, description in evidence_registry.items():
            st.write(f"{evidence_id}: {description}")

# Job scenario selection
st.header("1. Select a Job Scenario")

scenario = st.selectbox(
    "Reviewed synthetic job postings",
    options=list(FIXTURES.keys()),
    format_func=lambda name: {
        "conflict": "Conflicting work arrangement",
        "clean": "Strong candidate fit",
        "preferred_gaps": "Preferred qualification gaps",
        "low_salary": "Salary below minimum",
        "salary_crosses": "Uncertain salary compatibility",
        "salary_missing": "Missing salary information",
        "denver": "Incompatible hybrid location",
        "unknown_location": "Unverified location",
        "transferable": "Transferable experience",
        "mandatory_gap": "Missing required credential",
        "mandatory_7": "Required Tableau experience",
        "mandatory_8": "Required SAP experience",
        "mandatory_9": "Required demand forecasting",
        "mandatory_10": "Required production Python"
    }.get(name, name)
)

posting = FIXTURES[scenario][0]

st.header("2. Review Job Description")
st.text(posting)

st.header("3. Assessment")

options = {}

if scenario == "conflict":
    st.subheader("Resolve Work Arrangement")

    clarification = st.radio(
        "Select a simulated clarification",
        [
            "Reviewed source confirms remote work",
            "Reviewed clarification confirms Denver hybrid",
            "Decline clarification"
        ]
    )

    if clarification == "Reviewed source confirms remote work":
        options = {
            "second_source": REMOTE,
            "reviewed_evidence": REVIEWED_REMOTE
        }
    elif clarification == "Reviewed clarification confirms Denver hybrid":
        options = {
            "mocked_answers": [DENVER],
            "reviewed_evidence": REVIEWED_DENVER
        }
    else:
        options = {"mocked_answers": ["DECLINE"]}

if st.button("Run Assessment", type="primary"):

    with st.spinner("Running offline assessment..."):
        report = run_assessment(posting, **options)

    verdict = report["verdict"]

    st.subheader("Assessment Result")

    if verdict == "Pursue":
        st.success(verdict)
    elif verdict == "Pursue with caveats":
        st.warning(verdict)
    elif verdict == "Skip":
        st.error(verdict)
    else:
        st.info(verdict)

    qualifications = report.get("qualifications", [])

    c1, c2, c3 = st.columns(3)

    c1.metric("Direct Matches", sum(
        q["classification"] == "direct" for q in qualifications
    ))
    c2.metric("Transferable", sum(
        q["classification"] == "transferable" for q in qualifications
    ))
    c3.metric("Gaps", sum(
        q["classification"] == "gap" for q in qualifications
    ))

    st.caption(
        "Qualifications not assessed: " +
        str(sum(q["classification"] == "not_assessed"
                for q in qualifications))
    )

    st.subheader("Assessment Reasoning")
    st.write("Stop reason:", report.get("stop_reason", "Unknown"))
    for reason in report.get("reasons", []):
        st.write("- " + reason)

    st.subheader("Hard Rules")
    st.json(report.get("hard_rules", {}))

    st.subheader("Qualification Matching")
    if qualifications:
        st.dataframe([
            {
                "Requirement": q["requirement"],
                "Category": q["category"],
                "Classification": q["classification"],
                "Evidence": ", ".join(
                    e["id"] for e in q["evidence"]
                )
            }
            for q in qualifications
        ], hide_index=True)

    with st.expander("Preparation Checklist"):
        for item in report.get("preparation_checklist", []):
            st.write("- " + item)

    with st.expander("Agent Decision and Tool Logs"):
        st.json(report.get("decision_log", []))
        st.json(report.get("observations", []))

    st.subheader("Execution Accounting")

    c1, c2, c3 = st.columns(3)
    c1.metric("Simulated Attempts", report["usage"]["simulated_attempts"])
    c2.metric("Decision Cycles", report["decision_cycles"])
    c3.metric("Actual API Requests", report["usage"]["actual_api_requests"])

    with st.expander("Complete Assessment Report"):
        st.json(report)

st.divider()
st.caption("Educational prototype | Fictional data only")
