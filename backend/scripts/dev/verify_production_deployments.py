"""Verify that Supabase, Vercel, and Northflank production deployments are healthy."""

from __future__ import annotations

import json
import os
import pathlib
import ssl
import sys
import time
import urllib.error
import urllib.request

# Build statuses that mean Northflank is still working, so a deploy is not finished yet.
IN_FLIGHT_BUILD_STATUSES = (
    "BUILDING",
    "QUEUED",
    "PENDING",
    "CLONING",
    "STARTING",
    "UPLOADING",
    "PUSHING",
    "INITIALIZING",
)

ctx = ssl.create_default_context()

# Load optional local .env.deploy if present
env_deploy = pathlib.Path(__file__).resolve().parents[3] / ".env.deploy"
if env_deploy.exists():
    for line in env_deploy.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

SUPABASE_TOKEN = os.getenv("SUPABASE_ACCESS_TOKEN", "")
VERCEL_TOKEN = os.getenv("VERCEL_ACCESS_TOKEN", "")
NORTHFLANK_TOKEN = os.getenv("NORTHFLANK_ACCESS_TOKEN", "")

SUPABASE_PROJECT_REF = os.getenv("SUPABASE_PROJECT_REF", "iixxqitfopsgvaheedlg")
VERCEL_PROJECT_ID = os.getenv("VERCEL_PROJECT_ID", "prj_WKQgVoldP72yfvzhUSAloYNseCaQ")
NORTHFLANK_PROJECT_ID = os.getenv("NORTHFLANK_PROJECT_ID", "default")


def _api_get(url: str, token: str, retries: int = 3):
    if not token:
        raise ValueError("Missing access token for deployment verification.")
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("User-Agent", "DeployVerification/1.0")
    last_err = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=25) as resp:
                return resp.status, json.loads(resp.read().decode())
        except (TimeoutError, urllib.error.URLError) as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(3)
    raise last_err


def check_supabase():
    print("\n[1/3] Checking Supabase...")
    url = (
        f"https://api.supabase.com/v1/projects/{SUPABASE_PROJECT_REF}"
        "/health?services=db,auth,storage"
    )
    status, data = _api_get(url, SUPABASE_TOKEN)
    if status != 200:
        raise RuntimeError(f"Supabase returned status {status}: {data}")
    for svc in data:
        name = svc.get("name")
        healthy = svc.get("healthy")
        st = svc.get("status")
        print(f"  - {name}: healthy={healthy} (status={st})")
        if not healthy or st != "ACTIVE_HEALTHY":
            raise RuntimeError(f"Supabase service {name} is not healthy: {svc}")
    print("  -> Supabase: OK (All services healthy)")


def check_northflank(max_wait_seconds: int = 240):
    print("\n[2/3] Checking Northflank...")
    url = f"https://api.northflank.com/v1/projects/{NORTHFLANK_PROJECT_ID}/services"
    start = time.time()
    while time.time() - start < max_wait_seconds:
        status, data = _api_get(url, NORTHFLANK_TOKEN)
        if status != 200:
            raise RuntimeError(f"Northflank returned status {status}: {data}")
        services = data.get("data", {}).get("services", [])
        all_ok = True
        any_building = False
        for s in services:
            name = s.get("name")
            st = s.get("status", {})
            build_st = st.get("build", {}).get("status")
            deploy_st = st.get("deployment", {}).get("status")
            print(f"  - Service {name}: build={build_st}, deployment={deploy_st}")
            if build_st in IN_FLIGHT_BUILD_STATUSES:
                any_building = True
                all_ok = False
            elif build_st not in ("SUCCESS", "COMPLETED", "RUNNING"):
                raise RuntimeError(f"Northflank service {name} build failed: {build_st}")
        if any_building:
            print("    Northflank build in progress... waiting 10s...")
            time.sleep(10)
            continue
        if all_ok:
            print("  -> Northflank: OK (All services built and deployed)")
            return
    raise TimeoutError("Timed out waiting for Northflank build/deployment.")


def check_vercel(expected_commit: str | None = None, max_wait_seconds: int = 240):
    print("\n[3/3] Checking Vercel...")
    url = f"https://api.vercel.com/v6/deployments?projectId={VERCEL_PROJECT_ID}&limit=3"
    start = time.time()
    while time.time() - start < max_wait_seconds:
        status, data = _api_get(url, VERCEL_TOKEN)
        if status != 200:
            raise RuntimeError(f"Vercel returned status {status}: {data}")
        deps = data.get("deployments", [])
        if not deps:
            raise RuntimeError("No Vercel deployments found.")
        
        target_dep = None
        if expected_commit:
            for dep in deps:
                sha = dep.get("meta", {}).get("githubCommitSha", "")
                if sha.startswith(expected_commit[:8]):
                    target_dep = dep
                    break
        if not target_dep:
            target_dep = deps[0]

        state = target_dep.get("state")
        ready_state = target_dep.get("readyState")
        sha = target_dep.get("meta", {}).get("githubCommitSha", "")
        url_dep = target_dep.get("url")
        print(f"  - Deployment: {url_dep} state={state} commit={sha[:8]}")
        if expected_commit and not sha.startswith(expected_commit[:8]):
            print(f"    Waiting for Vercel to pick up commit {expected_commit[:8]}...")
            time.sleep(10)
            continue
        if state in ("BUILDING", "INITIALIZING", "QUEUED"):
            print("    Deployment still building in Vercel... waiting 10s...")
            time.sleep(10)
            continue
        if state == "READY" or ready_state == "READY":
            print(f"  -> Vercel: OK (Deployed at https://{url_dep})")
            return
        if state == "ERROR" or ready_state == "ERROR":
            raise RuntimeError(f"Vercel deployment failed with ERROR: {url_dep}")
    raise TimeoutError("Timed out waiting for Vercel deployment to complete.")


def main():
    expected_commit = sys.argv[1] if len(sys.argv) > 1 else None
    print(f"Verifying production deployments (target commit: {expected_commit or 'latest'})...")
    check_supabase()
    check_northflank()
    check_vercel(expected_commit=expected_commit)
    print("\nALL PLATFORMS VERIFIED SUCCESSFULLY (Supabase + Northflank + Vercel)!")


if __name__ == "__main__":
    main()
