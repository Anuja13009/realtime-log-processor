import argparse
import json

from logflow.rag import INCIDENTS, analyze

QUESTIONS = {
    "db-pool": "Why did the database connection pool exhaust connections?",
    "worker-lag": "Why did worker queue consumer lag increase?",
    "auth-expiry": "Why did authentication reject JWT tokens?",
    "storage-timeout": "Why did the storage upload time out?",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--openai", action="store_true")
    args = parser.parse_args()
    events = [
        {"event_id": key, "service": service, "message": message}
        for key, service, message, _, _ in INCIDENTS
    ]
    results = []
    for key, _, _, expected, _ in INCIDENTS:
        result = analyze(QUESTIONS[key], events, use_openai=args.openai)
        summary = result["summary"].casefold()
        results.append({
            "case": key,
            "retrieval_top_1": bool(result["evidence"]) and result["evidence"][0]["id"] == f"{key}:0",
            "citation": f"{key}:0" in summary,
            "expected_cause_phrase": expected.casefold() in summary,
        })
    print(json.dumps({
        "mode": "openai" if args.openai else "local",
        "cases": results,
        "passed": {metric: sum(case[metric] for case in results) for metric in (
            "retrieval_top_1", "citation", "expected_cause_phrase"
        )},
    }, indent=2))


if __name__ == "__main__":
    main()
