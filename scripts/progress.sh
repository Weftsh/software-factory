#!/bin/bash
# progress.sh NUMBER start|now|end "TEXT": the one note on a pull request that says a fixer is at work.
n=$1; f="$HOME/progress-$n.id"; at=$(date -u '+%Y-%m-%d %H:%M UTC'); repo="{{REPO}}"; c="repos/$repo/issues/comments"
note="Fixer at work, $at: $3

This note is renewed at least every hour. When it is older than that, the fixer has stopped.

— Fixer"
say() { gh api -X PATCH "$c/$1" -f body="$2" --silent; }
case $2 in
start)
  for id in $(gh api --paginate "repos/$repo/issues/$n/comments?per_page=100" --jq '.[]|select(.performed_via_github_app.slug=="claude" and (.body|startswith("Fixer at work")))|.id'); do
    say "$id" "This fixer's round ended early. A newer fixer started at $at."
  done
  gh api -X POST "repos/$repo/issues/$n/comments" -f body="$note" --jq .id > "$f" ;;
now|end)
  case $(gh api "$c/$(cat "$f")" --jq .body) in "Fixer at work"*) ;; *) echo "NOT YOUR NOTE ANY MORE: do what STILL YOURS says"; exit 1 ;; esac
  if [ "$2" = now ]; then say "$(cat "$f")" "$note"; else say "$(cat "$f")" "This fixer's round is over, $at: $3"; fi ;;
esac
