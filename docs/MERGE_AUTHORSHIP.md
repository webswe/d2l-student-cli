# Commit authorship and web merges

How to merge pull requests on GitHub without surprising attribution. **This is guidance; it changes
no account setting and rewrites no published history.** No email address appears here on purpose.

## Three different things

| Term | Meaning | Where it is set |
|---|---|---|
| **Author** | Who wrote the change. One name and one email per commit. | `user.name` / `user.email` in the committer's Git configuration, or GitHub's chosen commit email for web operations. |
| **Committer** | Who recorded the commit. For a squash or merge made on github.com this is GitHub itself, not the person. | Set by GitHub on a web merge. |
| **Co-author trailer** | A `Co-authored-by:` line at the end of the *message body*. It credits an additional person and is text only. | Typed into the message, or copied in by GitHub from the commits being squashed. |

Because a trailer is just message text, it can only be removed by editing the message *before* the
commit exists. Once published, removing it means rewriting history, which this project does not do.

## Why a web squash can differ from your local commits

- A squash on github.com creates a **new** commit. GitHub proposes a message made from the PR title
  and the messages of every commit in the branch, including any trailers they carry.
- The author email on that new commit comes from your GitHub account's commit-email choice at merge
  time, not from your local `user.email`.
- GitHub can add `Co-authored-by` lines for contributors it detects in the branch, which can include
  the merging account itself when its identity differs between commits.

## Checklist before each squash merge

1. **Check the PR branch's commits** for trailers you do not want:
   `git log origin/main..origin/<branch> --format=%B | grep -i co-authored`. New commits in this
   project carry none; commits made before the policy may.
2. **Edit the squash message in the merge box.** Replace the whole title and body with a short
   plain-language summary. Delete every `Co-authored-by:` line and any assistance or tool
   attribution. Do not accept the pre-filled body unread.
3. **Look at the commit-email selector** if the merge box offers one, and choose the account's
   no-reply address. Whether your personal address is private is an account setting
   (Settings, Emails, "Keep my email addresses private"); this repository cannot change it.
4. **Confirm the button is Squash and merge**, because the message you edit applies to that mode.
5. **After merging, check the result** without pasting it anywhere public:
   `git fetch && git log -1 origin/main --format='%an|%ae|%cn|%ce%n%B'`. Compare author email,
   committer and trailers with what you intended.
6. If it is wrong, **do not rewrite `main`**. Fix the process for the next merge (the checklist, or the
   account email setting) and note the exception here if it matters.

## Rules for new commits in this repository

- Author and committer are the owner's configured identity with the GitHub no-reply email.
- No `Co-authored-by` or tool-attribution trailers; no attribution wording in the title or body.
- Merge commits that bring `main` into a branch use a one-line message (remove git's "Conflicts"
  comment block before pushing).
- Inspect the full message before pushing: `git log -1 --format=%B`.

## Known limits

- Trailers already in published commits remain. `main` contains some from earlier work.
- A web merge's author email is decided by GitHub account settings outside this repository.
- Checking local metadata cannot show what GitHub will add on the server; verify after merging.
