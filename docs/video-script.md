# Demo video script (3:00 max, YouTube unlisted)

Goal: in under 3 minutes, show that **a health-insurance application is completed by speaking**, live, in Hinglish, and that the repo starts with one command. Reuse clips from the existing product video where they already show these beats; re-record only what's missing.

Record at 1080p, browser zoom 110–125% so text is readable. Two browser windows side by side for the live call: agent screen (left, large) and customer page (right, small), or the customer on a phone.

| Time | On screen | Voice-over (say it, or use captions) |
|---|---|---|
| 0:00–0:15 | Home screen (`/`): headline "Buy health insurance by talking, not by filling a form" | "Most Indians who start an online health-insurance form never finish it. It's long, it's in English, it's full of jargon. Wiser turns that form into a conversation." |
| 0:15–0:25 | Lead card: "Online quote form (abandoned)" | "Ankit dropped off the online form. An agent calls him back. Watch what happens when he just talks." |
| 0:25–1:35 | **Live call** in Hinglish. Customer: "Main, wife, beta aur papa. Papa 62 ke hain, unko sugar hai." Show: transcript, *Members count 4*, *Eldest age 62*, *Health conditions: diabetes* filling in the application with their quotes; checklist C1–C3 ticking; the "Ask next" prompt changing | "Nobody is typing. Wiser hears both sides. The application fills itself from what Ankit says, and every field shows the line it came from. The checklist ticks as the agent says the required disclosures." |
| 1:35–1:55 | Customer objects: "Office ka cover hai na." Objection prompt appears; agent reads it | "When Ankit objects, the agent gets the right answer on screen, in the same language." |
| 1:55–2:15 | Agent clicks the **mic** in the ask box and says "free look kitne din ka hai?". Call mic mutes; answer appears with source and quote | "The agent can ask the knowledge base by voice. The customer doesn't hear it. The answer comes with its source." |
| 2:15–2:30 | Agent says "claim 100% approve hoga". Red mis-selling alert | "And if the agent says something they shouldn't, Wiser flags it on the spot." |
| 2:30–2:45 | End call → wrap-up review → consent ticks → Save → "Sent to QA" | "At the end, the agent reviews and approves. Nothing is saved without them and without the customer's consent." |
| 2:45–3:00 | Terminal: `docker compose up --build`, then the home screen at localhost:3000 with "Gemini key not set" and **Play the recorded Hinglish call** | "It runs with one command and no keys. Wiser: buy health insurance by talking. Code is on GitHub." |

Notes
- Keep it at or under **3:00**. Check the uploaded length on YouTube; it must be Public or Unlisted (not Private).
- If the live call is unreliable on the day, record 0:25–2:45 with **Play the recorded Hinglish call** (it plays the real call audio) and record the voice-ask beat separately on a live call.
- Don't show any real phone number, key or email on screen.
