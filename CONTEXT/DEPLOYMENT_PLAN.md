# Deployment of VS-02 and VS-03 — short plan

**Version:** v1, 2026-12-25
**Status:** PROPOSED. Nothing is deployed until the owner approves.
**Target:** https://ai-ceo-hq-chi.vercel.app, the Vercel project `ai-ceo-hq`
**Source:** `main` at `5ac5ff7`, and step 1's commit on top of it

## 1. What the site gains

| | Live now (`523210a`, October) | After the update |
|---|---|---|
| Risk, CEO inbox, briefs, decisions (VS-01) | yes | yes, unchanged |
| Pipeline Room and its panel (VS-02) | no, `404` | yes |
| Account 360 room and a customer's page (VS-03) | no, `404` | yes |

The War Room and the Copilot Desk stay locked. They belong to later slices.

**The database is not touched.** No migration was added since October. On 2026-12-25 the live database holds
the clean demo dataset, its one assessment date (2026-09-18) and no decision.

## 2. Proved before the plan was written

The deployment was rehearsed in the cloud container on 2026-12-25.

| Check | Result |
|---|---|
| Backend on a fresh Python 3.12, as Vercel runs it (D-F-17) | 11227 passed, 0 failed, 0 skipped |
| Vercel's own builder (CLI 69.10.0) on a clean export of `main` | Both halves build; first load 209.8 KB of 250 KB |
| The API's package | 231 MB of Vercel's 500 MB for Python; the exchange rates and pipeline rules are in it |
| Secrets in the export | None; no `.env` |
| The hosted smoke test on that package and the built site | 6 of 6 pass, two of them new |

## 3. Steps

1. **Commit two small changes and merge them to `main`:**
   - `frontend/tests/hosted/hosted.spec.ts` gains two read-only checks, for the pipeline and for a customer's
     account. Today it checks only what October's site had;
   - `vercel.json` leaves `SRS/` out of the API's package. It holds the requirements document, which the API
     does not use.
2. **Get access to Vercel** (§4).
3. **Build on Vercel without touching the live address:** a clean export of `main`, uploaded with
   `vercel deploy --prod --skip-domain`. If the build fails, the live site stays as it is.
4. **Switch the live address** to that build with `vercel promote`.
5. **Check the live site** with the smoke test's five read-only checks, and look at the office, the pipeline
   and Meridian Textiles' page. The sixth check records a decision, so it is not run on the live site.
6. **Record the result** in `FRONTEND_SPECIFICATION.md` §19 and tell the owner.

**If something is wrong after step 4:** `vercel rollback` returns the address to October's version within
seconds. The free plan can go back one version, and that is the one before. The database needs nothing.

## 4. Access, the one thing needed from the owner

The cloud session can reach the site but not Vercel's API, and holds no Vercel sign-in.

1. The owner creates a token at Vercel: Account Settings, Tokens. Scope: the team that owns `ai-ceo-hq`.
   Expiry: one day.
2. The session shows two cards. One creates a cloud environment for this repository only, which allows
   `api.vercel.com`. The other takes the token. The token is never typed into the chat, and the session
   never sees its value.
3. The owner deletes the token at Vercel when the update is done.

**The other way** is to run the deployment on the owner's Mac, where the Vercel CLI signed in for F5. That
needs no token, but the owner runs the commands.

## 5. Not in this plan

Login for the site, automatic deployment from GitHub, a reset of the demo database, and VS-04, which is
planned once this is done.
