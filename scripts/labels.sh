#!/bin/sh
# Creates the factory's labels. Run it again whenever you like: a label that is there is only given its text again.
# Usage: scripts/labels.sh owner/app owner/board
set -eu
app=${1:?usage: labels.sh owner/app owner/board}
board=${2:?usage: labels.sh owner/app owner/board}
label() { gh label create "$2" -R "$1" --color "$3" --description "$4" --force; }

for repo in "$app" "$board"; do
  label "$repo" needs-plan 5319e7 "The planner breaks it down"
  label "$repo" needs-design 5319e7 "The design explorer draws it first"
  label "$repo" needs-human d93f0b "Waits for a person: the question goes to Slack"
  label "$repo" stop-all b60205 "While this is open, no agent starts anything"
  label "$repo" urgent b60205 "Goes first"
done

label "$app" needs-check fbca04 "The issue checker reads it"
label "$app" agent-ready 0e8a16 "Clear enough to build: the coordinator starts it"
label "$app" building 1d76db "A builder has it, until its pull request is closed"
label "$app" needs-qa fbca04 "QA uses it and the reviewer reads it, side by side"
label "$app" needs-review fbca04 "The reviewer finishes the review"
label "$app" needs-fix d93f0b "The fixer has it"
label "$app" review-pass 0e8a16 "Both passed it: the merger has it"
label "$app" hold cccccc "Agents leave it alone"
label "$app" bug d73a4a "Something does not work"
label "$app" epic 5319e7 "Holds smaller issues, is never built itself"
label "$app" roadmap cccccc "Later: nobody starts it"
label "$app" error-fix d73a4a "Comes from the error tracker"
label "$app" gardener c2e0c6 "Turns a repeated mistake into a check"

label "$board" prd 5319e7 "A product document to plan"
label "$board" plan-approved 0e8a16 "The planner makes the issues"
label "$board" planned c2e0c6 "Its issues exist"
label "$board" ready 0e8a16 "Small enough to go straight to the planner"
label "$board" idea cccccc "Not decided yet: agents leave it alone"
label "$board" waiting cccccc "Waits for something outside: agents leave it alone"
label "$board" parked cccccc "Put aside: agents leave it alone"
