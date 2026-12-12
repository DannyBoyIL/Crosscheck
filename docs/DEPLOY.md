# Deploying the demo

The public demo runs on the AWS EC2 instance that already runs Tally's demo, as its own compose
project. HTTPS is the server's front door, a third project:
[server-edge](https://github.com/DannyBoyIL/server-edge) in `~/edge`.

```
visitor ──HTTPS──▶ Caddy :443 (server-edge, ~/edge)
                     ├─ TALLY_DOMAIN      ──▶ tally:3000       (~/tally)
                     └─ CROSSCHECK_DOMAIN ──▶ crosscheck:8000  (this project, ~/crosscheck)
                         Docker network "edge"
```

Crosscheck and Tally know nothing about each other: each joins the `edge` network under its name.

**Cost:** nothing more on AWS. OpenAI only for live questions: about $0.0005 each, at most 100 a
day by default.

## Demo behaviour

- The four example questions replay answers recorded from the real pipeline
  (`data/demo/examples.json`): free and instant, for anyone. Re-record them after a change that alters
  their answers: `uv run python -m crosscheck.demo record`.
- Any other question goes to OpenAI live only with a personal access code from
  `CROSSCHECK_DEMO_ACCESS_CODES` (`name:code` pairs), at most `CROSSCHECK_DEMO_PER_CODE_DAILY_CAP`
  (20) a day per code and `CROSSCHECK_DEMO_DAILY_CAP` (100) in total. Without a key the demo answers
  the examples only.
- 20 questions a minute per visitor address.
- Visitors ask for a code through `CROSSCHECK_DEMO_REQUEST_ACCESS_URL`. To grant one: add
  `name:code` to `~/crosscheck/.env` (code: `openssl rand -hex 6`; never a `$`, which Docker Compose
  reads as a variable), run `docker compose up -d`, send
  the code. To revoke: remove it and restart the same way. Who asked live, and when:
  `docker compose logs crosscheck | grep live-question`.
- The database is read-only and the same in every container, so nothing needs a daily reset.
- The hard ceiling is the OpenAI balance (prepaid, auto-reload off): OpenAI's project limits warn but
  don't stop requests.

## One-time setup

The server ([Tally's DEPLOY.md](https://github.com/DannyBoyIL/Tally/blob/main/docs/DEPLOY.md)) and
its front door ([server-edge](https://github.com/DannyBoyIL/server-edge), with `CROSSCHECK_DOMAIN`)
come first. Until Crosscheck runs, its site answers 502; nothing else is affected.

1. **An OpenAI key for the demo:** in the `crosscheck` project, a new key `crosscheck-demo`.
2. **The server's `.env`**, from [deploy/.env.example](../deploy/.env.example):

   ```bash
   ssh -i ~/Downloads/tally-demo.pem ubuntu@<elastic-ip>
   mkdir -p crosscheck && nano crosscheck/.env && chmod 600 crosscheck/.env
   ```

3. **Automatic deploys:** in this repository's Settings → Secrets and variables → Actions, the same
   three values as Tally's (the deploy key can be the same one):

   | Kind | Name | Value |
   |---|---|---|
   | Variable | `DEPLOY_HOST` | the Elastic IP |
   | Secret | `DEPLOY_SSH_KEY` | the deploy-only private key |
   | Secret | `DEPLOY_KNOWN_HOSTS` | output of `ssh-keyscan -t ed25519 <elastic-ip>` |

   The next push to `main` builds the image, pushes `ghcr.io/dannyboyil/crosscheck`, copies
   `deploy/compose.yml` to `~/crosscheck` and starts it. Until `DEPLOY_HOST` is set, the deploy job is
   skipped.

## Operating it

```bash
docker compose ps                              # on the server, in ~/crosscheck
docker compose logs -f crosscheck
TAG=<commit sha> docker compose up -d          # roll back to an earlier release
docker stats --no-stream                       # memory: about 200 MB at peak, capped at 400 MB
```
