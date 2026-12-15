import json
from fastapi import Depends, FastAPI, Request
from app.queue.worker import pr_queue, process_pr_job
from app.security import verify_github_signature

app = FastAPI(title="Autonomous PR Debugger Agent")


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/webhook/github", status_code=202)
async def github_webhook(
    request: Request,
    raw_body: bytes = Depends(verify_github_signature),
):
    event_type = request.headers.get("X-GitHub-Event")
    if event_type != "pull_request":
        return {"status": "ignored", "reason": f"Unsupported event: {event_type}"}

    payload = json.loads(raw_body)
    action = payload.get("action")

    if action not in {"opened", "synchronize"}:
        return {"status": "ignored", "reason": f"Action '{action}' does not trigger runs"}

    pr_data = {
        "repo_full_name": payload["repository"]["full_name"],
        "clone_url": payload["repository"]["clone_url"],
        "pr_number": payload["pull_request"]["number"],
        "head_branch": payload["pull_request"]["head"]["ref"],
        "head_sha": payload["pull_request"]["head"]["sha"],
        "installation_id": payload.get("installation", {}).get("id"),
    }

    job = pr_queue.enqueue(process_pr_job, pr_data, job_timeout=300)
    print(f"[QUEUED] Job {job.id} | PR #{pr_data['pr_number']} on {pr_data['repo_full_name']}")

    return {"status": "accepted", "pr": pr_data["pr_number"], "job_id": job.id}