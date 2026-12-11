# Orihost deployment

The bot runs on the Orihost free panel (`panel.orihost.com`) as server
`f469b8f4` ("Soul's Empire"), using the Python 3.13 runtime.

## Automatic deploys

`.github/workflows/deploy.yml` deploys every push to `main` that touches bot
code:

1. Builds a zip with `app.py`, `main.py`, `requirements.txt`, `pyproject.toml`,
   and `bot/`.
2. Uploads it through the Orihost client API.
3. Unzips it over the server root.
4. Restarts the server, which re-runs `pip install -r requirements.txt` and
   starts `python app.py`.

`data/` and `.env` are never included in the archive, so live levels, cases,
tickets, transcripts, and the bot token stay untouched.

## Required repository secrets

| Secret | Value |
| --- | --- |
| `ORIHOST_API_KEY` | Panel API key (`Account → API`) |
| `ORIHOST_SERVER_ID` | `f469b8f4` |

Set them with:

```bash
gh secret set ORIHOST_API_KEY
gh secret set ORIHOST_SERVER_ID
```

## Manual deploy

Use **Actions → Deploy to Orihost → Run workflow**, or push to `main`.

## Server startup variables

| Variable | Value |
| --- | --- |
| `PY_FILE` | `app.py` |
| `REQUIREMENTS_FILE` | `requirements.txt` |
| `AUTO_UPDATE` | off (the workflow deploys instead) |

## First-time files

`.env` and `data/` are uploaded once by hand and then left alone. Back up
`data/` before moving servers.
