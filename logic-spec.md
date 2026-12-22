# Woodland Trail makeup planner: logic spec

Woodland Trail troop makeup-day planner. Reference implementation: `makeup_planner.py` (pure Python 3, standard library only, no network, no AI).
Written Dec 13, 2026 for the Thursday Dec 17, 2026 makeup day; the Court of Honor is Thursday Jan 14, 2027 (Connect, confirmed).

## 1. Goal

Choose a small number of makeup lessons ("groups") for one evening so the largest number of Woodland Trail boys (Foxes, Hawks, Mountain Lions) finish the lesson steps for a branch pin in time for the Court of Honor. Navigators and Adventurers are out of scope.

## 2. Inputs

Run it with two required files and a few optional switches:

    python3 makeup_planner.py progress.csv pins.csv [--plan import.csv] [--makeup-date 2026-12-17] [--groups 4] [--rotations 2]
                              [--mode repeat|distinct] [--max-missing N] [--planned "Branch:Step"] [--prefer "Branch:Step"]
                              [--coh-date YYYY-MM-DD] [--program-year 1|2] [--out output/makeup] [--no-sweep] [--quiet-checks]

| Input | What it is |
|---|---|
| `progress.csv` | One row per boy, branch and step, from the Connect grid view at each boy's current level. Columns: trailman, level, branch, step_number, step_name, completed (yes/no), completed_date (m/d/yy). Hit the Trail rows use step_number HTT1 and HTT2. Family Home Activities are not in the file and do not count. |
| `pins.csv` | One row per boy and branch: branch_pin_earned, earned date, purchased, awarded, awarded date, sylvan_star_earned, sylvan_star_awarded. |
| `--plan import.csv` (optional) | The troop's Dec to Mar meeting plan (e.g. `config/meeting-plan.csv`). Gives the Court of Honor date (row with meeting status "Court of Honor") and the lessons already scheduled. |
| `--groups` | Concurrent groups (stations, leaders). Default 4. |
| `--rotations` | Time slots in the evening. Default 2. Assumption: a 6:30 to 8:00 PM meeting is 90 minutes, which allows 2 rotations of about 40 minutes plus a 10-minute switch. |
| `--mode` | `repeat` (default): each group teaches ONE lesson and repeats it in every rotation, so there are G lessons to prepare and each boy attends up to R different ones. `distinct`: each group teaches a different lesson each rotation (G x R lessons). |
| `--max-missing` | A pin is "reachable" if it is missing at most this many meeting steps (default = rotations, because a boy can attend at most one lesson per rotation). |
| `--planned` / `--prefer` | Manually credit an already-scheduled lesson, or favour a lesson when options tie (for example the lesson already planned for makeup night). |

## 3. The pin rule

For every branch the pin needs core steps, elective steps and one Hit the Trail (HTT). Sylvan Star uses the same counts.

| Branch | Core listed (step 1..N) | Core needed | Electives needed |
|---|---|---|---|
| Heritage | 4 | 2 | 1 |
| Hobbies | 2 | 1 | 2 |
| Life Skills | 6 | 3 | 1 |
| Outdoor Skills | 6 | 3 | 1 |
| Science & Technology | 4 | 2 | 1 |
| Sports & Fitness | 4 | 2 | 1 |
| Values | 6 | 3 | 1 |

- Steps numbered 1..N are core; every higher numbered step is an elective (including generic "Elective 1/2" slots and the Hobbies year electives).
- Strict reading: a core step beyond the number needed does NOT count as an elective. (Check: with the lenient reading no unearned pin would qualify either, so the data cannot tell the two apart; strict is the safe choice.)
- HTT = either HTT1 or HTT2 for that branch. HTT is a per-branch outing, not a meeting step, so the planner never schedules it; it reports it separately.
- Year 1 and Year 2 labelled steps are interchangeable for the rule (either counts toward core or elective). The program year only breaks ties (see 5).

## 4. Per-pin calculation

For each boy and branch (a "pin") at his current level:

1. If branch_pin_earned is yes, skip it (already earned).
2. completed steps: core_done, elective_done, htt_done.
3. Planned coverage: lessons from the meeting plan dated after the makeup day and before the Court of Honor (Woodland Trail, status Meeting) are credited to every boy who has not done them. The plan row on the makeup day itself is treated as replaced by the makeup. Assumes full attendance; proposed lessons are flagged as proposed.
4. need_core = max(0, core_needed - core credited); need_elective = max(0, electives_needed - electives credited); need = need_core + need_elective.
5. Classification:
   - HTT only: need = 0 (every meeting step is done; only Hit the Trail is left).
   - Reachable: 1 <= need <= max-missing.
   - Too far: need > max-missing (the lessons for these are in the regular Jan to Mar plan, after the Court of Honor).
6. Steps a boy could still do: the incomplete core steps (if need_core > 0) and incomplete electives (if need_elective > 0).

## 5. Scoring and grouping algorithm

Candidate lessons: every (branch, step) that is incomplete for at least one reachable pin whose matching need (core or elective) is above zero.

A plan is a set of lessons. Evaluating a plan: each boy independently picks the best way to attend, one lesson per rotation and never the same lesson twice (brute force over at most (G+1)^R options). The boy's score is the tuple
(pins whose meeting steps all become complete, how many of those already have HTT, steps of progress made toward pins that do not complete). A plan's score sums these over boys, then breaks exact ties by preferring lessons that match the program year, then lower step numbers, minus a bonus for --prefer lessons.

Search: for each of the 12 best single lessons as a starting point, add lessons greedily until the groups are full, then hill-climb (try swapping any one lesson, or leaving a slot empty, for any candidate; keep any improvement; repeat until none). Keep the best plan over all starts. This is a heuristic, not a proof; on the Dec 13 data it matched an exhaustive search over the 30 strongest candidates for 2, 3 and 4 groups.

Because pins complete at different group counts, the output also lists pins unlocked for 1 to G+1 groups so leaders can see where extra groups stop helping.

Rotation assignment (repeat mode): each boy's lessons are placed in different rotations, balancing the group sizes.

"Equally good swaps": for each chosen lesson, other lessons in the same branch and type that give the same pin count; leaders can choose whichever is easiest to teach (for example any Sports elective, or any of several Values core steps).

## 6. Outputs

- Printed report: data checks, planned coverage counted, pin status counts, recommended groups (branch, step, boys, levels, pins completed, swaps), boys with nothing to finish, result, marginal value of extra groups, Hit the Trail blockers by branch, per-level summary, pins too far, and pins reachable but not covered.
- `<out>_plan.csv`: one row per boy per assigned lesson (group, rotation, branch, step, boy, level, whether the lesson completes the pin, whether the pin still needs HTT).
- `<out>_close_to_pin.csv`: one row per unearned pin: core/elective done and needed, HTT, what is missing after the plan, status (HTT only, covered by plan, reachable not covered, too far), the group, and the open steps.

"Pins unlocked" means all meeting steps done. A pin is only earned when HTT is also done, so the report also splits out how many unlocked pins already have HTT and how many are waiting on an outing.

## 7. Data checks (run on every load)

Row counts per boy and branch, the expected number of steps per branch, duplicate rows, unknown branches, dates that do not parse, a date without a completion, steps dated after today, the pin-earned flag against the rule computed from the steps, earned/purchased/awarded flags in order (awarded implies purchased implies earned), an earned date earlier than the step dates that satisfy the rule, awarded date before earned date, Sylvan Star earned without the branch pin.

## 8. Edge cases

- Only the current level's steps are captured, so a boy who has moved up a level shows the new level's steps only.
- Hobbies is the only branch with 2 core and 4 year-specific electives; any two electives count.
- A boy with need 2 in one branch needs both rotations for that branch; the optimiser weighs this against pins in other branches he could finish in one rotation.
- Attendance is assumed to be 100%; no group size limit is enforced (the report lists group sizes so leaders can split a large group into two tables).
- Pins that complete only because of a planned lesson depend on that lesson being held and recorded in Connect before the Court of Honor.
- Pin order lead time is not modelled; pins earned late may need to be awarded after the Court of Honor.
- Sylvan Star is out of scope (the grid shows one cumulative set of steps, so second-year steps cannot be told apart); the report only notes earned-but-not-awarded counts.
- Generic "Elective 1/2" slots count as electives when they carry a completion.
- Boys with an uppercase/lowercase quirk in the name (for example "snow, Parker") are matched exactly as exported.
- If the Court of Honor date is not in the plan and --coh-date is not given, no planned lesson is credited and the report says so.
