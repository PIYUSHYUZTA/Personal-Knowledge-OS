# Git notes

Undo the last commit but keep the changes: `git reset --soft HEAD~1`. Only do this as long as nobody else has the commit.

If the commit is already shared, use `git revert`. It adds a new commit that cancels the old one, so nobody's history breaks.

`git stash` puts unfinished work aside, and `git stash pop` brings it back. Handy when you have to switch branches quickly.

A merge keeps both histories and joins them with an extra commit. A rebase replays your commits on top of the other branch and gives one straight line.

`git bisect` finds the commit that introduced a bug. You mark one good and one bad version, and Git halves the range until only one commit is left.

`.gitignore` works only for files that Git does not track yet. For the others, run `git rm --cached` first.

A password that was pushed once stays in the history, even after the file is deleted. Change the password.
