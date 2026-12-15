"""Reviewed synthetic candidate, postings and evidence rules."""
from schemas import Requirement, RequirementMatch, RequirementMatches, ExtractedRequirements, FactEvidence, Ambiguity, normalize_text

candidate_profile = {
    "candidate_id": "F001", "fictional": True,
    "current_role": "Retail Operations Analyst",
    "education": "Bachelor's in Business Administration",
    "years_of_analytics_experience": 3,
    "evidence": {
        "E01": "Advanced Excel for inventory reports.",
        "E02": "Intermediate SQL for data extraction.",
        "E03": "Created Power BI operational dashboards.",
        "E04": "Analyzed inventory performance and stock levels.",
        "E05": "Documented operational business processes.",
        "E06": "Presented analytical findings to operations teams."
    }
}
candidate_preferences = {
    "minimum_annual_base_salary_usd": 70000,
    "preferred_employment_type": "Full-time", "remote_work_accepted": True,
    "accepted_hybrid_location": "Columbus, Ohio",
    "onsite_outside_columbus_accepted": False, "relocation_accepted": False,
    "target_roles": ["Operations Analyst", "Inventory Analyst"]
}
do_not_claim = ["SAP experience", "Hands-on Tableau experience",
                "Production Python development experience", "Direct demand forecasting experience"]
evidence_registry = {**candidate_profile["evidence"],
                     "E07": candidate_profile["education"],
                     "E08": "3 years of analytics experience"}
# Each row: exact source wording, category, type, reviewed classification, evidence IDs.
ROWS = (
    ("Bachelor's degree in business or a related field.", "required", "education", "direct", ("E07",)),
    ("At least two years of analytics experience.", "required", "experience", "direct", ("E08",)),
    ("Advanced Excel.", "required", "skill", "direct", ("E01",)),
    ("Intermediate SQL.", "required", "skill", "direct", ("E02",)),
    ("Business intelligence dashboard experience.", "required", "skill", "direct", ("E03",)),
    ("Inventory reporting experience.", "required", "experience", "direct", ("E01",)),
    ("Experience communicating analytical findings to operational stakeholders.", "required", "experience", "direct", ("E06",)),
    ("Tableau.", "preferred", "skill", "gap", ()),
    ("SAP.", "preferred", "skill", "gap", ()),
    ("Demand forecasting.", "preferred", "skill", "gap", ()),
    ("Production Python development.", "preferred", "skill", "gap", ())
)
TRANSFER_ROW = ("Experience presenting analytical findings to senior executives.",
                "required", "experience", "transferable", ("E06",))
GAP_ROW = ("Active CPA license.", "required", "credential", "gap", ())
REVIEW_RULES = {normalize_text(row[0]): (row[3], row[4]) for row in (*ROWS, TRANSFER_ROW, GAP_ROW)}
PROHIBITED_ALIASES = {
    "tableau": "hands-on tableau experience", "sap": "sap experience",
    "demand forecasting": "direct demand forecasting experience",
    "production python development": "production python development experience"
}

def is_prohibited(term):
    key = normalize_text(term)
    return PROHIBITED_ALIASES.get(key, key) in {normalize_text(x) for x in do_not_claim}

def make_fixture(work="conflicting", location="Denver", salary=(75000, 85000),
                 required_only=False, mandatory=None, extra=None):
    rows = list(ROWS[:7] if required_only or mandatory is not None or extra else ROWS)
    if mandatory is not None:
        r = ROWS[mandatory]
        rows.append((r[0], "required", *r[2:]))
    if extra: rows.append(extra)
    requirements, matches = [], []
    for i, (excerpt, category, kind, classification, ids) in enumerate(rows, 1):
        rid = f"R{i:02d}"
        requirements.append(Requirement(requirement_id=rid,
            requirement_text=" ".join(excerpt.split()).rstrip("."), category=category,
            requirement_type=kind, source_excerpt=excerpt))
        matches.append(RequirementMatch(requirement_id=rid, classification=classification,
            evidence_ids=list(ids), rationale="Reviewed synthetic classification.", transferable_note=None))
    fields = {"employer": "Example Retail Company", "job_title": "Inventory Planning Analyst",
              "employment_type": "Full-time", "work_model": work, "location": location,
              "salary_min_usd": salary[0] if salary else None,
              "salary_max_usd": salary[1] if salary else None, "minimum_experience_years": 2.0}
    salary_line = f"Annual Base Salary: ${salary[0]:,}-${salary[1]:,}" if salary else "Annual Base Salary: not stated."
    work_line = ("The position is advertised as remote. Mandatory attendance at the Denver office is not finalized."
                 if work == "conflicting" else f"Work arrangement: {work}")
    location_line = f"Location: {location}" if location else "Location: not stated."
    sources = {"employer": "Employer: Example Retail Company", "job_title": "Job Title: Inventory Planning Analyst",
               "employment_type": "Employment Type: Full-time", "work_model": work_line,
               "location": location_line, "salary_min_usd": salary_line, "salary_max_usd": salary_line,
               "minimum_experience_years": ROWS[1][0]}
    lines = [sources[k] for k in ("job_title", "employer", "employment_type", "salary_min_usd", "work_model", "location")]
    for category in ("required", "preferred"):
        lines.append(category.title() + " Qualifications:")
        lines.extend("- " + r.source_excerpt for r in requirements if r.category == category)
    posting = "\n".join(lines)
    ambiguities = []
    def add_ambiguity(field, description, excerpts):
        ambiguities.append(Ambiguity(ambiguity_id=f"A{len(ambiguities)+1:02d}", field_name=field,
            description=description, source_excerpts=excerpts, material=True, status="open"))
    if work in ("conflicting", "unknown") or (work in ("hybrid", "onsite") and not location):
        add_ambiguity("work_model", "Mandatory work arrangement needs confirmation.", [work_line, location_line])
    if work in ("hybrid", "onsite") and location and normalize_text(location) not in (
            "denver", "denver, colorado", "denver, co", "columbus, ohio", "columbus, oh"):
        add_ambiguity("location", "Location normalization requires review.", [location_line])
    if not salary or salary[0] < 70000 <= salary[1]:
        add_ambiguity("salary", "Salary compatibility is not established.", [salary_line])
    extraction = ExtractedRequirements(**fields, requirements=requirements, application_constraints=[],
        fact_evidence=[FactEvidence(field_name=k, source_excerpt=v) for k,v in sources.items() if fields[k] is not None],
        missing_fields=[k for k,v in fields.items() if v is None or (k=="work_model" and v=="unknown")],
        ambiguities=ambiguities)
    return posting, extraction, RequirementMatches(matches=matches, ambiguities=[])

# Only these locally reviewed fixtures are authorized by the offline adapter.
FIXTURES = {}
for name, options in {
    "conflict": {}, "clean": {"work":"remote", "required_only":True},
    "preferred_gaps": {"work":"remote"}, "low_salary": {"work":"remote","salary":(50000,60000)},
    "salary_crosses": {"work":"remote","salary":(65000,75000)},
    "salary_missing": {"work":"remote","salary":None},
    "denver": {"work":"hybrid"}, "unknown_location": {"work":"hybrid","location":"Springfield, Massachusetts"},
    "transferable": {"work":"remote","extra":TRANSFER_ROW}, "mandatory_gap": {"work":"remote","extra":GAP_ROW},
    **{f"mandatory_{i}": {"work":"remote", "mandatory":i} for i in range(7,11)}
}.items():
    FIXTURES[name] = make_fixture(**options)
DEFAULT_POSTING = FIXTURES["conflict"][0]

REMOTE = "Work arrangement: remote"
DENVER = "Work arrangement: hybrid; location: Denver"
REVIEWED_REMOTE = [("compare_source_text","A01",REMOTE)]
REVIEWED_DENVER = [("ask_user_clarification","A01",DENVER)]

