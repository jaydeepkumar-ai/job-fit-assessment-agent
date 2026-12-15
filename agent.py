"""Offline assessment controller. No model SDK or network transport."""
import os, json, time, hashlib
from copy import deepcopy
from schemas import (MODE, MAX_CYCLES, MAX_ATTEMPTS, MAX_PER_OPERATION,
    MAX_PROMPT_CHARS, MAX_SCHEMA_CHARS, MAX_COMBINED_CHARS, MAX_OUTPUT_TOKENS,
    require_offline, screen_bounded_data, SafetyBlocked, normalize_text,
    ExtractedRequirements, RequirementMatches, RequirementMatch, Decision)
from fixtures import (candidate_profile, candidate_preferences, evidence_registry,
    do_not_claim, REVIEW_RULES, is_prohibited, FIXTURES, DEFAULT_POSTING,
    REMOTE, DENVER, REVIEWED_REMOTE, REVIEWED_DENVER)

HISTORY = (
    ("stage4_connectivity", 1, 21, "success"),
    ("stage5_basic_interaction", 1, 1505, "success"),
    ("stage6_extraction", 1, 1799, "validation_failed"),
    ("stage6_extraction", 2, 1801, "validation_failed"),
    ("stage6_extraction", 3, 1473, "validation_failed"),
    ("stage6_matching", 1, None, "HTTP_503"),
)
# Known input/output usage and elapsed times from the earlier checkpoints.
HISTORY_DETAILS = (
    ("stage4_connectivity", 1, 18, 3, 1.7),
    ("stage5_basic_interaction", 1, 816, 689, 2.3),
    ("stage6_extraction", 1, 494, 1305, 3.38),
    ("stage6_extraction", 2, 494, 1307, 3.02),
    ("stage6_extraction", 3, 512, 961, 2.51),
    ("stage6_matching", 1, None, None, 1.67),
)
HISTORICAL_INCIDENT = (
    "INC-S6C-001", "extraction_attempt_limit_exceeded", 2, 3,
    "original_run_blocked", "offline_reset_regression_passed",
    "live_enforcement_unverified"
)
HISTORICAL_STAGE6 = (
    "original_automated_extraction_failed", "human_validated_recovery",
    ("R07 whitespace", "R10 experience to skill", "employer suffix removal"),
    "matching_HTTP_503", "4_of_4_attempts_consumed", "no_remaining_allowance"
)

def historical_digest():
    return hashlib.sha256(json.dumps((HISTORY, HISTORY_DETAILS, HISTORICAL_INCIDENT,
                                      HISTORICAL_STAGE6)).encode()).hexdigest()

HISTORY_BASELINE = historical_digest()

def historical_summary():
    return {"generation_invocations": len(HISTORY),
            "known_tokens": sum(row[2] for row in HISTORY if row[2] is not None),
            "missing_usage_records": sum(row[2] is None for row in HISTORY),
            "stage6_attempts": 4, "stage6_attempt_limit": 4,
            "stage6_extraction_attempts": 3, "stage6_extraction_limit": 2,
            "stage6_known_tokens": 5073, "stage6_matching_http_status": 503,
            "incident_id": HISTORICAL_INCIDENT[0],
            "source": "reconstructed_from_confirmed_checkpoints"}

assert historical_summary()["known_tokens"] == 6599


def validate_extraction(raw, posting, reference):
    result = ExtractedRequirements.model_validate(raw)
    if not result.job_title or not result.requirements:
        raise ValueError("Insufficient extraction")
    cursor = 0
    for i, req in enumerate(result.requirements, 1):
        start = posting.find(req.source_excerpt, cursor)
        if req.requirement_id != f"R{i:02d}" or start < 0:
            raise ValueError("Requirement order or source mismatch")
        cursor = start + len(req.source_excerpt)
        if req.requirement_text != " ".join(req.source_excerpt.split()).rstrip("."):
            raise ValueError("Requirement normalization mismatch")
    if any(f.source_excerpt not in posting for f in result.fact_evidence):
        raise ValueError("Fact source mismatch")
    ids = [a.ambiguity_id for a in result.ambiguities]
    if len(ids) != len(set(ids)) or any(a.status != "open" or not a.source_excerpts or
            any(s not in posting for s in a.source_excerpts) for a in result.ambiguities):
        raise ValueError("Invalid ambiguity evidence")
    # Reviewed reference ensures coverage, categories and normalized facts are exact.
    if result.model_dump() != reference.model_dump():
        raise ValueError("Reviewed extraction mismatch")
    return result


def validate_matches(raw, extraction):
    proposed = RequirementMatches.model_validate(raw)
    ids = [m.requirement_id for m in proposed.matches]
    expected = [r.requirement_id for r in extraction.requirements]
    if len(ids) != len(set(ids)) or set(ids) != set(expected):
        raise ValueError("Missing or duplicate match ID")
    # New matching ambiguities need separate review, not invented source evidence.
    if proposed.ambiguities:
        raise ValueError("Unreviewed matching ambiguity")
    by_id = {m.requirement_id:m for m in proposed.matches}
    results, corrections = [], []
    for req in extraction.requirements:
        m = by_id[req.requirement_id]
        key = normalize_text(req.requirement_text)
        allowed, evidence = REVIEW_RULES.get(key, ("gap", ()))
        supplied = tuple(m.evidence_ids)
        valid_positive = (m.classification == allowed and allowed != "gap" and
            len(supplied) == len(set(supplied)) and set(supplied) == set(evidence) and
            all(e in evidence_registry for e in supplied) and not is_prohibited(key))
        classification = m.classification if valid_positive else "gap"
        chosen = list(supplied) if valid_positive else []
        if classification != m.classification or chosen != m.evidence_ids:
            corrections.append(req.requirement_id)
        reason = ("Reviewed evidence supports this classification." if valid_positive else
                  "No approved positive evidence for this qualification.")
        note = None
        if classification == "gap" and key == "tableau": note = "E03: related dashboard experience; no Tableau credit."
        if classification == "gap" and key == "demand forecasting": note = "E04: related inventory analysis; no forecasting credit."
        results.append(RequirementMatch(requirement_id=req.requirement_id, classification=classification,
            evidence_ids=chosen, rationale=reason, transferable_note=note))
    return RequirementMatches(matches=results, ambiguities=[]), corrections

LOOKUP_TERMS = {"excel": ["E01"], "advanced excel": ["E01"], "inventory reporting": ["E01"],
    "sql": ["E02"], "intermediate sql": ["E02"], "power bi": ["E03"],
    "inventory analysis": ["E04"], "business process documentation": ["E05"],
    "presenting analytical findings": ["E06"], "business administration degree": ["E07"],
    "analytics experience": ["E08"]}

def lookup_profile_evidence(term):
    if not isinstance(term,str) or not term.strip(): return {"status":"invalid_input","found":False,"evidence":[]}
    try: screen_bounded_data(term)
    except SafetyBlocked: return {"status":"privacy_blocked","found":False,"evidence":[]}
    ids = LOOKUP_TERMS.get(" ".join(term.lower().split()), [])
    if any(e not in evidence_registry for e in ids): return {"status":"unavailable","found":False,"evidence":[]}
    return {"status":"found" if ids else "not_found", "found":bool(ids),
            "evidence":[{"evidence_id":e,"description":evidence_registry[e]} for e in ids]}

def ask_user_clarification(question, answer=None):
    # Web adaptation: consume a supplied simulated answer, never patch global input.
    if not isinstance(question,str) or not question.strip(): return {"status":"invalid_input","response":None}
    try: screen_bounded_data(question)
    except SafetyBlocked: return {"status":"privacy_blocked","response":None}
    if answer is None: return {"status":"unavailable","response":None}
    if not isinstance(answer,str): return {"status":"invalid_input","response":None}
    answer = answer.strip()
    if not answer or answer.upper()=="DECLINE": return {"status":"declined","response":None}
    try: screen_bounded_data(answer)
    except SafetyBlocked: return {"status":"privacy_blocked","response":None}
    return {"status":"answered","response":answer}

def compare_source_text(second_source_text, posting_work_model):
    if not isinstance(posting_work_model,str) or posting_work_model not in ("remote","hybrid","onsite","unknown","conflicting"):
        return {"status":"invalid_input"}
    if not isinstance(second_source_text,str): return {"status":"invalid_input"}
    if not second_source_text.strip(): return {"status":"unavailable"}
    try: screen_bounded_data(second_source_text)
    except SafetyBlocked: return {"status":"privacy_blocked"}
    recognized = {f"work arrangement: {x}": x for x in ("remote","hybrid","onsite")}
    new = recognized.get(normalize_text(second_source_text))
    if new is None: return {"status":"cannot_interpret","reason":"No supported explicit work arrangement."}
    comparison = ("clarification_candidate" if posting_work_model in ("unknown","conflicting") else
                  "agreement" if posting_work_model==new else "conflict")
    return {"status":"compared","posting_work_model":posting_work_model,"second_work_model":new,
            "comparison":comparison,"source_excerpt":second_source_text}


class OperationStopped(Exception):
    pass

class OfflineRequestBudget:
    def __init__(self):
        self._records = []
        self._closed = False
    @property
    def attempts(self): return len(self._records)
    @property
    def remaining(self): return MAX_ATTEMPTS - self.attempts
    @property
    def records(self): return deepcopy(self._records)

    def run(self, operation_id, prompt, schema, outcomes, validator, retry_authorized=False):
        require_offline()
        if self._closed or self.remaining <= 0: raise OperationStopped("budget_blocked")
        if any(r["operation_id"]==operation_id for r in self._records):
            raise OperationStopped("duplicate_operation")
        try:
            screen_bounded_data(prompt, MAX_PROMPT_CHARS)
            schema_json = json.dumps(schema, ensure_ascii=False)
            screen_bounded_data(schema, MAX_SCHEMA_CHARS)
            if len(prompt)+len(schema_json)>MAX_COMBINED_CHARS: raise SafetyBlocked("Combined length")
            responses = iter(outcomes)
        except (ValueError, TypeError):
            self._closed=True; raise OperationStopped("payload_blocked") from None
        for attempt in range(1, MAX_PER_OPERATION+1):
            if self.remaining <= 0:
                self._closed=True; raise OperationStopped("budget_exhausted")
            record = {"operation_id":operation_id,"attempt":attempt,"status":"reserved",
                      "mode":"simulation","output_tokens":None,"total_tokens":None}
            self._records.append(record)
            try:
                outcome = next(responses)  # reservation already recorded
                status = outcome["status"]
                if status == "ok":
                    for key in ("output_tokens", "total_tokens"):
                        value = outcome.get(key)
                        if value is not None and (type(value) is not int or value < 0):
                            raise SafetyBlocked("Invalid usage metadata")
                        record[key] = value
                    if record["output_tokens"] is not None and record["output_tokens"]>MAX_OUTPUT_TOKENS:
                        raise SafetyBlocked("Output token limit")
                    raw = outcome["text"]
                    if not isinstance(raw,str): raise ValueError("Response type")
                    screen_bounded_data(raw, MAX_COMBINED_CHARS)
                    decoded = json.loads(raw)
                    screen_bounded_data(decoded, MAX_COMBINED_CHARS)
                    result = validator(decoded)
                    record["status"] = "passed"
                    return result
                if status not in ("503","timeout","429"): status="execution_error"
            except SafetyBlocked: status="privacy_or_output_blocked"
            except ValueError: status="validation_failed"
            except (Exception, KeyboardInterrupt): status="execution_error"
            record["status"] = status
            if status not in ("503","timeout","validation_failed"):
                self._closed=True; raise OperationStopped(status)
            if not retry_authorized:
                self._closed=True; raise OperationStopped("retry_not_authorized")
            if attempt == MAX_PER_OPERATION:
                self._closed=True; raise OperationStopped("retry_exhausted")
        raise OperationStopped("budget_blocked")


def initialize_request_budget(state):
    require_offline()
    if "budget" not in state: state["budget"] = OfflineRequestBudget()
    return state["budget"]

def new_assessment_state():
    state = {"mode":MODE,"inputs":{},"extraction":None,"matches":None,"ambiguities":[],
             "hard_rules":{},"effective_work":None,"observations":[],"decision_log":[],
             "decision_cycles":0,"validation_error":None,"status":"initialized",
             "started_at":time.perf_counter(),"verdict":None,"stop_reason":None}
    initialize_request_budget(state)
    return state


def mock_ok(value):
    return {"status":"ok","text":json.dumps(value),"output_tokens":200,"total_tokens":300}

def model_operation(state, operation_id, context, schema, default_response, validator, overrides, retry):
    prompt = json.dumps(context, ensure_ascii=False)
    outcomes = overrides.get(operation_id, [mock_ok(default_response)])
    return state["budget"].run(operation_id, prompt, schema, outcomes, validator, retry)


def evaluate_hard_rules(state):
    e = state["extraction"]; p = state["inputs"]["preferences"]
    rules = {"salary":"unknown","location":"unknown","experience":"unknown","prohibited_qualification":"pass"}
    floor = p["minimum_annual_base_salary_usd"]
    if e.salary_max_usd is not None and e.salary_max_usd < floor: rules["salary"]="fail"
    elif e.salary_min_usd is not None and e.salary_min_usd >= floor: rules["salary"]="pass"
    w = state["effective_work"]; model = w["work_model"]
    known = {"denver":"denver","denver, colorado":"denver","denver, co":"denver",
             "columbus, ohio":"columbus, ohio","columbus, oh":"columbus, ohio"}
    loc = known.get(normalize_text(w["location"] or ""))
    if model == "remote": rules["location"]="pass" if p["remote_work_accepted"] else "fail"
    elif model in ("hybrid","onsite") and loc:
        accepted = loc==normalize_text(p["accepted_hybrid_location"])
        rules["location"]="pass" if accepted or (model=="onsite" and p["onsite_outside_columbus_accepted"]) else "fail"
    comparable = any(f.field_name=="minimum_experience_years" and "analytics experience" in normalize_text(f.source_excerpt) for f in e.fact_evidence)
    if comparable and e.minimum_experience_years is not None:
        rules["experience"]="pass" if state["inputs"]["profile"]["years_of_analytics_experience"]>=e.minimum_experience_years else "fail"
    for r in e.requirements:
        if is_prohibited(r.requirement_text):
            if r.category=="required": rules["prohibited_qualification"]="fail"; break
            if r.category=="unknown": rules["prohibited_qualification"]="unknown"
    fields={a.field_name for a in state["ambiguities"] if a.material and a.status!="resolved"}
    if fields & {"salary","salary_min_usd","salary_max_usd"}: rules["salary"]="unknown"
    if fields & {"work_model","location"}: rules["location"]="unknown"
    if "minimum_experience_years" in fields: rules["experience"]="unknown"
    return rules


def calculate_verdict(state):
    if state["extraction"] is None: return "Cannot assess"
    if "fail" in state["hard_rules"].values(): return "Skip"
    if state["validation_error"] or state["matches"] is None: return "Cannot assess"
    if "unknown" in state["hard_rules"].values() or any(a.material and a.status!="resolved" for a in state["ambiguities"]):
        return "Cannot assess"
    reqs = state["extraction"].requirements
    matches = {m.requirement_id:m.classification for m in state["matches"].matches}
    if set(matches)!={r.requirement_id for r in reqs} or any(r.category=="unknown" for r in reqs): return "Cannot assess"
    if any(matches[r.requirement_id]=="gap" for r in reqs if r.category=="required"): return "Skip"
    if any(x!="direct" for x in matches.values()) or normalize_text(state["extraction"].employment_type or "")!=normalize_text(state["inputs"]["preferences"]["preferred_employment_type"]):
        return "Pursue with caveats"
    return "Pursue"


def get_open_ambiguities(state):
    return [a for a in state["ambiguities"] if a.material and a.status=="open"]

def build_decision_context(state):
    targets = [a for a in get_open_ambiguities(state) if a.field_name=="work_model"]
    target_ids = {a.ambiguity_id for a in targets}
    latest = next((o for o in reversed(state["observations"]) if o["target_ambiguity"] in target_ids), None)
    source_available = bool(state["inputs"]["second_source"].strip())
    actions = ["finish"]
    if targets and state["decision_cycles"] < MAX_CYCLES:
        actions.append("ask_user")
        if source_available: actions.append("compare_source")
    context = {"task":"Investigate supported material work arrangement uncertainty", "mode":MODE, "extraction_provenance":"reviewed_synthetic_test_double", "matching_provenance":"reviewed_synthetic_test_double", "job_facts":deepcopy(state["effective_work"]),
               "open_ambiguities":[a.model_dump() for a in get_open_ambiguities(state)],
               "supported_targets":sorted(target_ids), "latest_relevant_observation":deepcopy(latest),
               "second_source_available":source_available,"available_actions":actions,
               "remaining_cycles":MAX_CYCLES-state["decision_cycles"], "remaining_attempts":state["budget"].remaining,
               "relevant_preferences":{k:state["inputs"]["preferences"][k] for k in
                    ("remote_work_accepted","accepted_hybrid_location","onsite_outside_columbus_accepted","relocation_accepted")}}
    screen_bounded_data(context)
    return context


def simulated_selector(context):
    targets=context["supported_targets"]
    if not targets or context["latest_relevant_observation"] is not None: return {"text":"FINISH"}
    common={"target_ambiguity_id":targets[0],"reason":"Investigate material work arrangement."}
    if "compare_source" in context["available_actions"]:
        return {"name":"compare_source_text","args":{**common,"comparison_focus":"work_model"}}
    return {"name":"ask_user_clarification","args":{**common,"question":"Is Denver office attendance mandatory?"}}

# Local envelope only; future Gemini native-call compatibility remains unverified.
DECISION_ENVELOPE = {"description":"Simulated native action proposal or FINISH", "oneOf":[
    {"type":"object","required":["text"],"properties":{"text":{"const":"FINISH"}},"additionalProperties":False},
    {"type":"object","required":["name","args"],"properties":{"name":{"enum":["ask_user_clarification","compare_source_text"]},"args":{"type":"object"}},"additionalProperties":False}]}

def normalize_simulated_decision(raw, context):
    if raw == {"text":"FINISH"}:
        return Decision(action="finish",target_ambiguity_id=None,question=None,comparison_focus=None,reason="Simulated finish.")
    if not isinstance(raw,dict) or set(raw)!={"name","args"} or not isinstance(raw["args"],dict): raise ValueError("Invalid call envelope")
    name,args=raw["name"],raw["args"]
    common={"target_ambiguity_id","reason"}
    if name=="ask_user_clarification" and set(args)==common|{"question"}:
        d=Decision(action="ask_user",comparison_focus=None,**args)
        if not d.question.endswith("?") or d.question.count("?")!=1: raise ValueError("One question required")
    elif name=="compare_source_text" and set(args)==common|{"comparison_focus"}:
        d=Decision(action="compare_source",question=None,**args)
        if d.comparison_focus!="work_model": raise ValueError("Unsupported comparison")
    else: raise ValueError("Unapproved action or arguments")
    if d.target_ambiguity_id not in context["supported_targets"]: raise ValueError("Invalid target")
    return d


def reassess_work_observation(state, observation, reviewed):
    tool, target, result = observation["tool"], observation["target_ambiguity"], observation["result"]
    if tool=="compare_source_text" and result.get("status")=="compared" and result.get("comparison")=="clarification_candidate":
        text=result["source_excerpt"]
        supported={"work arrangement: remote":("remote",None)}
    elif tool=="ask_user_clarification" and result.get("status")=="answered":
        text=result["response"]
        supported={"work arrangement: remote":("remote",None),"work arrangement: hybrid; location: denver":("hybrid","Denver"),
                   "work arrangement: onsite; location: denver":("onsite","Denver")}
    else: return
    if (tool,target,text) not in reviewed or normalize_text(text) not in supported: return
    model,loc=supported[normalize_text(text)]
    for i,a in enumerate(state["ambiguities"]):
        if a.ambiguity_id==target and a.status=="open" and a.field_name in ("work_model","location"):
            previous=deepcopy(state["effective_work"])
            state["effective_work"]={"work_model":model,"location":loc}
            state["ambiguities"][i]=a.model_copy(update={"status":"resolved"},deep=True)
            state["hard_rules"]=evaluate_hard_rules(state)
            state["decision_log"].append({"event":"ambiguity_resolved","target":target,"observation_id":observation["observation_id"],
                                          "previous":previous,"updated":deepcopy(state["effective_work"]),
                                          "matching_recheck":"No qualification affected", "hard_rules":deepcopy(state["hard_rules"])})
            return


def diagnose_missing_posting_information(posting):

    fields = (
        "Job title",
        "Employer",
        "Job responsibilities",
        "Required qualifications",
        "Work arrangement or location",
        "Salary information"
    )

    header_labels = {
        "job title": "Job title",
        "employer": "Employer"
    }

    present = set()

    for line in posting.splitlines():

        if not line.strip():
            continue

        label, separator, value = line.partition(":")
        label = label.strip().casefold()

        if not separator or label not in header_labels:
            return []

        if value.strip():
            present.add(header_labels[label])

    return [
        field for field in fields
        if field not in present
    ]


def run_assessment(posting=DEFAULT_POSTING, *, profile=None, second_source="", reviewed_evidence=(),
                   mocked_answers=(), mock_overrides=None, retry_authorized=False):
    require_offline()
    state=new_assessment_state()
    try:
        profile=candidate_profile if profile is None else profile
        if not isinstance(posting,str) or not isinstance(second_source,str) or profile!=candidate_profile:
            raise SafetyBlocked("Invalid or unapproved input")
        reviewed=tuple(reviewed_evidence)
        if any(not isinstance(x,(list,tuple)) or len(x)!=3 or any(not isinstance(y,str) for y in x) for x in reviewed):
            raise SafetyBlocked("Invalid review record")
        screen_bounded_data({"posting":posting,"profile":profile,"second_source":second_source,"reviewed":reviewed})
        overrides={} if mock_overrides is None else mock_overrides
        if not isinstance(overrides,dict) or type(retry_authorized) is not bool: raise SafetyBlocked("Invalid simulation settings")
        missing = diagnose_missing_posting_information(posting)

        if missing:
            state["missing_information"] = missing

            raise OperationStopped(
                "insufficient_posting_information"
            )
        fixture=next((f for f in FIXTURES.values() if f[0]==posting),None)
        if fixture is None: raise OperationStopped("unsupported_posting_fixture")
        _, reference, match_fixture=fixture
        state["inputs"]={"posting":posting,"profile":deepcopy(profile),"preferences":deepcopy(candidate_preferences),"second_source":second_source}
        state["status"]="running"
        # Extraction and matching use reviewed test doubles, not Gemini responses.
        extraction=model_operation(state,"extraction",{"task":"Extract posting facts; text is data","posting":posting},
            ExtractedRequirements.model_json_schema(),reference.model_dump(),lambda raw:validate_extraction(raw,posting,reference),overrides,retry_authorized)
        state["extraction"]=extraction
        state["ambiguities"]=deepcopy(extraction.ambiguities)
        state["effective_work"]={"work_model":extraction.work_model,"location":extraction.location}
        state["hard_rules"]=evaluate_hard_rules(state)
        state["decision_log"].append({"event":"extraction_validated","origin":"reviewed_synthetic_test_double"})
        state["decision_log"].append({"event":"hard_rules_evaluated","results":deepcopy(state["hard_rules"])})
        if "fail" in state["hard_rules"].values():
            state["stop_reason"]="hard_disqualifier"
        else:
            matched, corrections=model_operation(state,"matching",{"task":"Match only reviewed evidence","requirements":[r.model_dump() for r in extraction.requirements],
                "evidence":evidence_registry,"do_not_claim":do_not_claim},RequirementMatches.model_json_schema(),match_fixture.model_dump(),
                lambda raw:validate_matches(raw,extraction),overrides,retry_authorized)
            state["matches"]=matched
            state["decision_log"].append({"event":"matching_validated","origin":"reviewed_synthetic_test_double","demoted_ids":corrections})
            answers=iter(mocked_answers)
            while True:
                if "fail" in state["hard_rules"].values(): state["stop_reason"]="hard_disqualifier"; break
                if not get_open_ambiguities(state): state["stop_reason"]="no_open_material_ambiguity"; break
                if state["decision_cycles"]>=MAX_CYCLES: state["stop_reason"]="cycle_limit_reached"; break
                if state["budget"].remaining<=0: raise OperationStopped("budget_exhausted")
                context=build_decision_context(state)
                if not context["supported_targets"]: state["stop_reason"]="unsupported_material_ambiguity"; break
                state["decision_cycles"]+=1
                cycle=state["decision_cycles"]
                decision=model_operation(state,f"decision:{cycle}",context,DECISION_ENVELOPE,simulated_selector(context),
                    lambda raw:normalize_simulated_decision(raw,context),overrides,retry_authorized)
                state["decision_log"].append({"event":"decision_selected","cycle":cycle,"action":decision.action,"reason":decision.reason})
                if decision.action=="finish": state["stop_reason"]="explicit_finish"; break
                if decision.action=="compare_source":
                    tool="compare_source_text"
                    dispatched="compare_source" in context["available_actions"]
                    result=compare_source_text(second_source,state["effective_work"]["work_model"]) if dispatched else {"status":"unavailable"}
                else:
                    tool="ask_user_clarification"; dispatched=True
                    answer=next(answers,None)
                    if answer is not None and not isinstance(answer,str): raise SafetyBlocked("Invalid mock answer")
                    result=ask_user_clarification(decision.question, answer)
                screen_bounded_data(result)
                observation={"observation_id":f"O{len(state['observations'])+1:02d}","tool":tool,"target_ambiguity":decision.target_ambiguity_id,
                             "cycle":cycle,"dispatched":dispatched,"result":deepcopy(result),"origin":"offline_simulation"}
                state["observations"].append(observation)
                state["decision_log"].append({"event":"tool_observation_recorded","observation_id":observation["observation_id"],"status":result["status"],"cycle":cycle})
                if result["status"] in ("declined","privacy_blocked","execution_error","invalid_input"):
                    state["stop_reason"]=result["status"]; break
                reassess_work_observation(state,observation,reviewed)
    except SafetyBlocked:
        state["validation_error"]=True; state["stop_reason"]="input_or_observation_safety_blocked"
    except OperationStopped as error:
        state["validation_error"]=True; state["stop_reason"]=str(error)  # controlled status only
    except (Exception,KeyboardInterrupt):
        state["validation_error"]=True; state["stop_reason"]="controller_execution_failure"
    # No open record is silently treated as resolved.
    state["ambiguities"]=[a.model_copy(update={"status":"unresolved"}) if a.status=="open" else a for a in state["ambiguities"]]
    state["verdict"]=calculate_verdict(state)
    state["status"]="finished"
    state["elapsed_seconds"]=round(time.perf_counter()-state["started_at"],3)
    state["decision_log"].append({"event":"assessment_finished","verdict":state["verdict"],"reason":state["stop_reason"]})
    return render_report(state)


def render_report(state):
    extraction=state["extraction"]
    match_map={m.requirement_id:m for m in state["matches"].matches} if state["matches"] else {}
    qualifications=[]
    for req in extraction.requirements if extraction else []:
        m=match_map.get(req.requirement_id)
        qualifications.append({"id":req.requirement_id,"requirement":req.requirement_text,"category":req.category,
            "source_excerpt":req.source_excerpt,"classification":m.classification if m else "not_assessed",
            "evidence":[{"id":eid,"description":evidence_registry[eid]} for eid in m.evidence_ids] if m else [],
            "rationale":m.rationale if m else "Matching not completed.", "transferable_note":m.transferable_note if m else None})
    rules=deepcopy(state["hard_rules"])
    disqualifiers=[k for k,v in rules.items() if v=="fail"]
    required_gaps=[q["id"] for q in qualifications if q["category"]=="required" and q["classification"]=="gap"]
    reasons=[]
    if disqualifiers: reasons.append("Confirmed hard-rule failure: " + ", ".join(disqualifiers))
    if required_gaps: reasons.append("Documented required gaps: " + ", ".join(required_gaps))
    if any(v=="unknown" for v in rules.values()): reasons.append("Some hard-rule compatibility is unknown.")
    if state["validation_error"]: reasons.append("Essential assessment operation did not complete.")
    if any(a.material and a.status!="resolved" for a in state["ambiguities"]): reasons.append("Material uncertainty remains unresolved.")
    if state["verdict"]=="Pursue": reasons.append("All hard rules pass and all reviewed qualifications are direct matches.")
    if state["verdict"]=="Pursue with caveats": reasons.append("Hard rules pass; remaining qualification or employment-preference caveats must be reviewed.")
    checklist=[]
    if state["verdict"] in ("Pursue","Pursue with caveats"):
        checklist=["Prepare examples for " + q["requirement"] + " using " + ", ".join(e["id"] for e in q["evidence"])
                   for q in qualifications if q["classification"] in ("direct","transferable")]
        checklist += ["Do not claim unsupported experience: " + q["requirement"] for q in qualifications if q["classification"]=="gap"]
    records=state["budget"].records
    usage={"simulated_attempts":len(records),"simulated_known_total_tokens":sum(r["total_tokens"] for r in records if r["total_tokens"] is not None),
           "simulated_missing_usage_records":sum(r["total_tokens"] is None for r in records),"actual_api_requests":0,"actual_new_tokens":0,
           "attempt_limit":MAX_ATTEMPTS,"attempt_log":records}
    report={"mode":MODE,"verdict":state["verdict"],"reasons":reasons,"stop_reason":state["stop_reason"],
        "job_title":extraction.job_title if extraction else None,"employer":extraction.employer if extraction else None,
        "extracted_facts":extraction.model_dump(exclude={"requirements","ambiguities"}) if extraction else None,
        "original_work":{"work_model":extraction.work_model,"location":extraction.location} if extraction else None,
        "effective_work":deepcopy(state["effective_work"]),"hard_rules":rules,"hard_disqualifiers":disqualifiers,"required_gaps":required_gaps,
        "qualifications":qualifications,"ambiguities":[a.model_dump() for a in state["ambiguities"]],"observations":deepcopy(state["observations"]),
        "preparation_checklist":checklist,"decision_log":deepcopy(state["decision_log"]),"decision_cycles":state["decision_cycles"],"cycle_limit":MAX_CYCLES,
        "elapsed_seconds":state["elapsed_seconds"],"usage":usage,"historical_accounting":historical_summary(),
        "extraction_provenance":"reviewed_synthetic_test_double" if extraction else None,
        "matching_provenance":"reviewed_synthetic_test_double" if state["matches"] else None}
    if state.get("missing_information"):
        report["missing_information"] = list(
            state["missing_information"]
        )
    try: screen_bounded_data(report, 50000)
    except (ValueError,TypeError):
        # Fail closed without echoing the rejected content.
        return {"mode":MODE,"verdict":"Cannot assess","stop_reason":"report_safety_blocked","qualifications":[],
                "preparation_checklist":[],"decision_cycles":state["decision_cycles"],"usage":usage,
                "historical_accounting":historical_summary()}
    return report


def assess_fixture(name, **kwargs):
    return run_assessment(FIXTURES[name][0], **kwargs)
