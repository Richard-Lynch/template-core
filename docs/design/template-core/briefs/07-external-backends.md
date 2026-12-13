# 7. External backends

> **Owner decision (2026-12-08/09):** The owner overrode 7.1: v3 builds one hosted capability to prove the `provider` shape (b), not just a reserved slot. F4: that capability is storage, with the S3 API, MinIO as the dev stand-in, an adapter, a fake and a declared secret. Not "hosted backends are v4" as recommended below. See [entities.md §14](../entities.md).

## Question

How does the model represent a capability provided by a hosted service (email through Resend, storage through Vercel Blob or S3, payments through Stripe), and does any of it go into v3?

## Context

Every service today is a container in compose (entities.md §2.3). The `queue` capability already separates "what" (the capability) from "where" (the `postgres` backend on db, §2.4). sav uses two hosted backends. A hosted backend needs:
- a secret;
- an adapter;
- a fake for tests;
- optionally a local stand-in, such as Mailpit for email or MinIO for S3.

## Options

- **a. v3 reserves the shape and v4 builds it (recommended).** A capability's backend is declared with a `provider`:
  - `service`: a container in compose, as queue on postgres is;
  - or `hosted`: needs a secret, an adapter, a fake, and an optional local stand-in that is itself a dev service.

  v3 implements only `service` (queue). v4 adds `email`, `storage` and `payments` with hosted providers, alongside topic 5's environments and secrets.
- **b. v3 builds one hosted capability** (email: Resend plus a Mailpit stand-in) to prove the shape. That's real coverage of the model, but it pulls in secrets handling (#47) early.
- **c. Leave it out of v3 entirely.** Adding `provider` later would then rename the backend declaration in v4, which is a breaking change.

## Recommendation

**a.** It's one field in the declaration, so v4 doesn't need to be a major release. The real design depends on secrets and environments, which are v4.

## What it changes

- §2.4 gains `provider`.
- The scorecard gains: a hosted provider has a fake, and its secret is declared.
- The catalog lists `email`, `storage` and `payments` as planned (v4).
- No answers change in v3.

## Decide

1. **a** (reserve in v3, build in v4), b (build email in v3) or c (leave it out)?
2. Which hosted capability comes first in v4: email, storage or payments?
