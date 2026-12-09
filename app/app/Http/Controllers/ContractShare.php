<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * POST /procurement/contract/{id}/share: "Share more information about this contract"
 * (owner, 2026-10-21). Anyone, signed out. The api checks everything that matters
 * (routers/page_reports.py): the Turnstile token (siteverify, failing closed with no
 * secret), the rate limits per network and per email, the message and the address. This
 * forwards the form, the widget's token and the sender's address (nginx's real client IP,
 * which the api hashes and never stores), then returns to the contract page.
 *
 * ⚠ Flash holds strings only (L13). The sender's own message and email go back into the
 * form on a refusal (withInput), in their own session; nothing here logs either.
 */
class ContractShare extends Controller
{
    public function store(Request $request, $id)
    {
        $back = redirect()->to(route('procurement.contract', ['id' => $id]) . '#share');
        $message = $request->textInput('message', '');
        $email = $request->textInput('email', '');
        // The api refuses these too; refusing here first spares it the obviously empty form.
        if (trim($message) === '' || trim($email) === '')
            return $back->withInput($request->only(['message', 'email']))
                ->with('share_error', 'Please write a message and give your email address.');
        if (mb_strlen($message) > 8000 || strlen($email) > 508)
            return $back->with('share_error', 'That message is too long.');
        [$status, $body] = DatabookAPI::adminReq('/contract-messages/' . rawurlencode((string) $id), 'post', [
            'message' => $message,
            'email' => $email,
            'ip' => (string) $request->ip(),
            'turnstile' => $request->textInput('cf-turnstile-response', '') ?: null,
        ], 15);
        if ($status === 200 && ($body['ok'] ?? false) === true)
            return $back->with('share_ok', 'Thank you. Your message was sent to the Databook team.');
        return $back->withInput($request->only(['message', 'email']))
            ->with('share_error', self::detail($body, $status));
    }

    /** The api's own refusal (it carries a `code`), else an honest "unavailable": a failed
     *  machine-key check or an unreachable api is never shown to the sender as-is. */
    private static function detail($body, int $status): string
    {
        if (is_array($body) && is_string($body['code'] ?? null) && is_string($body['detail'] ?? null) && $body['detail'] !== '')
            return $body['detail'];
        return 'This form is temporarily unavailable. Please try again later.';
    }
}
