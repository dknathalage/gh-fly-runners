# gh fly-runners

Run the GitHub Actions of a private repo on your own Fly.io machines. They sleep until a workflow wakes one, do one job on an empty
disk, and sleep again.

```
wake  →  your job  →  clean
```

You describe the machines in your repo, in two files:

| File | Says |
|---|---|
| `.github/runners/fly.toml` | the Fly app, the region, the size of the machines and how many |
| `.github/runners/Dockerfile` | what is installed on them |

## 1. Get ready

- Accounts on GitHub and [Fly.io](https://fly.io).
- `git`, `jq`, [`gh`](https://cli.github.com) and [`fly`](https://fly.io/docs/flyctl/install/), with `gh auth login` and `fly auth login` done.
- This tool:

```sh
gh extension install dknathalage/gh-fly-runners
```

## 2. Describe the machines

In your private repo:

```sh
gh fly-runners init
```

It writes the two files. Change them to what your jobs need. In `fly.toml`, `RUNNERS` is how many machines there are,
so how many jobs can run at once, and `DISK_GB` is the disk of each:

```toml
[env]
  RUNNERS = "2"
  DISK_GB = "8"

[[vm]]
  cpu_kind = "performance"
  cpus = 2
  memory = "4gb"
```

In the `Dockerfile`, keep the first line and end with `USER runner`:

```dockerfile
FROM ghcr.io/actions/actions-runner:latest
USER root
RUN apt-get update && apt-get install -y build-essential
USER runner
```

## 3. Make them

```sh
gh fly-runners up
```

It makes the Fly app, builds the image, makes the machines, asleep, and stores two secrets in your repo. On the way it asks for a GitHub
token, which you make in the browser with the link it shows: choose your repo, and the one permission **Administration: Read and write**.

Commit `.github/runners`.

## 4. Use them

`.github/workflows/ci.yml`:

```yaml
name: CI
on: [push]
permissions:
  contents: read
jobs:
  wake:
    runs-on: ubuntu-latest
    outputs:
      runner: ${{ steps.wake.outputs.runner }}
      machine: ${{ steps.wake.outputs.machine }}
    steps:
      - uses: actions/checkout@v4
      - id: wake
        uses: dknathalage/gh-fly-runners/wake@main
        with:
          fly-token: ${{ secrets.RUNNERS_FLY_TOKEN }}
          github-token: ${{ secrets.RUNNERS_GITHUB_TOKEN }}

  test:
    needs: wake
    runs-on: ${{ needs.wake.outputs.runner }}
    timeout-minutes: 50
    steps:
      - uses: actions/checkout@v4
      - run: ./test.sh

  clean:
    needs: [wake, test]
    if: always() && needs.wake.outputs.machine
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: dknathalage/gh-fly-runners/clean@main
        with:
          fly-token: ${{ secrets.RUNNERS_FLY_TOKEN }}
          github-token: ${{ secrets.RUNNERS_GITHUB_TOKEN }}
          runner: ${{ needs.wake.outputs.runner }}
          machine: ${{ needs.wake.outputs.machine }}
```

Put your own steps into `test`. Three things to know:

- **One wake is for one job.** The job needs only `wake`: if none comes within three minutes, the machine sleeps again. For two jobs
  side by side, wake twice.
- **The disk is empty each time.** Tools belong in the `Dockerfile`, downloads and compiled libraries in `actions/cache`.
- **`clean` runs however the job ended.** It stops the machine if it is still awake and removes its runner from GitHub.

Options of `wake`:

| Option | Default | |
|---|---|---|
| `minutes` | 60 | the machine stops after this long. Keep `timeout-minutes` below it |
| `wait` | 10 | minutes to wait for a machine if all are busy. Then `wake` fails |

Both `wake` and `clean` take `config`, the path of the `fly.toml`, if it is not `.github/runners/fly.toml`.

## Change something

Edit either file and run `gh fly-runners up` again. It replaces the machines, and refuses while one is awake.

Do that every month or two even without a change: it brings GitHub's newest runner, and GitHub gives no jobs to one that is too old.

To store a new GitHub token, run `gh secret delete RUNNERS_GITHUB_TOKEN` and then `gh fly-runners up`. The Fly token lasts a year and is renewed
in the same way, with `RUNNERS_FLY_TOKEN`.

## If something is stuck

| You see | Do |
|---|---|
| `wake` fails: no machine became free | run it again later, or raise `RUNNERS` and run `gh fly-runners up` |
| `wake` fails with 401 or 403 | a token has ended or does not cover this repo: store a new one, as above |
| the job waits although `wake` passed | cancel the run and run **all** its jobs again, as the machine sleeps by now |
| the job lacks a program | add it to the `Dockerfile` and run `gh fly-runners up` |

`gh fly-runners status` shows the app, its machines and the secrets. `fly logs -a <app>` shows what a machine did.

## Cost

Fly bills a machine awake by the second and a machine asleep for its image: see [Fly's prices](https://fly.io/docs/about/pricing/). At most
`RUNNERS` machines are awake at once. Nothing here stops the spending at an amount.

## Security

- **Private repos only.** `gh fly-runners` and `wake` refuse a public repo: a stranger's pull request could run code on your machines.
- **The GitHub token is strong.** GitHub has no smaller permission for registering runners than Administration, which can also change
  the repo's settings and delete it. Give it only the repos that need it, and pass it to no job but `wake` and `clean`. Whoever may push a
  workflow to the repo can use it.
- **The Fly token** reaches only this repo's Fly app.
- A job can reach the private network of your Fly organisation.

## Remove

```sh
gh fly-runners down
```

It asks first. Then delete the folder `.github/runners`, and the token on [GitHub](https://github.com/settings/personal-access-tokens).

## License

[MIT](LICENSE)
