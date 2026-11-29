# Round 2 submission checklist (deadline 30 Nov 2026, 11:59 pm; submit early)

| # | Item | Status | Where |
|---|---|---|---|
| 1 | Public GitHub repo | Done | https://github.com/Keshav-cs/hackathon |
| 1a | `docker-compose.yml` at the root, app on port 3000 | Done | `docker-compose.yml` |
| 1b | Starts and shows the main screen with no `.env` and no keys ("Gemini key not set") | Verified by CI on a clean machine | `.github/workflows/compose.yml` |
| 1c | `.env.example` with placeholders for every variable | Done | `.env.example` |
| 1d | 300+ lines of our own code written during the hackathon | Done, listed in the README | README "Built during this hackathon" |
| 2 | YouTube demo, 3:00 or less, public or unlisted | Video made (2:53, 1080p); to do: upload as Unlisted | `Wiser-Round2-Demo.mp4` (not in the repo); script in `docs/video-script.md` |
| 3 | Pitch deck PDF (30 pages or fewer, 10 MB or less, text readable) | Done: 12 pages | `deck/Wiser-NautAI-pitch.pdf` |
| 4 | Live link (optional bonus) | Done: same commit as the repo, Gemini on, no login for the home screen | https://rta-web-ljjdhbqxfq-el.a.run.app |

Before clicking Submit
1. Ask a teammate to run `git clone https://github.com/Keshav-cs/hackathon && cd hackathon && docker compose up --build` and open http://localhost:3000.
2. Open the YouTube link in a private window: it must play without signing in.
3. Open the live link in a private window: the home screen must load without a login.
4. Submit. The links are checked within about a minute; if the submission returns to draft, read the email, fix it and submit again.
