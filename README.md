# Job-Fit Assessment Agent — V1

[Launch Live Application](https://jaydeep-job-fit-agent.streamlit.app/)

An educational AI agent prototype demonstrating evidence-based
job-fit assessment through a Streamlit web application.

## Features

- 14 reviewed synthetic job scenarios
- Structured data validation using Pydantic
- Evidence-based qualification matching
- Hard-disqualifier evaluation
- Bounded agent investigation and decision-making
- Explainable verdicts and preparation checklists
- Decision logs and execution accounting

## Technology Stack

- Python
- Streamlit
- Pydantic
- Git and GitHub

## Architecture

Streamlit UI → Agent Controller → Validation and Tools → Structured Report

## Testing and Evaluation

| Evaluation | Result |
|---|---|
| Backend integration tests | 14/14 |
| Acceptance test cases | 36/36 |
| Concurrent assessment checks | 20/20 |
| Automated application tests | 7/7 |
| Original benchmark verdict agreement | 6/8 (75%) |
| Benchmark hard-disqualifier detection | 2/3 |
| Live model acceptance | Not tested |

## Run Locally

Create and activate a Python virtual environment.

Install dependencies:

    python -m pip install -r requirements.txt

Launch the application:

    python -m streamlit run app.py --server.address 127.0.0.1

## Run Tests

    python verify_backend.py
    python test_app.py

## Limitations

This application operates entirely in offline simulation mode.
Extraction and matching use reviewed synthetic test doubles,
not live LLM responses.

The original benchmark did not meet all acceptance targets.
General-purpose assessment of unseen job postings is unsupported.

No API credentials or real candidate information are required.
This is an educational prototype, not a production hiring system.

## Author

Jaydeep Parmar
