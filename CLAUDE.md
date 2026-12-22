# This repo is public

Everybody can read each commit, also after a later delete. Check for private information before every commit and every push.

1. Turn on the check once in each clone: `git config core.hooksPath .githooks`. It stops a commit that holds a private word, an email address, a home folder path or a key. Never use `--no-verify`.
2. Read the whole diff yourself before the commit. The check knows only patterns.
3. Look at each new image, video, caption and audio file. The check cannot read them. Look for names, window titles, addresses, tabs and notifications.
4. Do not commit: an employer, its products, customers or internal tools; colleagues; private servers, email addresses, keys or tokens; private notes, memory files or transcripts.
5. Examples use invented content. The only real name allowed is Vojta.
6. Commit with a GitHub noreply address.
7. If you are not sure, do not commit. Ask Vojta.

If something private is already pushed, tell Vojta at once. A new commit does not remove it. Replace each key that was in it.
