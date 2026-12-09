<?php
// A stand-in for the FastAPI, served by `php -S` during Feature tests.
// It records every request it receives (method, path, headers, JSON body) to the
// file named by API_RECORDER_LOG, and answers 200 {} — so a test can assert what
// the app SENT, which is the half of a proxy nothing else can observe.
// Tests\Concerns\StartsStubApi asks this before using the stub: its own nonce proves the
// answering server is this test's, not a process left on the port. Never logged.
if (parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) === '/__stub_nonce') {
    echo (string) getenv('API_RECORDER_NONCE');
    return;
}
$log = getenv('API_RECORDER_LOG');
$entry = [
    'method' => $_SERVER['REQUEST_METHOD'],
    'uri'    => $_SERVER['REQUEST_URI'],
    'auth'   => $_SERVER['HTTP_AUTHORIZATION'] ?? null,
    // The signed-in person's token (DatabookAPI::userToken), null when absent.
    'user'   => $_SERVER['HTTP_X_DATABOOK_USER'] ?? null,
    // An admin viewing as someone (App\Identity\ViewAs): the viewed person's id, null when absent.
    'view_as' => $_SERVER['HTTP_X_DATABOOK_VIEW_AS'] ?? null,
    'body'   => json_decode(file_get_contents('php://input'), true),
    // The body as sent: decoding it to an array erases {} vs [] (a follow's empty params, 2026-11-09).
    'raw'    => file_get_contents('php://input'),
];
file_put_contents($log, json_encode($entry) . "\n", FILE_APPEND | LOCK_EX);
// Optional delay, to stand in for an api that is busy (e.g. warming after a
// restart); recorded first, so a test sees the request even if it gave up.
if ($delay = (int) getenv('API_RECORDER_DELAY_MS'))
    usleep($delay * 1000);
header('Content-Type: application/json');
// Optional status (e.g. 403, to render the app's refusal page); default 200.
http_response_code((int) (getenv('API_RECORDER_STATUS') ?: 200));
// Optional canned answer (a JSON file), for tests that need the page to render
// real data; otherwise {}.
$canned = getenv('API_RECORDER_BODY');
// Optional answers by path (a JSON file: {"/path/prefix": <answer>, ...}), for a
// page that makes more than one call; the longest matching prefix wins. An answer
// of the form {"__status": 404, "__body": {...}} also sets that route's status.
$routes = getenv('API_RECORDER_ROUTES');
if ($routes && is_readable($routes)) {
    $path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
    $best = null;
    foreach (json_decode(file_get_contents($routes), true) ?: [] as $prefix => $answer)
        if (str_starts_with($path, $prefix) && ($best === null || strlen($prefix) > strlen($best[0])))
            $best = [$prefix, $answer];
    if ($best !== null) {
        $answer = $best[1];
        if (is_array($answer) && isset($answer['__status'])) {
            http_response_code((int) $answer['__status']);
            $answer = $answer['__body'] ?? new stdClass();
        }
        echo json_encode($answer);
        return;
    }
}
echo $canned && is_readable($canned) ? file_get_contents($canned) : '{}';
