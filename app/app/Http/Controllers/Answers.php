<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;
use Illuminate\Support\Str;

/**
 * /answers/{id}: one civic-AI agent answer and the evidence it rested on
 * (api routers/answers.py). The point of the page is that a reader can check an
 * answer: each City file it rested on is named by its SHA-256 and, once pinned,
 * downloadable byte for byte from the raw archive.
 *
 * Ask Databook's answers are PRIVATE until their asker publishes one (owner,
 * 2026-10-05). A signed-in reader's request goes AS THAT PERSON
 * (/ask/answers/{id}: their own answers, or public ones); everyone else gets the
 * public endpoint, where a private answer reads exactly like a missing one.
 */
class Answers extends Controller
{
    public function show(Request $request, $id)
    {
        if ($request->attributes->get('me')) {
            [$status, $rec] = DatabookAPI::adminReq('/ask/answers/' . (int) $id, 'get', null, 10);
            abort_if($status === 0 || $status >= 500, 503);
            abort_unless($status === 200, 404);
        } else {
            $rec = DatabookAPI::reqOCE('/provenance/answers/' . (int) $id);
        }
        abort_unless(is_array($rec) && isset($rec['id'], $rec['answer']), 404);
        $private = ($rec['visibility'] ?? 'public') === 'private';
        $view = view('answers.show', [
            'rec' => $rec,
            // The model writes Markdown. Raw HTML is escaped and unsafe links are
            // dropped: the text is model output, not ours.
            'answerHtml' => Str::markdown((string) $rec['answer'], [
                'html_input' => 'escape', 'allow_unsafe_links' => false,
            ]),
            'apiBase' => rtrim(config('services.databook_api.public_url', 'https://api.databook.nyc'), '/'),
            'pagetitle' => 'Answer #' . (int) $rec['id'],
            'private' => $private,
        ]);
        // A private answer is one person's: never stored by a browser or an edge cache.
        return $private ? response($view)->header('Cache-Control', 'private, no-store') : $view;
    }
}
