<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * Which Databook MCP tools Ask Databook may use, for ADMINS ONLY (#1617, owner 2026-12-05: "the
 * ability to control which MCPs are available to the Chat, but default to all of them being
 * available, documented for easy routing").
 *
 *   /admin/ask/tools                every MCP tool by group: its "Use when..." line, on or off (who,
 *                                   when, why), and its eval check (the newest run's questions that
 *                                   called it, right and failed), or "unmeasured"
 *   POST /admin/ask/tools/{tool}/off {why}   switch one off; the chat stops offering it within a few minutes
 *   POST /admin/ask/tools/{tool}/on          switch it back on
 *
 * Tools that write or name City employees are never offered and have no switch (the api refuses).
 * The api checks the admin grant again (routers/ask_tools.py, /restricted/, never edge-cached).
 */
class AskToolsAdmin extends Controller
{
    public const TOOL = '[a-z][a-z0-9_]{1,63}';
    private const HEADERS = ['Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex, nofollow'];

    public function index()
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        [$s, $b] = DatabookAPI::adminReq('/restricted/ask-tools', 'get', null, 20);
        $ok = $s === 200 && is_array($b) && is_array($b['groups'] ?? null);
        return response()->view('admin.ask-tools', [
            't' => $ok ? $b : null,
            'pagetitle' => 'Ask Databook tools | Admin',
        ])->withHeaders(self::HEADERS);
    }

    public function off(Request $request, string $tool)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        $why = trim((string) $request->textInput('why', ''));
        if (mb_strlen($why) < 3)
            return redirect(route('admin.ask-tools') . '#tool-' . $tool)->with('toolError', 'Say why you are switching ' . $tool . ' off.');
        [$s, $b] = DatabookAPI::adminReq('/restricted/ask-tools/' . $tool . '/off', 'post', ['why' => mb_substr($why, 0, 500)], 10);
        abort_if($s === 404, 404);
        return redirect(route('admin.ask-tools') . '#tool-' . $tool)->with($s === 200 ? 'toolOk' : 'toolError', match (true) {
            $s === 200 => $tool . ' is off. The chat stops offering it within a few minutes.',
            $s === 409 => $tool . ' is never offered to the chat; it has no switch.',
            default => 'Not switched off: the api could not do it just now.',
        });
    }

    public function on(string $tool)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        [$s] = DatabookAPI::adminReq('/restricted/ask-tools/' . $tool . '/on', 'post', null, 10);
        return redirect(route('admin.ask-tools') . '#tool-' . $tool)->with($s === 200 ? 'toolOk' : 'toolError',
            $s === 200 ? $tool . ' is on again. The chat offers it within a few minutes.' : 'Not switched on: the api could not do it just now.');
    }
}
