#!/usr/bin/env python3
import base64, json, os, pathlib, random, sys, time, tomllib, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
FREE = ("stopped", "created")


def ask(url, token, method="GET", body=None, headers={}):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data, {"Authorization": token, "Content-Type": "application/json", **headers}, method=method)
    with urllib.request.urlopen(request, timeout=90) as answer:
        return json.loads(answer.read() or "null")


def app():
    return tomllib.loads(pathlib.Path(os.environ["CONFIG"]).read_text())["app"]


def fly(path, method="GET", body=None, headers={}):
    return ask(f"https://api.machines.dev/v1/apps/{app()}/{path}", os.environ["FLY_TOKEN"], method, body, headers)


def github(path="", method="GET", body=None):
    return ask(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}{path}", f"Bearer {os.environ['ADMIN_TOKEN']}", method, body)


def lease(machine):
    try:
        return {"fly-machine-lease-nonce": fly(f"machines/{machine}/lease", "POST", {"ttl": 120})["data"]["nonce"]}
    except urllib.error.HTTPError as e:
        print(f"{machine} is taken ({e.code})")
        return None


def let_go(machine, held):
    try:
        fly(f"machines/{machine}/lease", "DELETE", headers=held)
    except urllib.error.HTTPError as e:
        print(f"the lease of {machine} ends by itself ({e.code})")


def wait_for(machine, state, instance):
    fly(f"machines/{machine}/wait?state={state}&timeout=60&instance_id={instance}")


def awake_config(config, runner, sign_in, minutes):
    start = base64.b64encode((HERE / "start.sh").read_bytes()).decode()
    return {
        **config,
        "env": {**config.get("env", {}), "RUNNER_JIT": sign_in, "MINUTES": str(minutes)},
        "metadata": {**config.get("metadata", {}), "runner": runner},
        "restart": {"policy": "no"},
        "files": [{"guest_path": "/fleet/start.sh", "raw_value": start}],
        "init": {"exec": ["/bin/bash", "/fleet/start.sh"]},
    }


def asleep_config(config):
    return {**config, "env": {k: v for k, v in config.get("env", {}).items() if k != "RUNNER_JIT"}}


def register(name):
    made = github("/actions/runners/generate-jitconfig", "POST", {"name": name, "runner_group_id": 1, "labels": ["self-hosted", name]})
    print(f"::add-mask::{made['encoded_jit_config']}")
    return made["encoded_jit_config"]


def try_to_wake(machine, runner, minutes):
    held = lease(machine)
    if not held:
        return False
    try:
        now = fly(f"machines/{machine}")
        if now["state"] not in FREE:
            return False
        runner["sign_in"] = runner.get("sign_in") or register(runner["name"])
        try:
            woken = fly(f"machines/{machine}", "POST", {"config": awake_config(now["config"], runner["name"], runner["sign_in"], minutes)}, held)
            wait_for(machine, "stopped", woken["instance_id"])
            fly(f"machines/{machine}/start", "POST", headers=held)
            wait_for(machine, "started", woken["instance_id"])
        except urllib.error.HTTPError as e:
            print(f"::warning::{machine} did not wake: {e.code} {e.read().decode(errors='replace')[:300]}")
            return False
        print(f"woke {now['name']}")
        return True
    finally:
        let_go(machine, held)


def wake():
    if github()["private"] is not True:
        sys.exit("::error::This repo is public. A stranger's pull request could run code on its runners, so none is woken.")
    runner = {"name": f"fly-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}-{random.randrange(16**6):06x}"}
    until = time.time() + int(os.environ["WAIT"]) * 60
    while True:
        machines = fly("machines")
        if not machines:
            sys.exit(f"::error::{app()} has no machines: run gh fly-runners up in the repo.")
        free = [m["id"] for m in machines if m["state"] in FREE]
        random.shuffle(free)
        machine = next((m for m in free if try_to_wake(m, runner, os.environ["MINUTES"])), None)
        if machine:
            break
        if time.time() > until:
            sys.exit(f"::error::None of the {len(machines)} machines of {app()} became free. Run it again later, or raise RUNNERS in fly.toml.")
        print("all are busy, waiting", flush=True)
        time.sleep(20)
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"runner={runner['name']}\nmachine={machine}\n")


def put_to_sleep(machine, runner):
    held = lease(machine)
    if not held:
        return print("another run is waking it, so it had gone to sleep")
    try:
        now = fly(f"machines/{machine}")
        if now["config"].get("metadata", {}).get("runner") != runner:
            return print("another run has it already")
        if now["state"] not in FREE:
            fly(f"machines/{machine}/stop", "POST", {}, held)
            wait_for(machine, "stopped", now["instance_id"])
            print("stopped it")
        fly(f"machines/{machine}", "POST", {"config": asleep_config(now["config"])}, held)
        print(f"{now['name']} is asleep, without the sign-in of its last job")
    finally:
        let_go(machine, held)


def clean():
    machine, runner = os.environ["MACHINE"], os.environ["RUNNER"]
    put_to_sleep(machine, runner)
    for left in github(f"/actions/runners?name={runner}")["runners"]:
        if left["name"] == runner:
            github(f"/actions/runners/{left['id']}", "DELETE")
            print("took its runner off GitHub")


if __name__ == "__main__":
    {"wake": wake, "clean": clean}[sys.argv[1]]()
