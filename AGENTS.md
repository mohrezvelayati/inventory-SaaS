# Instructions for AI coding agents

Read [`AI_PROJECT_HANDOFF.md`](AI_PROJECT_HANDOFF.md) completely before editing
this backend or its separate React frontend. Read [`README.md`](README.md) for
the short project overview. Current code and passing tests outrank old plans.

## Collaboration with the owner

- The owner communicates mainly in Persian and wants mentor-level explanations:
  explain what changes, why it is needed, what breaks without it, and the main
  trade-off a developer should understand.
- Prefer the simplest complete MVP solution. Do not introduce abstractions,
  apps, queues, infrastructure, or patterns without a demonstrated need.
- If the owner says they will implement the change, do not edit files. Give one
  coherent batch of instructions through the next safe commit boundary.
- If the owner explicitly asks the AI to implement, inspect first, make the
  smallest coherent change, and verify it fully.
- Tell the owner when a logical commit boundary is reached and give a clear
  commit message. Never use `git add .`; stage explicit files only.
- Do not push, deploy, delete meaningful files, or rewrite history without
  explicit authorization.

## Non-negotiable engineering rules

- One user belongs to one store in the MVP.
- Resolve tenancy with `get_current_membership()`; never select a membership
  with `.first()`.
- Scope every business queryset, object lookup, and relation input to the
  current store. Cross-store objects should normally appear as `404`.
- Put state-changing business rules in services. Use database constraints,
  `transaction.atomic()`, and row locks for race-sensitive behavior.
- Never update `ProductVariant.current_stock` outside
  `create_inventory_movement()`.
- Manual inventory endpoints may create `purchase` and `adjustment`, never
  `sale`; sale movements come only from checkout.
- Normal signup is the owner flow. Employees join through phone-bound,
  single-use, revocable, seven-day invitations. Invitations cannot create a
  manager and raw tokens must never be stored.
- Preserve completed sales as audit records. Delete only drafts; cancel a
  completed sale by restoring stock through adjustment movements.
- Backend authorization is authoritative. Frontend permission gates are UX,
  not security.

## How to change the project

1. Check `git status --short` in every repository in scope.
2. Inspect the relevant model, serializer, view, service, permission, API
   adapter, UI, migration, and existing tests.
3. State the behavior and invariants being preserved.
4. Add regression, permission, tenant-isolation, and concurrency coverage in
   proportion to the change.
5. Update OpenAPI-facing serializers, frontend types, README, and
   `AI_PROJECT_HANDOFF.md` when a public contract or product decision changes.
6. Run targeted checks while iterating, then the full verification suite.
7. Preserve unrelated user changes and report any remaining risk explicitly.

Backend verification:

```bash
venv/bin/python manage.py check
venv/bin/python manage.py makemigrations --check --dry-run
venv/bin/python manage.py test
venv/bin/python manage.py spectacular \
  --file /tmp/inventory-openapi.yaml --validate
```

Frontend verification (in the separate frontend repository):

```bash
npm test
npm run lint
npm run build
```
