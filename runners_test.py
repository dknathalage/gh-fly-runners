import os, pathlib, tempfile, unittest, urllib.error
from unittest import mock
import runners


class World:
    def __init__(self, *states, private=True):
        self.machines = {str(n): {"id": str(n), "name": f"runner-{n}", "state": s, "instance_id": "i", "config": {"image": "own", "guest": {"cpus": 4}}} for n, s in enumerate(states)}
        self.private, self.registered, self.leased, self.taken = private, {}, set(), set()

    def fly(self, path, method="GET", body=None, headers={}):
        if path == "machines":
            return list(self.machines.values())
        _, machine, *what = path.split("?")[0].split("/")
        m = self.machines[machine]
        if what == ["lease"]:
            if method == "DELETE":
                return self.leased.discard(machine)
            if machine in self.taken:
                raise urllib.error.HTTPError("https://api.machines.dev", 409, "", None, None)
            self.leased.add(machine)
            return {"data": {"nonce": "n"}}
        if method == "POST":
            assert machine in self.leased and headers, "changed without a lease"
        if what == ["start"]:
            m["state"] = "started"
        if what == ["stop"]:
            m["state"] = "stopped"
        if not what and body:
            m["config"] = body["config"]
        return m

    def github(self, path="", method="GET", body=None):
        if path.endswith("generate-jitconfig"):
            self.registered[body["name"]] = len(self.registered) + 1
            return {"encoded_jit_config": "secret"}
        if method == "DELETE":
            self.registered = {n: i for n, i in self.registered.items() if str(i) != path.split("/")[-1]}
        return {"private": self.private, "runners": [{"name": n, "id": i} for n, i in self.registered.items()]}


class Runners(unittest.TestCase):
    def run_in(self, world, what, **env):
        with tempfile.TemporaryDirectory() as folder:
            config, output = pathlib.Path(folder, "fly.toml"), pathlib.Path(folder, "output")
            config.write_text('app = "some-app"\n')
            output.touch()
            env = {"CONFIG": str(config), "GITHUB_OUTPUT": str(output), "GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "1", "MINUTES": "5", "WAIT": "0", **env}
            with mock.patch.dict(os.environ, env), mock.patch.multiple(runners, fly=world.fly, github=world.github), mock.patch("builtins.print"), mock.patch("time.sleep"):
                what()
            return dict(line.split("=") for line in output.read_text().splitlines())

    def wake(self, world):
        out = self.run_in(world, runners.wake)
        return {"MACHINE": out["machine"], "RUNNER": out["runner"]}

    def test_only_a_sleeping_machine_is_woken_and_it_keeps_its_own_image_and_size(self):
        world = World("started", "stopped")
        woken = self.wake(world)
        config = world.machines["1"]["config"]
        self.assertEqual(woken["MACHINE"], "1")
        self.assertEqual((config["image"], config["guest"], config["env"]["RUNNER_JIT"]), ("own", {"cpus": 4}, "secret"))
        self.assertEqual((world.machines["1"]["state"], world.leased), ("started", set()))

    def test_a_taken_machine_is_passed_over(self):
        world = World("stopped", "stopped")
        world.taken = {"0"}
        self.assertEqual(self.wake(world)["MACHINE"], "1")

    def test_all_busy_none_there_or_a_public_repo_ends_red_without_a_runner(self):
        with mock.patch("time.time", side_effect=range(1000)):
            for world in (World("started"), World(), World("stopped", private=False)):
                with self.assertRaises(SystemExit):
                    self.wake(world)
                self.assertEqual(world.registered, {})

    def test_clean_stops_a_machine_that_is_still_awake_and_leaves_nothing(self):
        world = World("stopped")
        self.run_in(world, runners.clean, **self.wake(world))
        self.assertEqual((world.machines["0"]["state"], world.registered, world.leased), ("stopped", {}, set()))
        self.assertNotIn("RUNNER_JIT", world.machines["0"]["config"]["env"])

    def test_clean_leaves_a_machine_alone_that_another_run_has_woken(self):
        world = World("stopped")
        first = self.wake(world)
        world.machines["0"]["state"] = "stopped"
        self.wake(world)
        self.run_in(world, runners.clean, **first)
        self.assertEqual(world.machines["0"]["state"], "started")
        self.assertEqual(len(world.registered), 1)


if __name__ == "__main__":
    unittest.main()
