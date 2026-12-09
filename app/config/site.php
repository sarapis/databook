<?php

/*
 * The one site shell (docs/SITE-SHELL-AND-CHAT-PLAN.md §5, C1): who sees it.
 *   off        nobody (the default): every page keeps today's design
 *   admin      signed-in admins (the owner first)
 *   signed_in  everyone signed in
 * Signed-out readers never see it while it is on trial. A person can go back to the
 * classic layout from their account menu (App\Custom\SiteShell::COOKIE). An unknown
 * value counts as off.
 */
return [
    'shell' => env('SITE_SHELL', 'off'),
];
