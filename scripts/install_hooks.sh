#!/bin/sh
# Points git at the repository's hooks, so the data-policy checks run on every commit and push, and gives the clone the
# identity they ask for (ENV-7): the GitHub login as name and the noreply address as mail, read from `gh` and written
# to this clone's own config only. What the clone's config already has is never changed. Safe to run again.
set -e
cd "$(git rev-parse --show-toplevel)"
git config core.hooksPath .githooks
chmod +x .githooks/* 2>/dev/null || true
echo "hooks installed: core.hooksPath=.githooks"

by_hand() {
    echo "GitHub shows the noreply address under Settings, Emails:"
    echo "  git config user.name LOGIN"
    echo "  git config user.email ID+LOGIN@users.noreply.github.com"
}

name=$(git config --local --get user.name || true)
mail=$(git config --local --get user.email || true)
if [ -n "$name" ] && [ -n "$mail" ]; then
    echo "identity: this clone has its own, kept"
else
    login=$(gh api user --jq .login 2>/dev/null) || login=
    id=$(gh api user --jq .id 2>/dev/null) || id=
    if [ -n "$login" ] && [ -n "$id" ]; then
        [ -n "$name" ] || git config --local user.name "$login"
        [ -n "$mail" ] || git config --local user.email "$id+$login@users.noreply.github.com"
        echo "identity: set in this clone from gh (login and noreply address)"
    else
        echo "identity: NOT set, gh is missing or not logged in. Set it by hand:"
        by_hand
    fi
fi
case $mail in
    ""|*@users.noreply.github.com) ;;
    *)
        echo "identity: this clone's own mail is NOT a GitHub noreply address, so the hooks refuse it. Replace it by hand:"
        by_hand
        ;;
esac
echo "commit with TZ=UTC in the environment: git has no setting for the time zone, and the hooks refuse another one"
