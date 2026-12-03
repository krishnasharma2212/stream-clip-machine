## streamer
The streamer's own voice is the hook (IShowSpeed / Kai Cenat clip style). Pick the single most explosive or
quotable 1.2-3 s line or reaction from the payoff and put it FIRST as `cold_open` [a, b] (raw seconds; it is
replayed again later in its place, that's fine and makes people stay to see why). Start and end it on word
boundaries. `narration`: null. The hook_text sits over the cold open.

## narrator
A narrator voice (offline TTS) speaks over the first ~3 s while the game sound is lowered. Write
`narration.hook`: ONE sentence, 6-10 words (the voice speaks ~2.5 words/s: it must be over by ~3.5 s), adding
context or a take the viewer can't see on screen (stakes, irony: "Twelve years waiting for GTA 6. Then this.").
Not a description of what's visible. Optional `narration.outro`: <= 9 words, a short take or question
spoken over the last ~2 s ("Honestly, Rockstar saw this coming."), or omit it. `cold_open`: null.
The first frame must already be in motion: choose `in` accordingly.

## text
No voice, no teaser: start right in the action (`cold_open`: null, `narration`: null). The hook_text carries
the first 2-3 s alone, so make it the strongest question you can.

## explainer
v2, used when triage found a secret. The streamer's moment plays first (`cold_open` optional, like the streamer
style), then the clip ANSWERS chat's question. `narration.hook`: ONE sentence, 6-10 words, that asks the question
the clip answers ("He lost five stars in three seconds. Here's how."), spoken over the first ~3 s. `explain` is
required: the card + `say` (the narrator reads the trick) right after the payoff. Optional `narration.outro`:
<= 9 words ("Save this for when you play."). End on the payoff or the card, never trail off.
