# Claude setup

The skills that I use with [Claude Code](https://claude.com/claude-code): how a session starts, asks, reviews, opens a pull request, cleans up and works on alone while I am away.

**Watch first:** the tour in under three minutes. GitHub starts it without sound, so click the speaker icon in the player.

https://github.com/user-attachments/assets/eeff36f9-cf92-4f6c-94e9-48540ff54fed

## Install

```sh
git clone https://github.com/sykoravojtech/claude-setup
cd claude-setup
./install.sh
```

The script installs the skills, the [status line and the Herdr sidebar](#status-line-and-herdr-sidebar). It links each skill into `~/.claude/skills`. Keep the folder where it is: an update is then one `git pull`. If you already have a skill with the same name, the script asks first and moves yours to `~/.claude/skills-backup`. To install only some skills, name them: `./install.sh away grilling`.

To remove a skill, delete its link in `~/.claude/skills`.

## Status line and Herdr sidebar

![A drawing with invented sessions: the Herdr sidebar with title, branch, model and context of each agent, and the status line under a terminal](docs/statusline-sidebar.png)

*A drawing with invented sessions. The status line text is the output of the script.*

- **Status line:** model, effort, folder, the context used of the full model window, and the 5 hour and 7 day limits. It works without Herdr.
- **Herdr app sidebar:** for each agent its title, folder and branch, model, effort and context. The title color shows the state.
- **Herdr CLI plugin:** the same facts in the sidebar of the terminal [Herdr](https://herdr.dev).

```sh
./install.sh herdr statusline
```

The script copies these files, so run it again after a `git pull`. It asks before it replaces a file with other content, and keeps a backup in `~/.claude/setup-backup`. It does not edit `settings.json`: it prints the line to add. It also prints the command that switches Herdr to the new sidebar. Without Herdr it installs only the status line.

## The skills

| Skill | What it does | Needs |
|---|---|---|
| [reading-up](skills/reading-up/SKILL.md) | Loads the context of a component before work starts | |
| [grilling](skills/grilling/SKILL.md) | Questions your plan, one question at a time | |
| [outside-voice](skills/outside-voice/SKILL.md) | Asks Gemini, Grok and a fresh Claude for a second opinion | a Gemini key, the `grok` CLI |
| [visual-page](skills/visual-page/SKILL.md) | Explains something as a local page with few words | Google Chrome |
| [review-changes](skills/review-changes/SKILL.md) | You accept or reject each edit of a page on localhost | Python 3.9 |
| [red-team-review](skills/red-team-review/SKILL.md) | Looks at your own code as an attacker would | |
| [finalizing-pr](skills/finalizing-pr/SKILL.md) | The steps before a pull request opens | `gh` |
| [post-merge-cleanup](skills/post-merge-cleanup/SKILL.md) | Proves that a merge landed, then removes the worktree and branch | `gh` |
| [overwatch](skills/overwatch/SKILL.md) | One local board for many Claude sessions | macOS, Python 3.9, `gh`, [Herdr](https://herdr.dev) |
| [away](skills/away/SKILL.md) | Works on alone while you are out, then reports | |
| [peekaboo](skills/peekaboo/SKILL.md) | Sees and controls Mac apps | macOS, [Peekaboo](https://github.com/openclaw/Peekaboo) |
| [lab-lessons](skills/lab-lessons/SKILL.md) | Saves the lessons of a session in your notes | |
| [tandem](https://github.com/sykoravojtech/tandem) | Claude speaks to you and listens. It has its own repo and its own install steps | macOS |

`finalizing-pr` and `post-merge-cleanup` name skills of the [superpowers](https://github.com/obra/superpowers) plugin. They work without it.

`finalizing-pr` tells Claude to leave out its attribution lines. Remove that rule if you want them.

## Memory

Claude Code can keep small memory files: one fact in each file, and an index that every session reads. [examples/memory](examples/memory) shows an invented one. My own memory files, and the knowledge base in the video, are private and not in this repo.

## Tests

```sh
python3 tests/test_install.py
python3 skills/review-changes/tests/test_review.py
for t in state live server; do python3 skills/overwatch/tests/test_$t.py; done
```

## Credits

- The idea of `grilling` comes from the [skills of Matt Pocock](https://github.com/mattpocock/skills) (MIT). The text here is new.
- [Peekaboo](https://github.com/openclaw/Peekaboo) is by Peter Steinberger.
- The status line is a changed Python version of the one in [get-shit-done](https://github.com/gsd-build/get-shit-done) by Lex Christopherson ([MIT](statusline/LICENSE-get-shit-done)).
- The sidebar mod and layout are changed copies of files of the [Herdr app](https://github.com/herdrdev/herdr-app) ([Apache 2.0](herdr/app/mods/my-agents/LICENSE-herdr)).

## Licence

[MIT](LICENSE), except the files from other projects that Credits names.
