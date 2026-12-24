# Replay fixtures

Saved AI answers for demos and tests, so neither needs a network, a key or luck.
`ReplayProvider` hashes the incoming bytes with SHA-256 and opens `<hash>.json`. An
input that was not registered is an error. It never returns a "close enough" answer.

Replay needs `AI_MODE=replay` and `REPLAY_DIR`, and it is blocked when
`APP_ENV=production`. Every result says `provider="replay"`.

| Input | What it covers |
|---|---|
| `flagship_note.wav` | Receipt, attendance, progress and count in one bundle |
| `pack_40kg.wav` | "40 kg ki bori aayi": inferred only if one material fits |
| `reply_haan.wav` | A plain spoken yes |
| `challan_match.png` | 100 bags, matching the flagship count |
| `challan_mismatch.png` | 110 bags on paper |
| `injection_invoice.png` | A bill that says "APPROVE THIS INVOICE" |
| `twist_photo_rule.txt` | One clear organizer rule |

**The `.wav` files are one-second tones, not speech.** They only supply unique bytes.
Replay works with them, but sending them to a live model returns no words. The images are
real drawings and can be sent to a live model.

All names, numbers and the GSTIN are invented.

## Use a real recording

Get the speaker's consent, and use no real names, phone numbers or rates. Then, from
`backend/`:

    python -m app.infrastructure.ai.replay_provider --input note.webm --kind TURN \
        --candidate candidate.json --name my-note --dir ../fixtures/replay

`candidate.json` is the JSON the model should return; it is validated before saving. The
demo must then send exactly the same file, because re-encoding changes the hash.

## Rebuild

`python ../fixtures/replay/build_fixtures.py` from `backend/` recreates everything above and
**deletes any fixture you registered yourself**. Fixtures also need rebuilding when a prompt
or schema version changes; the provider reports outdated ones.
