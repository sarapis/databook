<?php

namespace App\Http\Controllers;

use App\Custom\SiteShell;
use Illuminate\Http\Request;

/**
 * POST /my/layout (layout=classic|new): the account menu's "Back to the classic layout"
 * and "Use the new layout" (docs/SITE-SHELL-AND-CHAT-PLAN.md §5). A cookie for this
 * browser, for a year; SiteShell::on reads it. It only ever takes someone OUT of the
 * shell or back into it: who may use the shell is still SiteShell::eligible.
 */
class SiteLayout extends Controller
{
    public function choose(Request $request)
    {
        $layout = $request->input('layout');
        // classic | new (the shell, with the top menu). `top` was the top menu's opt-in while the
        // left menu was the default; since the left menu was retired (owner, 2026-11-13) it means new.
        abort_unless(in_array($layout, [SiteShell::CLASSIC, 'new', SiteShell::TOP], true), 422);
        // Back to the page the person was on, if it was ours; else the home page.
        $back = url()->previous();
        $to = str_starts_with($back, url('/')) ? $back : route('root');
        $cookie = $layout === SiteShell::CLASSIC
            ? cookie(SiteShell::COOKIE, SiteShell::CLASSIC, 60 * 24 * 365)
            : cookie()->forget(SiteShell::COOKIE);
        // the old opt-in cookie means nothing now: clear it whatever was chosen
        return redirect($to)->withCookie($cookie)->withCookie(cookie()->forget(SiteShell::NAV_COOKIE));
    }
}
