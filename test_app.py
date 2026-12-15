from streamlit.testing.v1 import AppTest

cases = [
    ("clean", None, "Pursue", 2),
    ("low_salary", None, "Skip", 1),
    ("conflict", 0, "Pursue with caveats", 3),
    ("conflict", 1, "Skip", 3),
    ("conflict", 2, "Cannot assess", 3),
    ("salary_missing", None, "Cannot assess", 2)
]

for scenario, clarification, verdict, attempts in cases:

    at = AppTest.from_file(
        "app.py", default_timeout=15
    ).run()

    assert not at.exception

    at.selectbox[0].set_value(scenario).run()

    if clarification is not None:
        at.radio[0].set_value(
            at.radio[0].options[clarification]
        ).run()

    at.button[0].click().run()

    assert not at.exception

    messages = [
        element.value
        for group in (at.success, at.warning, at.error, at.info)
        for element in group
    ]

    assert verdict in messages

    metrics = {m.label: m.value for m in at.metric}

    assert int(metrics["Simulated Attempts"]) == attempts
    assert int(metrics["Actual API Requests"]) == 0

    print(f"PASS: {scenario} | {verdict}")

# Verify stale assessment results are cleared.
at.selectbox[0].set_value("clean").run()

assert not at.exception
assert "Actual API Requests" not in {
    m.label for m in at.metric
}

print("Stale result prevention: PASS")
print("Automated application tests: 7/7 PASS")
