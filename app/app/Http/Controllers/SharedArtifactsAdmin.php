<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\SharedPage;
use Illuminate\Http\Request;

/**
 * Admins: every artifact shared by link, and taking one down (design study 2026-11-21, C2).
 *
 *   /admin/shared-artifacts            the list: shared or taken down, newest first
 *   /admin/shared-artifacts/{id}       one, as its viewers see it, with Take down
 *   POST …/{id}/stop                   its link and embeds stop; its owner keeps it (review 2026-11-22 U13)
 *   POST …/{id}/takedown {reason}      dead for its viewers AND its owner, for good
 *
 * The api checks the admin grant again (routers/artifact_share.py _admin); the routes carry
 * workspace:admin. A report about a shared page names its artifact (`artifact/<id>`) in the
 * page-reports queue, so a reviewer finds it here by that id. Nothing here is cached.
 */
class SharedArtifactsAdmin extends Controller
{
    public function index()
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        [$s, $b] = DatabookAPI::adminReq('/ask/shared/admin', 'get', null, 10);
        return response()->view('admin.shared-artifacts', [
            'artifacts' => $s === 200 && is_array($b['artifacts'] ?? null) ? array_values(array_filter($b['artifacts'], 'is_array')) : null,
            'pagetitle' => 'Shared artifacts | Admin',
        ])->withHeaders(['Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex, nofollow']);
    }

    public function show(string $id)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        [$s, $b] = DatabookAPI::adminReq('/ask/shared/admin/' . $id, 'get', null, 10);
        abort_if($s === 404, 404);
        $page = $s === 200 ? SharedPage::fromApi($b['page'] ?? null) : null;
        abort_unless($page, 503);
        $down = is_string($b['taken_down_at'] ?? null);
        return SharedPage::respond(view('shared.artifact', [
            'page' => $page,
            'bar' => $down ? 'Admin view: taken down. Its link and its owner\'s copy are gone.'
                : 'Admin view of a shared artifact (' . (($b['share'] ?? '') === 'public' ? 'anyone with the link' : 'signed-in users with the link') . ').',
            'adminForm' => ['id' => $id, 'down' => $down, 'reason' => $b['taken_down_reason'] ?? null],
            'pagetitle' => 'Admin: ' . $page['title'],
        ]));
    }

    public function stop(string $id)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        [$s] = DatabookAPI::adminReq('/ask/shared/admin/' . $id . '/stop', 'post', null, 10);
        abort_if($s === 404, 404);
        return redirect()->route('admin.shared-artifacts')->with($s === 200 ? 'takedownOk' : 'takedownError',
            $s === 200 ? 'Its link stopped. Its owner still has it, as private, and may share it again.'
                : 'Not stopped: the api could not do it just now.');
    }

    public function takedown(Request $request, string $id)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        $reason = trim((string) $request->textInput('reason', ''));
        if (mb_strlen($reason) < 3)
            return redirect()->route('admin.shared-artifacts.show', ['id' => $id])->with('takedownError', 'Give a reason.');
        [$s, $b] = DatabookAPI::adminReq('/ask/shared/admin/' . $id . '/takedown', 'post', ['reason' => mb_substr($reason, 0, 500)], 10);
        abort_if($s === 404, 404);
        return redirect()->route('admin.shared-artifacts')->with($s === 200 ? 'takedownOk' : 'takedownError',
            $s === 200 ? 'Taken down.' : 'Not taken down: the api could not do it just now.');
    }
}
