# Pick the GTA 6 stream moments worth turning into Shorts

Below are {n} moments where a big streamer's chat suddenly exploded while they played GTA 6. For each you get:
the streamer, viewers, how hard chat spiked (z = how unusual, unique = different chatters, reaction share and
kinds), what chat typed, which how / where questions chat asked, how much louder the streamer got (dB), and the transcript around the moment
(`>>>` marks where chat exploded; game characters are mixed in with the streamer).

Score each 1-10 for: **would a stranger who scrolls past watch this to the end and replay it?**
- 8-10: clear setup + payoff anyone gets (spectacular fail, jump scare, hilarious reaction, rage, insane stunt,
  absurd GTA 6 physics/NPC moment, great banter) with strong streamer reaction.
- 5-7: funny or exciting but needs some context, or the reaction is weak.
- 1-4: inside jokes, chat reacting to a donation/raid/sub alert/off-screen thing, cutscene without reaction,
  menus, "stream is starting", talking about something unrelated, non-English.
When a moment's transcript is thin (little or garbled speech) but chat exploded, Read its `frames` sheet
before scoring: chat may be reacting to something visual (crash, stunt, glitch, jump scare). Only open sheets
for those moments; the transcript is enough for the rest.
Also reject anything mainly about: real-world tragedy, sexual content, hateful speech, doxxing.

**v2: look for the secret.** The GTA 6 clips with crores of views aren't people screaming: each one shows a
secret a viewer can learn and use (a hidden place, a car with no tracker, an NPC/police mechanic, a trick, a glitch,
a money/escape method, an easter egg). When chat asks "how did he do that?" / "where is that?" / "kaise?" / "kahan?",
there usually is one. A moment with a clear, true secret that the clip shows: +1 or +2 on its score (a 6 becomes
7-8). Only name a secret the footage or transcript actually shows; never invent one.

Return JSON only, matching the schema: one entry per moment, in the same order, with `id`, `score`,
`keep` (true if score >= 6), `what` (one line: what happens, in plain words), and `secret`: one line a viewer
can learn from it ("cops ignore you if you change clothes inside the barber shop"), or "" if there is none.

{moments}
