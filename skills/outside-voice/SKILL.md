---
name: outside-voice
description: Use when the user says "outside voice", asks "should we do X or Y", or wants a second opinion on a plan, a diff or a technical decision that is expensive to reverse. Asks Gemini and Grok, and a fresh Claude agent that reads the code, then gives one recommendation.
---

# Outside voice

You wrote the plan, so you are a bad judge of it. This skill asks three others at the same time:

| Voice | How | Its job | It can see |
|---|---|---|---|
| Gemini | `scripts/ask-gemini.py` | argue for the best option that you did not choose | only the prompt |
| Grok | `scripts/ask-grok.sh` | find how this fails in practice | the prompt and the repo, read only |
| Claude | a new subagent | check the facts in the code | everything |

Use it for decisions where a mistake costs days. For a small choice, decide yourself. To find bugs in a diff, `/code-review` is cheaper.

## Install the voices

- Gemini: set `GEMINI_API_KEY`, or put the line `GEMINI_API_KEY=...` in a file and set `OUTSIDE_VOICE_ENV` to its path.
- Grok: install the `grok` CLI and sign in.

The prompt goes to Google and to xAI. Do not send secrets, private data or code that may not leave the company. If one voice is not installed, use the others and say which one is missing.

## Ask

1. Write one brief: the decision, the options, the limits, what you know and what you only assume. Do not say which option you prefer.
2. For a diff, add the same `git diff` output for every voice.
3. Add one line with the job of the voice (the table). Three equal prompts give three equal answers.
4. End with: "Pick one option. Give the strongest reason against your pick. Say what fact would change your mind. Mark each claim that you did not check."
5. Send all three in one message. Use files, because quotes and `$` in a command line damage the prompt:

```bash
S=~/.claude/skills/outside-voice/scripts
D=$(mktemp -d)   # a new folder each time: other sessions can run this skill too
# write $D/gemini.txt and $D/grok.txt, then:
python3 $S/ask-gemini.py < $D/gemini.txt > $D/gemini.out &
bash $S/ask-grok.sh "$PWD" < $D/grok.txt > $D/grok.out &
wait; wc -c $D/*.out
```

An empty or very short answer is a failed voice, not an agreement. Try it once more, then report it as missing.

## Decide

1. Check each claim that would change the decision. A claim about the code counts only with a `file:line` that you opened.
2. Compare the reasons, not the number of votes. Two voices with the same wrong assumption are one mistake.
3. If they disagree, find out why. A missing fact: look it up. A different priority (speed or safety): show both sides to the user.
4. If the step cannot be undone, the user decides, also when all voices agree.

Report:

```
Recommendation: <one option>, confidence <high | medium | low>
Gemini: <pick and main reason>
Grok:   <pick and main reason>
Claude: <pick and main reason, file:line>
Against it: <the best argument that is left>
Changes my mind: <a fact>
```
