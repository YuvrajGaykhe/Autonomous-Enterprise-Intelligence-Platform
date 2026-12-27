# Simple briefs and the six review steps: the plan

Approved by the owner on 27 December 2026 ("Accept all eight"). It covers two things that are built
together and released together:

1. A person who runs a company, and is not technical, can open the system and understand at once what
   needs their decision, why, and what they agree to.
2. The improvements found by the project review of 27 December 2026, in its six steps.

## Why

The brief for Meridian Textiles has about 1,500 words, 179 codes and nobody's name. What it recommends
stands about five screens down. The reasoning is sound, but only a developer can read it.

## What the research says

| Way to explain | What it is good for | Used here as |
|---|---|---|
| Short story in plain words | People who are not experts understand and trust it more than charts alone | Headline, summary, steps |
| Share of each fact (the idea behind SHAP) | Shows at a glance what matters most | Bars: how much each problem counts |
| "What would have to change" | Shows what one can do about it. The evidence is mixed | One or two sentences |
| Short answer first, detail on request | Keeps the first screen readable | "Show the proof" |

SHAP itself explains models that learned from data. Here the result comes from fixed rules, so the
shares are worked out exactly from the rules and are not an estimate.

## The owner's eight decisions

| | Question | Decision |
|---|---|---|
| Q1 | How does a brief explain itself? | Story, bars and "what would change this" on one page |
| Q2 | Who writes the sentences? | Fixed sentences filled with real facts. No language model for now |
| Q3 | Plain words everywhere? | Yes, on every screen. Codes stay behind "Show the proof" |
| Q4 | What comes first? | The morning list, on top of the office |
| Q5 | Does one undecided customer stop the check of all 50? | No. The others are finished, and that customer stands first. This replaces the decision of 25 December 2026 |
| Q6 | Where is a deal decided? | Only in the War Room. The brief shows what the teams want and links to it |
| Q7 | May protected tests change? | Yes: no check is weakened, every change is listed below, a second reviewer checks them |
| Q8 | One release or several? | One, after the owner has tried it |

## The words

| Before | Now |
|---|---|
| CRITICAL, ELEVATED, WATCH, NONE | Act now, Act soon, Keep an eye on, All good |
| Risk brief | Case |
| Support ticket, high, medium | Problem, urgent, normal |
| SLA breach | Overdue |
| PENDING | Waiting for you |
| Approve, reject | Yes, do this / No, do not |
| Run assessment | Check all customers |
| as_of | Date |
| Recorded dissent | Who saw it differently |
| FINANCE_AGENT and the other agents | Finance, Sales, Support, ... |

The interface for other programs keeps its codes. Only what a person reads changes.

## How it is built

- **A brief carries its story.** The decision payload gets version 2 with one new part, `story`: level,
  headline, steps, problems, weights, what would change it, notes. It is stored and hashed with the
  rest, so a decision covers exactly the words that were read. Everything of version 1 stays as proof.
- **A War Room situation carries its story** in the same way, with reasons taken from that customer's
  own records. It still holds no amount of money.
- **How much each problem counts** is the exact average contribution of each problem to the level,
  over every order in which the problems could have arrived. When there are too many problems to do
  that exactly, no bars are shown.
- **The steps of a brief never include a deal.** What the teams want for a deal is shown, and it is
  decided in the War Room.

## The six steps

| Step | Content |
|---|---|
| 1 | Five small fixes: a false sentence, the office lock-out, the date field, the War Room's name, the check of the live site |
| 2 | Safer publishing: automatic checks, fixed library versions, honest health answer, limits, cleaning the demo |
| 3 | One place for decisions: the morning list, one decision form, earlier decisions |
| 4 | Every sentence true for every customer |
| 5 | Ready for real data: one bad record costs one record, and is named |
| 6 | Tidy up: front page of the README, unused code, one table of boundaries |

Not part of this plan: a login, a language model, VS-05, and the review's nine points marked "leave
for now".

## Order of work

1. The parts that do not touch each other, at the same time: reading data, links and contracts, risk
   rules, briefs, the interface, tools, and the shared part of the screens.
2. The screens: morning list, case, War Room, all other pages.
3. Documents, recorded answers, pictures and the complete check.
4. The owner tries it. Only then `main` and the live site, with the owner's approval.

Every part is reviewed by somebody other than its builder.

## Changes to protected tests

Filled in when the parts are merged.

## Status

| Part | State |
|---|---|
| Plan | Approved 27 December 2026 |
| Building | In progress |
| Release | Not started |
