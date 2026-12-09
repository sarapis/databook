<?php

/*
 * Ask Databook (docs/ASK-DATABOOK-PLAN.md). OFF until the chat service runs:
 * with it off, /chat and /chat/ticket 404 and no launcher renders anywhere. Who may
 * actually ask is the api's `ai` grant (docs/ACCESS-MODEL-PLAN.md), not this switch.
 */
return [
    'enabled' => (bool) env('ASK_ENABLED', false),
    // The project sites' public assistant (owner, 2026-10-28): the corner chat, open to everyone.
    // The SAME ASK_PUBLIC the api reads (routers/ask.py public_on): off, and no box renders.
    'public' => strtolower(trim((string) env('ASK_PUBLIC', 'off'))) === 'on',
    // AI helpers (docs/AI-HELPERS-PLAN.md): the SAME switches the api reads (modules/helpers.py).
    // HELPERS=on: signed-in people may use them; HELPERS_PUBLIC=on as well: signed-out readers too.
    // Off, the box still searches titles by the work, with no model (H0).
    'helpers' => strtolower(trim((string) env('HELPERS', 'off'))) === 'on',
    'helpers_public' => strtolower(trim((string) env('HELPERS', 'off'))) === 'on'
        && strtolower(trim((string) env('HELPERS_PUBLIC', 'off'))) === 'on',
];
