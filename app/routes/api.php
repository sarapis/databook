<?php
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Route;
use App\Custom\NewsletterAPI;

/*
|--------------------------------------------------------------------------
| API Routes
|--------------------------------------------------------------------------
|
| Here is where you can register API routes for your application. These
| routes are loaded by the RouteServiceProvider within a group which
| is assigned the "api" middleware group. Enjoy building your API!
|
*/

/*
Route::middleware('auth:api')->get('/user', function (Request $request) {
    return $request->user();
});
*/

// ⚠ POST only, the address in the BODY: as a GET query string it was written to
// every access log on the way (nginx, Cloudflare). Tests\Feature\NewsletterTest.
Route::post('/newsletter_subscription', function (Request $request) {
	// post(): the BODY only. input()/only() merge in the query string.
	return NewsletterAPI::subscribe(['email' => (string) $request->post('email', ''), 'ip' => (string) $request->ip(),
		'page' => (string) parse_url((string) $request->headers->get('referer'), PHP_URL_PATH),
		// Cloudflare Turnstile's token (review 2026-11-14 L14): checked by the api before the caps.
		'turnstile' => (string) $request->post('cf-turnstile-response', '')]);
});
