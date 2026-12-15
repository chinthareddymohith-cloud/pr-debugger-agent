import json
import time
import httpx

SMEE_URL = "https://smee.io/XzK5VBLJxK2g7Bz"
TARGET_URL = "http://127.0.0.1:8000/webhook/github"


def listen() -> None:
    while True:
        try:
            print(f"[SMEE] Connecting to {SMEE_URL} -> {TARGET_URL}")
            with httpx.Client(timeout=None) as client:
                with client.stream("GET", SMEE_URL) as response:
                    for line in response.iter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw = line[6:].strip()
                        if not raw or '"ping"' in raw[:30]:
                            continue
                        event = json.loads(raw)
                        body = event.get("body", event)
                        if isinstance(body, str):
                            body = json.loads(body)
                        headers = {
                            "Content-Type": "application/json",
                            "X-GitHub-Event": event.get("x-github-event", "pull_request"),
                            "X-Hub-Signature-256": event.get("x-hub-signature-256", ""),
                        }
                        res = httpx.post(TARGET_URL, json=body, headers=headers, timeout=10)
                        print(f"[SMEE] Forwarded event -> HTTP {res.status_code}")
        except Exception as exc:
            print(f"[SMEE] Stream disconnected ({exc}), reconnecting in 2s...")
            time.sleep(2)


if __name__ == "__main__":
    listen()