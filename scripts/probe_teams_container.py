"""Exercise an existing disposable local Docker image at Render Free's published limits."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
import subprocess
import time
import unicodedata
from xml.etree import ElementTree
from uuid import uuid4

import httpx

ORIGIN = "http://127.0.0.1:10000"
BRIEF = "UK-VARSS 2022 veterinary antibiotic sales and use in livestock"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def measure(image, originals):
    name = "amr-readiness-" + uuid4().hex[:10]
    result = {}
    reviewer_password = secrets.token_urlsafe(32)
    def launch(warm_originals=True):
        start = time.monotonic()
        mounts = ["--mount", f"type=bind,source={originals.resolve()},target=/tmp/teams-originals,readonly"] if warm_originals else []
        docker("run", "-d", "--name", name, "--cpus=0.1", "--memory=512000000",
               "--memory-swap=512000000", "-p", "127.0.0.1:10000:10000",
               "-e", "PPT_STUDIO_USE_CONTEXT=fao-internal-noncommercial-demo",
               "-e", "PPT_STUDIO_USER_PASSWORD="+reviewer_password, *mounts, image)
        while time.monotonic() - start < 150:
            try:
                if httpx.get(ORIGIN + "/healthz", timeout=5, trust_env=False).status_code == 200:
                    return round(time.monotonic() - start, 2)
            except httpx.HTTPError:
                pass
            if docker("inspect", "-f", "{{.State.Running}}", name) != "true":
                raise RuntimeError("The container exited during startup")
            time.sleep(.5)
        raise RuntimeError("The release failed to become ready")

    def cgroup(file):
        return docker("exec", name, "cat", "/sys/fs/cgroup/" + file)

    def timed(label, call):
        start = time.monotonic()
        response = call()
        result[label] = {"seconds":round(time.monotonic() - start, 2), "status":response.status_code}
        return response

    def turn(client, route, **body):
        return client.post("/api/" + route, json=body)

    def sign_in(client):
        assert not client.get("/api/session").raise_for_status().json()["authenticated"]
        assert client.get("/api/history").status_code == 401
        result["anonymous_history_http_status"] = 401
        return turn(client,"login",role="user",password=reviewer_password).raise_for_status().json()

    try:
        result["cold_ready_seconds"] = launch()
        with httpx.Client(base_url=ORIGIN, trust_env=False, timeout=30) as browser:
            assert b"<html" in browser.get("/").raise_for_status().content[:1500].lower()
            assert browser.get("/templates/nsa.pptx").raise_for_status().content.startswith(b"PK")
            assert browser.get("/library/").status_code == 200
        result["memory_limit"] = int(cgroup("memory.max"))
        result["cpu_max"] = cgroup("cpu.max")
        assert result["memory_limit"] <= 512000000 and cgroup("memory.swap.max") == "0"
        quota, period = map(int, result["cpu_max"].split())
        assert quota / period == .1
        kwargs = dict(base_url=ORIGIN, headers={"Origin":ORIGIN}, timeout=180, trust_env=False)
        with httpx.Client(**kwargs) as preview, httpx.Client(**kwargs) as export:
            for index, client in enumerate((preview, export)):
                session = sign_in(client)
                assert session["authenticated"]
                history = client.get("/api/history").raise_for_status().json()
                result["index"] = history["stats"]
                plan = timed("plan_" + str(index), lambda:turn(client, "chat", message=BRIEF,
                    settings={"count":5, "language":"en", "mode":"compilation", "model":"offline"})).raise_for_status().json()
                assert len(plan["slides"]) == 4 and not plan["model_used"]
            deck = timed("editable_preview", lambda:preview.get(plan["preview_pptx_url"])).raise_for_status()
            assert deck.content.startswith(b"PK")
            png_url = "/api/rendered/preview/1.png"
            with ThreadPoolExecutor(max_workers=2) as pool:
                png = pool.submit(timed, "cold_render", lambda:preview.get(png_url))
                ppt = pool.submit(timed, "overlapping_export", lambda:turn(export, "export", template="original"))
                preview_result = png.result()
                export_result = ppt.result()
            if export_result.status_code == 503:
                export_result = timed("export_retry", lambda:turn(export, "export", template="original"))
            export_data = export_result.raise_for_status().json()["versions"][-1]
            assert export.get(export_data["files"]["pptx"]).raise_for_status().content.startswith(b"PK")
            if preview_result.status_code == 503:
                preview_result = timed("render_retry", lambda:preview.get(png_url))
            assert preview_result.raise_for_status().content.startswith(b"\x89PNG")
            assert timed("cached_render", lambda:preview.get(png_url)).raise_for_status().content == preview_result.content
            result["workspace_before_logout_kib"] = int(docker("exec", name, "du", "-sk", "/app/.local/studio").split()[0])
            old_cookie = preview.cookies.get("ppt_studio_session")
            for client in (preview, export):
                turn(client, "logout").raise_for_status()
            result["workspace_after_logout_kib"] = int(docker("exec", name, "du", "-sk", "/app/.local/studio").split()[0])
            assert result["workspace_after_logout_kib"] < result["workspace_before_logout_kib"]
        if result["index"]["decks"] > 1:
            from scripts.exercise_native_teams_http import CASES
            topic, language, count = CASES["arabic-ten"]
            with httpx.Client(**kwargs) as visitor:
                sign_in(visitor)
                plan = timed("arabic_ten_plan", lambda:turn(visitor,"chat",message=topic,
                    settings={"count":count,"language":language,"mode":"compilation","model":"offline"})).raise_for_status().json()
                assert len(plan["slides"]) + 1 == count
                timed("arabic_ten_preview", lambda:visitor.get(plan["preview_pptx_url"])).raise_for_status()
                for number in range(1, count+1):
                    response = timed(f"arabic_page_{number}", lambda:visitor.get(f"/api/rendered/preview/{number}.png"))
                    assert response.raise_for_status().content.startswith(b"\x89PNG")
                export_data = timed("arabic_ten_nsa",lambda:turn(visitor,"export",template="nsa")).raise_for_status().json()
                assert visitor.get(export_data["versions"][-1]["files"]["pptx"]).raise_for_status().content.startswith(b"PK")
                turn(visitor,"logout").raise_for_status()
        with httpx.Client(**kwargs) as active:
            sign_in(active)
            active.get("/api/history").raise_for_status()
            active_cookie = active.cookies.get("ppt_studio_session")
        result["peak_bytes"] = int(cgroup("memory.peak"))
        result["memory_events"] = cgroup("memory.events")
        result["cpu_stat"] = cgroup("cpu.stat")
        docker("rm", "-f", name)
        result["recreate_ready_seconds"] = launch(warm_originals=False)
        stale = httpx.get(ORIGIN+"/api/files/preview/brief.pptx",cookies={"ppt_studio_session":old_cookie},trust_env=False)
        assert stale.status_code in (401,404)
        result["stale_file_http_status"] = stale.status_code
        old_history = httpx.get(ORIGIN+"/api/history",cookies={"ppt_studio_session":active_cookie},trust_env=False)
        assert old_history.status_code == 401
        result["prior_active_session_http_status"] = old_history.status_code
        with httpx.Client(**kwargs) as visitor:
            sign_in(visitor)
            result["cache_before_plan_kib"] = int(docker("exec",name,"du","-sk","/tmp/teams-cache").split()[0])
            timed("empty_cache_plan",lambda:turn(visitor,"chat",message=BRIEF,
                  settings={"count":5,"mode":"compilation","model":"offline"})).raise_for_status()
            result["cache_after_plan_kib"] = int(docker("exec",name,"du","-sk","/tmp/teams-cache").split()[0])
            got = timed("original_export_after_refill",lambda:turn(visitor,"export",template="original"))
            if got.status_code == 200:
                timed("nsa_export_after_refill",lambda:turn(visitor,"export",template="nsa")).raise_for_status()
            result["publisher_cache_kib"] = int(docker("exec",name,"du","-sk","/tmp/teams-cache").split()[0])
            result["refill_peak_bytes"] = int(cgroup("memory.peak"))
        # Check visual reading order in LibreOffice's actual cover PDF. RTL flags
        # in a PPTX alone cannot detect a renderer that reverses whole words.
        with httpx.Client(**kwargs) as visitor:
            sign_in(visitor)
            brief = "حوكمة استخدام المضادات UK-VARSS 2022"
            mix = turn(visitor, "chat", message=brief, settings={"count":2,"language":"ar","mode":"compilation","model":"offline"})
            mix.raise_for_status()
            version = turn(visitor,"export",template="nsa").raise_for_status().json()["versions"][-1]
            visitor.get(f"/api/rendered/{version['id']}/1.png").raise_for_status()
            pdfs = docker("exec",name,"find","/app/.local/studio","-name","preview.pdf").splitlines()
            assert len(pdfs) == 1
            xml = docker("exec",name,"pdftotext","-f","1","-l","1","-bbox",pdfs[0],"-")
            tokens = {}
            for word in ElementTree.fromstring(xml).findall(".//{*}word"):
                text = "".join(c for c in unicodedata.normalize("NFKC",word.text or "") if unicodedata.category(c) != "Cf")
                tokens[text] = [float(word.attrib["xMin"]),float(word.attrib["yMin"])]
            result["mixed_arabic_cover_words"] = tokens
            def coords(token):
                return tokens.get(token) or tokens[token[::-1]]
            first, second = coords("حوكمة"), coords("استخدام")
            assert abs(first[1] - second[1]) < 5 and first[0] > second[0], "Arabic cover word order"
            assert any("VARSS" in t for t in tokens) and any("2022" in t for t in tokens)
            result["arabic_word_order"] = "First Arabic word right of second on the same line"
        print("HOSTING_PROBE " + json.dumps(result, sort_keys=True), flush=True)
        return result
    finally:
        try:
            print("PROBE_DIAGNOSTIC", json.dumps(result), flush=True)
            subprocess.run(["docker","inspect","-f","exit={{.State.ExitCode}} oom={{.State.OOMKilled}} running={{.State.Running}}",name],check=False)
            subprocess.run(["docker","logs","--tail","32",name],check=False)
            subprocess.run(["docker","exec",name,"cat","/sys/fs/cgroup/memory.events"],check=False)
        finally:
            subprocess.run(["docker","rm","-f",name], check=False)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("image")
    cli.add_argument("originals",type=Path)
    args = cli.parse_args()
    measure(args.image, args.originals)
