#!/bin/bash
# start-mark.sh NUMBER: shows with an "eyes" reaction that an agent started on this issue or pull request.
# The coordinator starts an item again when it has the label of a step and no newer mark.
n=$1; repo="{{REPO}}"; me="{{ACCOUNT}}"
for id in $(gh api "repos/$repo/issues/$n/reactions?per_page=100" --jq ".[]|select(.content==\"eyes\" and .user.login==\"$me\")|.id"); do
  gh api -X DELETE "repos/$repo/issues/$n/reactions/$id"
done
gh api -X POST "repos/$repo/issues/$n/reactions" -f content=eyes --silent
