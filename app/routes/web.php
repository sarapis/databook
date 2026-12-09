<?php
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\Http;
use Illuminate\Http\Request;
use App\Http\Controllers\Organizations;
use App\Http\Controllers\Districts;
use App\Http\Controllers\Buildings;
use App\Http\Controllers\Projects;
use App\Http\Controllers\Titles;
use App\Http\Controllers\Notices;
use App\Http\Controllers\Auctions;
use App\Http\Controllers\People;
use App\Http\Controllers\ProcurementController;
use App\Http\Controllers\FinancesController;
use App\Http\Controllers\NychaController;
use App\Custom\DatabookAPI;
use App\Custom\DistDatasets;

// Local API proxy for bypassing CORS in development
Route::get('/api/{path}', function ($path) {
    if (env('APP_ENV') === 'local') {
        $url = env('FAPI_ENTRY') . "/{$path}?" . http_build_query(request()->query());
        $apiKey = env('FAPI_KEY');
        
        $ch = curl_init();
        curl_setopt($ch, CURLOPT_URL, $url);
        curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
        curl_setopt($ch, CURLOPT_HTTPHEADER, [
            "Authorization: Bearer {$apiKey}"
        ]);
        
        $response = curl_exec($ch);
        $httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);

        if ($httpCode >= 200 && $httpCode < 300) {
            return response($response)->header('Content-Type', 'application/json');
        }
    }
    return abort(404);
})->where('path', '.*')->name('apiProxy');

Route::get('/', [Organizations::class, 'root'])->name('root');
Route::get('/new-home', [Organizations::class, 'root'])->name('newHome');

// Sign-in through accounts.databook.nyc (docs/VOLUNTEER-ANNOTATION-PLAN.md §4.1).
// Every one 404s unless IDENTITY_ENABLED (config/identity.php).
Route::get('/sign-in', [\App\Http\Controllers\Identity::class, 'signIn'])->name('identity.signin');
Route::get('/sign-up', [\App\Http\Controllers\Identity::class, 'signUp'])->name('identity.signup');
Route::get('/auth/callback', [\App\Http\Controllers\Identity::class, 'callback'])->name('identity.callback');
Route::post('/sign-out', [\App\Http\Controllers\Identity::class, 'signOut'])->name('identity.signout');
Route::get('/signed-out', [\App\Http\Controllers\Identity::class, 'signedOut'])->name('identity.signedout');
Route::post('/auth/backchannel-logout', [\App\Http\Controllers\Identity::class, 'backchannelLogout'])
    ->name('identity.backchannel');
// The signed-in landing: open tasks and the person's own record (MyDashboard).
Route::get('/my', [\App\Http\Controllers\MyDashboard::class, 'show'])->name('my.dashboard');
// FOLLOWING-PLAN §6a (owner, 2026-11-08): the volunteer question, Your place, every update, every follow.
Route::post('/my/volunteer-interest', [\App\Http\Controllers\MyDashboard::class, 'volunteerInterest'])->name('my.volunteer.interest')->middleware('workspace:person');
// Places (WORKSPACE-PLAN §3, owner 2026-12-01): several saved addresses, one Home, each the profile of
// that place with its recommended follows (MyPlaces; private, like /my). Where I Live's /my/place 301s here.
Route::get('/my/place', fn () => redirect('/my/places', 301))->name('my.place.show');
Route::middleware('workspace:person')->group(function () {
    Route::get('/my/places', [\App\Http\Controllers\MyPlaces::class, 'index'])->name('my.places');
    Route::post('/my/places', [\App\Http\Controllers\MyPlaces::class, 'store'])->name('my.places.store');
    Route::get('/my/places/{place}', [\App\Http\Controllers\MyPlaces::class, 'show'])->whereNumber('place')->name('my.places.show');
    Route::post('/my/places/{place}', [\App\Http\Controllers\MyPlaces::class, 'update'])->whereNumber('place')->name('my.places.update');
    Route::post('/my/places/{place}/follow', [\App\Http\Controllers\MyPlaces::class, 'follow'])->whereNumber('place')->name('my.places.follow');
});
// Where I work, the Work tab's staff part (docs/WHERE-I-WORK-PLAN.md; WORKSPACE-PLAN §4).
// The optional step after sign-up (WORKSPACE-PLAN §7): the Work situation, then an optional address.
Route::get('/my/welcome', [\App\Http\Controllers\MyWelcome::class, 'show'])->name('my.welcome')->middleware('workspace:person');
Route::post('/my/welcome', [\App\Http\Controllers\MyWelcome::class, 'save'])->name('my.welcome.save')->middleware('workspace:person');
Route::get('/my/work', [\App\Http\Controllers\MyWork::class, 'show'])->name('my.work')->middleware('workspace:person');
Route::post('/my/work', [\App\Http\Controllers\MyWork::class, 'save'])->name('my.work.save')->middleware('workspace:person');
Route::post('/my/work/find', [\App\Http\Controllers\MyWork::class, 'find'])->name('my.work.find')->middleware('workspace:person');
Route::post('/my/work/forget', [\App\Http\Controllers\MyWork::class, 'forget'])->name('my.work.forget')->middleware('workspace:person');
Route::post('/my/work/situation', [\App\Http\Controllers\MyWork::class, 'situation'])->name('my.work.situation')->middleware('workspace:person');
Route::post('/my/work/titles', [\App\Http\Controllers\MyWork::class, 'addTitle'])->name('my.work.titles')->middleware('workspace:person');
Route::post('/my/work/titles/remove', [\App\Http\Controllers\MyWork::class, 'removeTitle'])->name('my.work.titles.remove')->middleware('workspace:person');
Route::post('/my/work/vendor/find', [\App\Http\Controllers\MyWork::class, 'vendorFind'])->name('my.work.vendor.find')->middleware('workspace:person');
Route::post('/my/work/vendor', [\App\Http\Controllers\MyWork::class, 'vendorSave'])->name('my.work.vendor')->middleware('workspace:person');
Route::post('/my/work/vendor/forget', [\App\Http\Controllers\MyWork::class, 'vendorForget'])->name('my.work.vendor.forget')->middleware('workspace:person');
Route::post('/my/work/records/find', [\App\Http\Controllers\MyWork::class, 'recordsFind'])->name('my.work.records.find')->middleware('workspace:person');
Route::post('/my/work/records', [\App\Http\Controllers\MyWork::class, 'recordsSave'])->name('my.work.records')->middleware('workspace:person');
Route::post('/my/work/records/forget', [\App\Http\Controllers\MyWork::class, 'recordsForget'])->name('my.work.records.forget')->middleware('workspace:person');
// About Me: the person's own details, all private (MyAbout; docs/WORKSPACE-PLAN.md §6).
Route::get('/my/about', [\App\Http\Controllers\MyAbout::class, 'show'])->name('my.about')->middleware('workspace:person');
Route::post('/my/about', [\App\Http\Controllers\MyAbout::class, 'save'])->name('my.about.save')->middleware('workspace:person');
// The Feed's map page (it was /my/updates/map). /my/updates itself is the Feed since 2026-12-03 (owner): both 301.
Route::get('/my/map', [\App\Http\Controllers\MyDashboard::class, 'map'])->name('my.map')->middleware('workspace:person');
Route::get('/my/updates', [\App\Http\Controllers\MyDashboard::class, 'updatesMoved']);
Route::get('/my/updates/map', [\App\Http\Controllers\MyDashboard::class, 'updatesMapMoved']);
Route::get('/my/following', [\App\Http\Controllers\MyFollowing::class, 'following'])->name('my.following')->middleware('workspace:person');
Route::get('/my/account', [\App\Http\Controllers\Identity::class, 'account'])->name('identity.account');
// Download your data (owner, 2026-12-04): one JSON file, the person's own (api/routers/my_data.py).
Route::get('/my/account/data', [\App\Http\Controllers\Identity::class, 'downloadData'])->name('identity.data');
// The site shell's trial: step back to the classic layout, or into the new one (App\Custom\SiteShell).
Route::post('/my/layout', [\App\Http\Controllers\SiteLayout::class, 'choose'])->name('site-layout');
// Delete your account (owner, 2026-12-04; App\Identity\AccountDeletion).
Route::post('/my/account/delete', [\App\Http\Controllers\Identity::class, 'deleteAccount'])->name('identity.delete');
Route::post('/my/account/disconnect', [\App\Http\Controllers\Identity::class, 'disconnect'])->name('identity.disconnect');
Route::post('/my/account/credit', [\App\Http\Controllers\Identity::class, 'credit'])->name('identity.credit');
Route::post('/my/account/sign-in-links/{id}/revoke', [\App\Http\Controllers\Identity::class, 'revokeAnswerLink'])
    ->whereNumber('id')->name('identity.answer-link.revoke');
Route::post('/my/account/ask/forget', [\App\Http\Controllers\Ask::class, 'forgetMine'])->name('ask.forget');
Route::post('/my/account/ask/view', [\App\Http\Controllers\Ask::class, 'setView'])->name('ask.view');
// Volunteer contributions (docs/VOLUNTEER-ANNOTATION-PLAN.md §5): any approved
// person (RequireWorkspaceRole::holds); the api checks everything again itself.
// Everything a person sent, reports of a problem included: any signed-in person (owner, 2026-10-30).
Route::get('/my/contributions', [\App\Http\Controllers\Contribute::class, 'mine'])->name('my.contributions')->middleware('workspace:person');
// My feedback (docs/ASK-FEEDBACK-PLAN.md F2): the person's ratings, what came of each, and Withdraw.
Route::get('/my/feedback', [\App\Http\Controllers\AskFeedback::class, 'mine'])->name('my.feedback')->middleware('workspace:person');
Route::post('/my/feedback/{id}/withdraw', [\App\Http\Controllers\AskFeedback::class, 'withdraw'])
    ->whereNumber('id')->name('my.feedback.withdraw')->middleware('workspace:person');
// Every question someone suggested this person answer, by email (owner, 2026-11-16): any signed-in person.
// Tasks (docs/TASKS-PLAN.md §3; owner, 2026-12-03): the person's work, one page. My Questions is its
// "Questions referred to you"; the old address keeps its name, for the emails already sent and AnswerLink.
Route::get('/my/tasks', [\App\Http\Controllers\MyTasks::class, 'show'])->name('my.tasks')->middleware('workspace:person');
Route::get('/my/questions', fn () => redirect(\App\Custom\WorkspaceMoves::questions(), 301))->name('my.questions');
// Every email Databook sends a person, each with its switch (docs/CONTRIBUTION-LOOP-PLAN.md §5.5): any signed-in person.
Route::get('/my/notifications', [\App\Http\Controllers\Notifications::class, 'show'])->name('my.notifications')->middleware('workspace:person');
Route::post('/my/notifications', [\App\Http\Controllers\Notifications::class, 'save'])->name('my.notifications.save')->middleware('workspace:person');
Route::post('/my/notifications/reminders', [\App\Http\Controllers\Notifications::class, 'reminders'])->name('my.notifications.reminders')->middleware('workspace:person');
Route::post('/my/following', [\App\Http\Controllers\Notifications::class, 'following'])->name('my.following.save')->middleware('workspace:person');
// The contribution-notice email's signed "stop all" link: no sign-in, the link is the authority (App\Custom\NoticeLinks).
Route::get('/notifications/stop/{person}/{sig}', [\App\Http\Controllers\Notifications::class, 'stopForm'])
    ->whereNumber('person')->where('sig', '[0-9a-f]{64}')->name('notifications.stop');
Route::post('/notifications/stop/{person}/{sig}', [\App\Http\Controllers\Notifications::class, 'stop'])
    ->whereNumber('person')->where('sig', '[0-9a-f]{64}')->name('notifications.stop.post');
// "Report a problem with this page" (owner, 2026-10-30): any signed-in person; the api
// (routers/page_reports.py) checks the rest. A POST: never edge-cached.
Route::post('/report-a-problem', [\App\Http\Controllers\PageReport::class, 'store'])->name('page-report.store')->middleware('workspace:person');
Route::get('/my/reports', [\App\Http\Controllers\PageReport::class, 'mine'])->name('my.reports');   // 301 to My contributions
// Your own AI tool: how to use the public MCP from your own client, and personal MCP
// keys (any signed-in person reads it, 404 with identity off like /my; approved people
// hold keys; AiTools).
Route::get('/my/ai-tools', [\App\Http\Controllers\AiTools::class, 'show'])->name('my.ai-tools');
// A project site's connector (decision 47): the OAuth approval page. No middleware, like
// /my/ai-tools: the controller 404s while identity is off and signs a visitor in first.
Route::get('/connect/authorize', [\App\Http\Controllers\SiteConnect::class, 'show'])->name('connect.authorize');
Route::post('/connect/authorize', [\App\Http\Controllers\SiteConnect::class, 'decide'])->name('connect.authorize.decide');
Route::post('/my/ai-tools/connections/{id}/disconnect', [\App\Http\Controllers\AiTools::class, 'disconnect'])
    ->where('id', '[0-9]{1,18}')->name('my.ai-tools.disconnect')->middleware('workspace:person');
// The central pages of the Workspace menu's sections (owner, 2026-10-08): a card per
// page in the section, gated like the pages they list (WorkspaceHub, WorkspaceNav).
Route::get('/my/projects', fn () => redirect(\App\Custom\WorkspaceMoves::projects(), 301));
// Managing a project's SITE (docs/PROJECT-SITES-PLAN.md decisions 37-40, step 3): Manage site,
// apart from the project's tasks (its Your work, /my/projects/{project}; docs/ONE-MENU-PLAN.md §3). Signed in here; the api decides who is an editor (admin,
// or a reviewer scoped project:<slug>) and 403s everyone else. Specific paths come
// before `{tab}`. A document's slug may hold a slash (decisions/...), so it travels in
// the query string or the form, never the path.
Route::middleware('workspace:person')->prefix('/my/projects/{project}/site')->where(['project' => '[a-z0-9\-]+'])
    ->group(function () {
        $c = \App\Http\Controllers\ProjectSiteAdmin::class;
        Route::get('documents/new', [$c, 'newDocument'])->name('my.project.site.document.new');
        Route::get('documents/edit', [$c, 'editDocument'])->name('my.project.site.document');
        Route::post('documents', [$c, 'createDocument'])->name('my.project.site.document.create');
        Route::post('documents/save', [$c, 'saveDocument'])->name('my.project.site.document.save');
        Route::post('preview', [$c, 'preview'])->name('my.project.site.preview');
        Route::get('questions/new', [$c, 'newQuestion'])->name('my.project.site.question.new');
        Route::post('questions', [$c, 'createQuestion'])->name('my.project.site.question.create');
        Route::get('questions/{slug}', [$c, 'editQuestion'])->where('slug', '[a-z0-9][a-z0-9\-]*')->name('my.project.site.question');
        Route::post('questions/{slug}', [$c, 'saveQuestion'])->where('slug', '[a-z0-9][a-z0-9\-]*')->name('my.project.site.question.save');
        Route::post('addressees', [$c, 'saveAddressees'])->name('my.project.site.addressees');
        // Public or private (phase 5): the api allows admins only.
        Route::post('read', [$c, 'setRead'])->name('my.project.site.read');
        // Tasks on or off (docs/SITE-TASKS-PLAN.md): the project's managers.
        Route::post('tasks', [$c, 'setTasks'])->name('my.project.site.tasks');
        // A suggestion waiting on a manager (a City address, QUESTIONS-ANSWER-FLOW-PLAN C4), or held: approve or revoke.
        // A held reply to a suggestion email (§10.3–10.4): approve (posted under its sender) or decline.
        Route::post('replies/{id}/{action}', [$c, 'decideReply'])->where(['id' => '[1-9][0-9]{0,17}', 'action' => 'approve|decline'])
            ->name('my.project.site.reply');
        Route::post('recommendations/{id}/{action}', [$c, 'decideRecommendation'])->where(['id' => '[1-9][0-9]{0,17}', 'action' => 'approve|revoke'])
            ->name('my.project.site.recommendation');
        Route::post('addressees/{key}/invite', [$c, 'inviteAddressee'])->where('key', '[a-z0-9][a-z0-9\-]*')->name('my.project.site.addressee.invite');
        Route::post('figures', [$c, 'saveFigures'])->name('my.project.site.figures');
        // The menu (the old Pages tab): its pages, a standalone page's upload, its topics.
        Route::post('menu/upload', [$c, 'uploadPage'])->name('my.project.site.page.upload');
        // A saved chat artifact as a page (design study 2026-11-21, D2), or a newer copy of one (D3).
        Route::post('menu/artifact', [$c, 'addArtifactPage'])->name('my.project.site.page.artifact');
        // Preview links of the site's drafts (design study 2026-11-21, D4).
        Route::post('previews', [$c, 'createPreview'])->name('my.project.site.previews');
        // Publish what is waiting, for a site that reviews before publishing (D5).
        Route::post('publish', [$c, 'publish'])->name('my.project.site.publish');
        Route::post('previews/{id}/revoke', [$c, 'revokePreview'])->where('id', '[1-9][0-9]{0,17}')->name('my.project.site.preview.revoke');
        Route::post('menu/topics', [$c, 'saveTopics'])->name('my.project.site.topics');
        Route::post('menu/{slug}', [$c, 'savePage'])->where('slug', '[a-z0-9][a-z0-9\-]*')->name('my.project.site.page.save');
        // Settings (docs/MANAGE-SITE-REDESIGN-PLAN.md): a Project admin's General, Questions,
        // Data figures and Advanced. Figures was a tab of its own: its address 301s there.
        Route::get('settings', [$c, 'settings'])->name('my.project.site.settings');
        Route::post('settings', [$c, 'saveSettings'])->name('my.project.site.settings.save');
        Route::post('settings/updates', [$c, 'saveUpdates'])->name('my.project.site.settings.updates');
        Route::post('settings/export', [$c, 'setExport'])->name('my.project.site.settings.export');
        Route::get('subscribers.csv', [$c, 'exportSubscribers'])->name('my.project.site.subscribers');
        Route::get('figures', fn (string $project) => redirect(route('my.project.site.settings', ['project' => $project]) . '#figures', 301));
        Route::get('history', [$c, 'history'])->name('my.project.site.history');
        Route::post('history/{id}/restore', [$c, 'restore'])->where('id', '[0-9]{1,18}')->name('my.project.site.restore');
        // Manage site's own address (docs/ONE-MENU-PLAN.md §3): its Dashboard (MANAGE-SITE-REDESIGN-PLAN).
        Route::get('', [$c, 'home'])->name('my.project.site.home');
        // The old tabs (docs/MANAGE-SITE-REDESIGN-PLAN.md step 2): Documents is Pages now; About and
        // Get involved are pages in it. (The old Pages tab is Menu; its address is Pages now.)
        Route::get('documents', fn (string $project) => redirect()->route('my.project.site', ['project' => $project, 'tab' => 'pages'], 301));
        Route::get('about', fn (string $project) => redirect()->route('my.project.site.document', ['project' => $project, 'doc' => 'start'], 301));
        Route::get('get-involved', fn (string $project) => redirect()->route('my.project.site.document', ['project' => $project, 'doc' => 'get-involved'], 301));
        Route::get('{tab}', [$c, 'tab'])->where('tab', 'dashboard|pages|questions|updates|menu')->name('my.project.site');
    });
// A project's Members (owner, 2026-10-30): its Project admin adds and removes Members and
// Managers. Signed in here; the controller's gate is WorkspaceProjects::projectAdmin.
Route::middleware('workspace:person')->prefix('/my/projects/{project}/members')->where(['project' => '[a-z0-9\-]+'])
    ->group(function () {
        $c = \App\Http\Controllers\ProjectMembers::class;
        Route::get('', [$c, 'index'])->name('my.project.members');
        Route::post('', [$c, 'add'])->name('my.project.members.add');
        Route::post('grants/{grant}/remove', [$c, 'remove'])->whereNumber('grant')->name('my.project.members.remove');
        Route::post('invitations/{id}/withdraw', [$c, 'withdraw'])->whereNumber('id')->name('my.project.members.withdraw');
        // docs/ACCESS-MODEL-PLAN.md D7, D18: the membership policy (Project admins) and join
        // requests (Managers and Project admins decide them).
        Route::post('policy', [$c, 'policy'])->name('my.project.members.policy');
        Route::post('requests/{id}/{verdict}', [$c, 'decide'])->whereNumber('id')->where('verdict', 'approve|decline')
            ->name('my.project.members.decide');
    });
// Becoming a project's Member (D7): open = at once, request = a Manager approves, invite = not here.
Route::post('/my/projects/{project}/join', [\App\Http\Controllers\ProjectMembers::class, 'join'])
    ->where('project', '[a-z0-9\-]+')->name('my.project.join')->middleware(['workspace:person', 'throttle:10,1,project-join']);
// Asking for AI access (D19): a request an admin decides on /admin/people; never a grant by itself.
Route::post('/my/ai-request', [\App\Http\Controllers\AiRequests::class, 'request'])
    ->name('my.ai-request')->middleware(['workspace:person', 'throttle:5,1,ai-request']);
// A project's Moderation task (owner, 2026-11-24): its moderation queues, filtered to it.
Route::get('/my/projects/{project}/moderation', [\App\Http\Controllers\WorkspaceHub::class, 'projectModeration'])
    ->where('project', '[a-z0-9\-]+')->name('my.project.moderation')->middleware('workspace:person');
Route::get('/my/projects/{project}', [\App\Http\Controllers\WorkspaceHub::class, 'project'])
    ->where('project', '[a-z0-9\-]+')->name('my.project')->middleware('workspace:person');
// Resources is gone (docs/ONE-MENU-PLAN.md §3): the glossary and Data health are About's, Your
// AI tool the account menu's. Its old address 301s through WorkspaceMoves, the one map.
Route::get('/my/resources', fn () => redirect(\App\Custom\WorkspaceMoves::resources(), 301));
// Applying to volunteer (owner, 2026-10-07): names, why, the contributor release.
// Like /my/ai-tools: no middleware; the controller 404s while identity is off and sends a
// signed-out visitor to sign in (a POST without a person is a 401).
Route::get('/my/volunteer', [\App\Http\Controllers\VolunteerApply::class, 'show'])->name('my.volunteer');
Route::post('/my/volunteer', [\App\Http\Controllers\VolunteerApply::class, 'store'])->name('my.volunteer.store');
Route::post('/my/ai-tools/keys', [\App\Http\Controllers\AiTools::class, 'create'])->name('my.ai-tools.create')->middleware('workspace:volunteer');
Route::post('/my/ai-tools/keys/{key}/revoke', [\App\Http\Controllers\AiTools::class, 'revoke'])
    ->where('key', '[0-9]{1,10}')->name('my.ai-tools.revoke')->middleware('workspace:volunteer');
// Ask Databook (docs/ASK-DATABOOK-PLAN.md): the chat page and the one-time ticket
// each question needs. The answer itself streams from the chat service through
// nginx (`location = /ask/run`), not through this app. 404 while identity is off.
Route::get('/chat', [\App\Http\Controllers\Ask::class, 'show'])->name('ask');
// The chat moved from /ask to /chat (owner, 2026-11-24): every old address keeps working. A page
// still open from before posts to its old /ask/... address, so a POST is a 308 (method and body kept).
Route::get('/ask', [\App\Http\Controllers\Ask::class, 'moved']);
Route::any('/ask/{path}', [\App\Http\Controllers\Ask::class, 'moved'])->where('path', '.*');
// A saved conversation (kept until the person deletes it): the api answers only for its own person.
Route::get('/chat/c/{conversation}', [\App\Http\Controllers\Ask::class, 'show'])
    ->where('conversation', '[A-Za-z0-9_-]{8,64}')->name('ask.conversation');
Route::post('/chat/c/{conversation}/delete', [\App\Http\Controllers\Ask::class, 'deleteConversation'])
    ->where('conversation', '[A-Za-z0-9_-]{8,64}')->name('ask.conversation.delete');
// The chat list's menu (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D): rename, archive, and the archived list.
Route::post('/chat/c/{conversation}/rename', [\App\Http\Controllers\Ask::class, 'renameConversation'])
    ->where('conversation', '[A-Za-z0-9_-]{8,64}')->name('ask.conversation.rename');
Route::post('/chat/c/{conversation}/archive', [\App\Http\Controllers\Ask::class, 'archiveConversation'])
    ->where('conversation', '[A-Za-z0-9_-]{8,64}')->name('ask.conversation.archive');
Route::post('/chat/c/{conversation}/unarchive', [\App\Http\Controllers\Ask::class, 'unarchiveConversation'])
    ->where('conversation', '[A-Za-z0-9_-]{8,64}')->name('ask.conversation.unarchive');
Route::post('/chat/c/{conversation}/move', [\App\Http\Controllers\Ask::class, 'moveConversation'])
    ->where('conversation', '[A-Za-z0-9_-]{8,64}')->name('ask.conversation.move');
Route::get('/chat/archived', [\App\Http\Controllers\Ask::class, 'archived'])->name('ask.archived');
Route::post('/chat/ticket', [\App\Http\Controllers\Ask::class, 'ticket'])->name('ask.ticket');
// The one-chat view (docs/ONE-CHAT-PLAN.md S0): "Same topic as before" folds a topic into the one above it.
Route::post('/chat/stream/{conversation}/join', [\App\Http\Controllers\Ask::class, 'joinTopic'])
    ->where('conversation', '[A-Za-z0-9_-]{8,64}')->name('ask.topic.join');
// Ratings (docs/ASK-FEEDBACK-PLAN.md F2): 👍 / 👎 with reasons and a comment, on an answer (js/ask.js)
// or an artifact's version; the api copies the rated turn from the person's own store.
Route::post('/chat/rate', [\App\Http\Controllers\AskFeedback::class, 'rate'])->name('ask.rate')->middleware('throttle:60,1,ask-rate');
Route::post('/chat/artifacts/{artifact}/rate', [\App\Http\Controllers\AskFeedback::class, 'rateArtifact'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.rate')->middleware('throttle:60,1,ask-rate');
// The chat's saved artifacts (design study 2026-11-21, A4): the list, Save (from js/ask.js), one
// artifact's page, and what its owner can do with it. The api answers only for the owner.
Route::get('/chat/artifacts', [\App\Http\Controllers\AskArtifacts::class, 'index'])->name('ask.artifacts');
Route::post('/chat/artifacts', [\App\Http\Controllers\AskArtifacts::class, 'save'])->name('ask.artifacts.save');
Route::get('/chat/artifacts/{artifact}', [\App\Http\Controllers\AskArtifacts::class, 'show'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact');
Route::get('/chat/artifacts/{artifact}/preview', [\App\Http\Controllers\AskArtifacts::class, 'preview'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.preview');
// Sharing (design study 2026-11-21, C2): the owner's Share panel (AskArtifacts), the shared page
// ⚠ Every `throttle:` here names its own counter (its third argument): unnamed, Laravel keys them all on
// the domain and the IP alone, so ten page loads used up a report's 10 a minute and lost the report, and
// one busy NAT blocked the sign-in links (review 2026-11-22 S10; test_throttle_counters_are_named).
// /artifact/{token} (SharedArtifacts: a key's page, throttled, one 404 for every miss) and its
// report, and the admins' list with takedown.
Route::post('/chat/artifacts/{artifact}/share', [\App\Http\Controllers\AskArtifacts::class, 'share'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.share');
Route::post('/chat/artifacts/{artifact}/share/update', [\App\Http\Controllers\AskArtifacts::class, 'shareUpdate'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.share.update');
Route::post('/chat/artifacts/{artifact}/share/embed', [\App\Http\Controllers\AskArtifacts::class, 'shareEmbed'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.share.embed');
Route::post('/chat/artifacts/{artifact}/share/stop', [\App\Http\Controllers\AskArtifacts::class, 'shareStop'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.share.stop');
Route::post('/chat/artifacts/{artifact}/previews', [\App\Http\Controllers\AskArtifacts::class, 'createPreview'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.previews');
Route::post('/chat/artifacts/{artifact}/previews/{preview}/revoke', [\App\Http\Controllers\AskArtifacts::class, 'revokePreview'])
    ->where(['artifact' => \App\Http\Controllers\AskArtifacts::ID, 'preview' => '[1-9][0-9]{0,17}'])->name('ask.artifact.preview.revoke');
// A preview link (C3): a frozen copy of one version for a reviewer, never a publication.
Route::get('/preview/{token}', [\App\Http\Controllers\SharedArtifacts::class, 'preview'])
    ->where('token', \App\Http\Controllers\SharedArtifacts::TOKEN)->name('shared.preview')->middleware('throttle:60,1,link-preview');
// A site preview's own pages (design study 2026-11-21, D4): its documents and artifact pages.
Route::get('/preview/{token}/{doc}', [\App\Http\Controllers\ProjectSite::class, 'tokenPreview'])
    ->where(['token' => \App\Http\Controllers\SharedArtifacts::TOKEN, 'doc' => '[a-z0-9][a-z0-9\-/]*'])
    ->name('shared.preview.doc')->middleware('throttle:60,1,link-preview');
Route::get('/artifact/{token}', [\App\Http\Controllers\SharedArtifacts::class, 'show'])
    ->where('token', \App\Http\Controllers\SharedArtifacts::TOKEN)->name('shared.artifact')->middleware('throttle:60,1,link-artifact');
// E2: the embed, cookie-less: no session, cookies, CSRF or identity (it acts as no one).
Route::get('/artifact/{token}/embed', [\App\Http\Controllers\SharedArtifacts::class, 'embed'])
    ->where('token', \App\Http\Controllers\SharedArtifacts::TOKEN)->name('shared.artifact.embed')->middleware('throttle:120,1,link-embed')
    ->withoutMiddleware([\App\Http\Middleware\EncryptCookies::class, \Illuminate\Cookie\Middleware\AddQueuedCookiesToResponse::class,
        \Illuminate\Session\Middleware\StartSession::class, \Illuminate\View\Middleware\ShareErrorsFromSession::class,
        \App\Http\Middleware\VerifyCsrfToken::class, \App\Http\Middleware\LoadIdentity::class,
        \App\Http\Middleware\ViewAsReadOnly::class, \App\Http\Middleware\SiteShellPrivate::class]);
Route::post('/artifact/{token}/copy', [\App\Http\Controllers\SharedArtifacts::class, 'copy'])
    ->where('token', \App\Http\Controllers\SharedArtifacts::TOKEN)->name('shared.artifact.copy')->middleware('throttle:10,1,link-copy');
Route::post('/artifact/{token}/report', [\App\Http\Controllers\SharedArtifacts::class, 'report'])
    ->where('token', \App\Http\Controllers\SharedArtifacts::TOKEN)->name('shared.artifact.report')->middleware('throttle:10,1,link-report');
Route::get('/chat/artifacts/{artifact}/download', [\App\Http\Controllers\AskArtifacts::class, 'download'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.download');
Route::post('/chat/artifacts/{artifact}/rename', [\App\Http\Controllers\AskArtifacts::class, 'rename'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.rename');
Route::post('/chat/artifacts/{artifact}/copy', [\App\Http\Controllers\AskArtifacts::class, 'copy'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.copy');
Route::post('/chat/artifacts/{artifact}/delete', [\App\Http\Controllers\AskArtifacts::class, 'delete'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.delete');
Route::post('/chat/artifacts/{artifact}/view', [\App\Http\Controllers\AskArtifacts::class, 'setView'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.view');
Route::post('/chat/artifacts/{artifact}/text', [\App\Http\Controllers\AskArtifacts::class, 'text'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.text');
Route::post('/chat/artifacts/{artifact}/rerun', [\App\Http\Controllers\AskArtifacts::class, 'rerun'])
    ->where('artifact', \App\Http\Controllers\AskArtifacts::ID)->name('ask.artifact.rerun');
Route::post('/chat/artifacts/{artifact}/versions/{n}/restore', [\App\Http\Controllers\AskArtifacts::class, 'restore'])
    ->where(['artifact' => \App\Http\Controllers\AskArtifacts::ID, 'n' => '[1-9][0-9]{0,5}'])->name('ask.artifact.restore');

// The site's glossary (2026-10-18): every term from App\Custom\Glossary.
Route::get('/glossary', [\App\Http\Controllers\GlossaryController::class, 'index'])->name('glossary');
// The same terms as markdown, for AI agents (the MCP's resource://databook/glossary): public, no sign-in.
Route::get('/glossary.md', [\App\Http\Controllers\GlossaryController::class, 'markdown'])->name('glossary.markdown');

// The Digital Services ANALYSIS, served inside its project site as the site's ARTIFACTS
// (owner, 2026-10-11: docs/PROJECT-SITES-PLAN.md decisions 20-25). Moved from
// /research/digital-reform, which 301s here (below), path and query string intact.
// `site-artifact` frames each page in the site (App\Http\Middleware\SiteArtifact);
// the pages themselves are unchanged. The bare path is the site's HOME (decision 25):
// the Overview, followed by the site's own cards.
// ⚠ DECLARED BEFORE the project-site routes: `/sites/{project}/{doc}` matches any
// path (decision slugs carry a slash), so it would take every page below.
// ⚠ nginx guards these paths as it guarded /research/ (the IP blocks, the crawler
// bounce on contracts, the research_total cap): nginx/conf.d/app.conf and ssl.conf.
Route::middleware('site-artifact:digital-services')->group(function () {
    Route::get('/sites/digital-services', [ProcurementController::class, 'digitalReform'])->name('research.digital-reform');
    Route::get('/sites/digital-services/story', [ProcurementController::class, 'digitalReformStory'])->name('research.digital-reform.story');
    // REORGANIZED 2026-08-21 (docs/DIGITAL-REFORM-REORG-PLAN.md): the section is a
    // five-page submenu -- Overview / Contracts / Products / Master Agreements /
    // Vendors. /expiring and /licenses* became /contracts and /products*; the old
    // paths 302 below, WITH their query strings, because family pages are linked
    // from every vendor profile and the queue's filter URLs are shared in email.
    Route::get('/sites/digital-services/search', [ProcurementController::class, 'digitalReformSearch'])->name('research.digital-reform.search');
    Route::get('/sites/digital-services/contracts', [ProcurementController::class, 'digitalReformExpiring'])->name('research.digital-reform.contracts');
    // The Renewal Review Queue's own page (2026-09-23), split out of Contracts: a
    // working tool for reviewers, with its CSV export beside it. A Contracts URL
    // carrying a queue parameter 302s here (see digitalReformExpiring).
    // ⚠ Moved into the Workspace (owner, 2026-10-07), and then into its Opportunities task
    // (docs/OPPORTUNITIES-PLAN.md step 6): the public paths 301 straight there WITH the
    // filters the new queue has (App\Custom\WorkspaceMoves, the one owner of the map).
    Route::get('/sites/digital-services/contracts/review', function () {
        return redirect(\App\Custom\WorkspaceMoves::renewals(request()->query()), 301);
    });
    Route::get('/sites/digital-services/contracts/review/export', function () {
        return redirect(\App\Custom\WorkspaceMoves::export(request()->query()), 301);
    });
    Route::get('/sites/digital-services/master-agreements', [ProcurementController::class, 'digitalReformMasterAgreements'])->name('research.digital-reform.agreements');
    // One master agreement (2026-10-16): what was bought under it, by year and agency, from
    // its traced orders. ⚠ Declared before /sites/{project}/{doc}, like every page here.
    // What doesn't reconcile (owner, 2026-10-16): master agreements whose City records disagree.
    Route::get('/sites/digital-services/reconcile', [ProcurementController::class, 'digitalReformReconcile'])->name('research.digital-reform.reconcile');
    // Opportunities (docs/OPPORTUNITIES-PLAN.md step 3): upcoming technology solicitations
    // and renewals in one public list, and one page per entry. Reads /oce/opportunities only.
    Route::get('/sites/digital-services/opportunities', [\App\Http\Controllers\OpportunitiesController::class, 'index'])->name('research.digital-reform.opportunities');
    Route::get('/sites/digital-services/opportunities/{kind}/{id}', [\App\Http\Controllers\OpportunitiesController::class, 'show'])
        ->where(['kind' => 'renewal|upcoming', 'id' => \App\Custom\OpportunityPage::ID])->name('research.digital-reform.opportunity');
    // "Add to this entry" (step 4): any signed-in person; moderated unless trusted (the api decides).
    Route::get('/sites/digital-services/opportunities/{kind}/{id}/add', [\App\Http\Controllers\OpportunitiesController::class, 'addForm'])
        ->where(['kind' => 'renewal|upcoming', 'id' => \App\Custom\OpportunityPage::ID])
        ->name('research.digital-reform.opportunity.add')->middleware('workspace:person');
    Route::post('/sites/digital-services/opportunities/{kind}/{id}/add', [\App\Http\Controllers\OpportunitiesController::class, 'addStore'])
        ->where(['kind' => 'renewal|upcoming', 'id' => \App\Custom\OpportunityPage::ID])
        ->name('research.digital-reform.opportunity.add.store')->middleware('workspace:person');
    Route::get('/sites/digital-services/master-agreements/{id}', [ProcurementController::class, 'digitalReformMasterAgreement'])
        ->where('id', '[A-Za-z0-9-]+')->name('research.digital-reform.agreement');
    Route::get('/sites/digital-services/vendors', [ProcurementController::class, 'digitalReformVendors'])->name('research.digital-reform.vendors');
    // Every agency in the section's scope, each linking to its Digital Services tab (2026-09-24).
    Route::get('/sites/digital-services/agencies', [ProcurementController::class, 'digitalReformAgencies'])->name('research.digital-reform.agencies');
    // The data lens (docs/DIGITAL-SERVICES-SECTION-PLAN.md §5c Phase A). Reads
    // /oce/licenses/data, which derives entirely from layers the Products page
    // already publishes -- so this page adds a QUESTION, never a second set of
    // figures. ⚠ Declared before /products/{slug}, which is constrained to
    // [A-Za-z0-9-]+ and would otherwise be the only candidate for a future
    // /products/data; keeping it a sibling of /products rather than a child avoids
    // the collision entirely.
    Route::get('/sites/digital-services/data', [ProcurementController::class, 'digitalReformData'])->name('research.digital-reform.data');
    Route::get('/sites/digital-services/call-centers', [ProcurementController::class, 'digitalReformCallCenters'])->name('research.digital-reform.call-centers');
    // Renamed back 2026-10-12 (owner): "Agreements" (2026-09-16) -> "Master agreements",
    // the term the story teaches, and the URL moved with the label again. The route NAME
    // stays, so every link follows. The 2026-09-16 path 301s here with its query.
    Route::get('/sites/digital-services/agreements', function () {
        return redirect()->route('research.digital-reform.agreements', request()->query(), 301);
    });
    // /expiring WAS the queue, so it goes straight to the queue's own page.
    Route::get('/sites/digital-services/expiring', function () {
        return redirect(\App\Custom\WorkspaceMoves::renewals(request()->query()));
    });
    // PUBLISHED 2026-08-11. Was UNLISTED (absent from the nav + noindex) from
    // 2026-08-10 while every licence judgement on it was unreviewed AI output. The
    // top 20 families -- 88.0% of the $1,370.4M -- have now been reviewed and
    // accepted, so it is in the Digital Services Analysis submenu and indexable.
    // ⚠ The middle state it left is the one to avoid repeating: noindex and out of
    // the nav, but linked from PUBLIC vendor profiles, so reachable by anyone
    // browsing vendors while reading as private to us. URL obscurity was never
    // access control here -- this site has a documented distributed crawler. If any
    // future page must actually be private, use nginx basic auth (the /admin/
    // pattern), not absence from the nav.
    // ⚠ The ~410-family tail below the top 20 is still auto-classified. What makes
    // publishing defensible is that the page says so; guard tests pin those caveats.
    Route::get('/sites/digital-services/products', [ProcurementController::class, 'digitalReformLicenses'])->name('research.digital-reform.products');
    Route::get('/sites/digital-services/licenses', function () {
        return redirect()->route('research.digital-reform.products', request()->query());
    });
    // Per-family profile at a stable URL. The slug is assigned at build time in
    // license_family, so it survives rebuilds; constrained here so it cannot
    // swallow a future sibling route.
    // ⚠ Declared BEFORE the {slug} family route, or "function/network-security" is
    // swallowed by it. Laravel matches in declaration order.
    // ⚠ Declared BEFORE the {slug} family route too, or "open-source" arrives as a
    // family slug and 404s.
    // ⚠ The evaluation of open-source ALTERNATIVES stays in the Workspace
    // (/review/open-source, owner 2026-10-11). Since 2026-11-02 this address is its own
    // page again, for a different question: the open source the City RUNS (owner: "its
    // own page", Databook's own list, kept outside govoss.cat). Still declared before
    // {slug}, or "open-source" arrives as a family slug.
    Route::get('/sites/digital-services/products/open-source', [ProcurementController::class, 'digitalReformOpenSource'])
        ->name('research.digital-reform.open-source');
    // The web estate (owner, 2026-11-03): an index of every City site the monthly scan
    // covers, and one address per site. A site attributed to an org 301s to its page
    // under that org (canonical, /o/{id}-{slug}/digital/estate/{host}); the rest render here.
    Route::get('/sites/digital-services/web-estate', [ProcurementController::class, 'digitalReformWebEstate'])
        ->name('research.digital-reform.web-estate');
    Route::get('/sites/digital-services/web-estate/{host}', [Organizations::class, 'webEstateHost'])
        ->where('host', '[A-Za-z0-9.-]+')->name('research.digital-reform.web-estate.host');
    Route::get('/sites/digital-services/products/function/{cap}', [ProcurementController::class, 'digitalReformLicenseCapability'])
        ->where('cap', '[a-z0-9-]+')->name('research.digital-reform.product-capability');
    Route::get('/sites/digital-services/products/{slug}', [ProcurementController::class, 'digitalReformLicenseFamily'])
        ->where('slug', '[A-Za-z0-9-]+')->name('research.digital-reform.product-family');
    // Old /licenses/* deep links 302 to their /products/* twins, slug intact.
    // ⚠ function/{cap} declared before {slug} here too, or the redirect for
    // "licenses/function/x" is swallowed by the slug redirect.
    Route::get('/sites/digital-services/licenses/function/{cap}', function ($cap) {
        return redirect()->route('research.digital-reform.product-capability',
            array_merge(['cap' => $cap], request()->query()));
    })->where('cap', '[a-z0-9-]+');
    Route::get('/sites/digital-services/licenses/{slug}', function ($slug) {
        return redirect()->route('research.digital-reform.product-family',
            array_merge(['slug' => $slug], request()->query()));
    })->where('slug', '[A-Za-z0-9-]+');
});

// The Civil Service Reform project site's ARTIFACTS (owner, 2026-10-13): Databook's
// analysis of the City's civil service titles. The City's own titles stay on /titles,
// /t/{id}, /jobs and /jobs-exams; what Databook concluded from them lives here.
// Both pages read the precomputed api/generate_dashboard.py file (no api call, no
// nginx cap). ⚠ Declared before `/sites/{project}/{doc}` for the same reason.
Route::middleware('site-artifact:civil-service-reform')->group(function () {
    // The Titles tab and its two sub-pages (2026-10-23): under /titles, so the frame marks
    // Titles on all three (the longest menu path that prefixes the page's) and the menu
    // needs one tab for them, not three. civil-service/_titles-nav links the three.
    Route::get('/sites/civil-service-reform/titles', [Titles::class, 'systemAnalysis'])->name('civil-service.titles');
    Route::get('/sites/civil-service-reform/titles/specifications', [Titles::class, 'descriptionsAnalysis'])->name('civil-service.descriptions');
    // An agency user's question, answered (docs/TITLE-EXPLORER-PLAN.md §9b): the explorer's query on their defaults.
    Route::get('/sites/civil-service-reform/titles/low-pay', [Titles::class, 'lowPay'])->name('civil-service.low-pay');
    // How often each title's exam is offered, and what becomes of its lists (§9b, S2).
    Route::get('/sites/civil-service-reform/exams', [Titles::class, 'examsAnalysis'])->name('civil-service.exams');
});
// Specifications and Low pay moved under Titles (2026-10-23): their old addresses 301, the
// query string kept (a shared Low pay link carries its filters).
Route::get('/sites/civil-service-reform/descriptions', fn () => redirect()->route('civil-service.descriptions', request()->query(), 301));
Route::get('/sites/civil-service-reform/low-pay', fn () => redirect()->route('civil-service.low-pay', request()->query(), 301));

// Project sites (docs/PROJECT-SITES-PLAN.md): a project's compiled documents,
// rendered from the live version the api stores. Public; signed-in people answer
// and comment (phase 2).
// ⚠ /sites/, NOT /p/: /p/{prjId} and /p/{prjId}-{prjslug} are capital projects
// (below), and a `/p/{project}` registered first captured them. The prefix is
// also api/modules/projectsites.SITE_PREFIX, which rewrites links into it.
// ⚠ ORDER MATTERS: the fixed pages and `.md` come before `{doc}`, which also
// matches decision slugs with a slash (`decisions/2026-10-10-sample-content`).
// The public Workspace page (a project site's "← Workspace" in the classic layout for
// someone signed out; signed in, it sends them to /my/projects).
Route::get('/workspace', [\App\Http\Controllers\WorkspaceLanding::class, 'show'])->name('workspace');
// The Projects area's own page, for everyone (owner, 2026-10-23): every project site the
// reader may open. It 301'd to /workspace from 2026-10-11 until then.
Route::get('/sites', [\App\Http\Controllers\ProjectsIndex::class, 'show'])->name('sites');
// Databook Ops' old address (databook-maintenance until 2026-10-29) 301s to the same page under
// /sites/ops, query string kept. /sites/ops/mcp, the connector, never reaches the app.
Route::get('/sites/databook-maintenance/{rest?}', fn (?string $rest = null) =>
        // the evals' pages went on to Improve Databook AI (2026-11-25): straight there, one hop
        redirect(in_array(explode('/', (string) $rest)[0], \App\Custom\AiSiteMoves::PAGES, true)
            ? \App\Custom\AiSiteMoves::to((string) $rest)
            : \App\Custom\ProjectSites::url(\App\Custom\ProjectSites::OPS, $rest)
                . (request()->getQueryString() ? '?' . request()->getQueryString() : ''), 301))
    ->where('rest', '.*');
// Databook Ops' site (its own project, owner 2026-10-30): its Home and its public evals' pages
// (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P2, P3), framed as the site's artifacts: Evals,
// Test questions, the MCP tools and the chat's sections. Public; the api decides what may be
// shown (modules/evalpublic). No nginx rate cap (owner, 2026-10-13): one cached read each.
// Before `/sites/{project}`, which would otherwise take them.
Route::middleware('site-artifact:ops')->group(function () {   // ProjectSites::OPS
    Route::get('/sites/ops', [\App\Http\Controllers\PublicEvals::class, 'home'])->name('maintenance.home');
    Route::get('/sites/ops/mcp-tools', [\App\Http\Controllers\MaintenanceCatalog::class, 'tools'])->name('maintenance.mcp-tools');
    Route::get('/sites/ops/chat-sections', [\App\Http\Controllers\MaintenanceCatalog::class, 'sections'])->name('maintenance.chat-sections');
    // Data health (owner, 2026-11-04): a MEMBERS-ONLY page of the Ops site, never public (owner,
    // 2026-10-07 and 10-13: our own pipeline gaps are fixed, not published). The app gates it on
    // Ops membership whatever the site lists; the site lists it as a members-only artifact.
    Route::get('/sites/ops/data-health', [\App\Http\Controllers\Admin::class, 'dataHealth'])
        ->name('maintenance.data-health')->middleware('project-member:ops');
    // The Styleguide (owner, 2026-11-09: moved from About to the Ops site), its component demos
    // and the provenance guide. Public. Their old /styleguide addresses 301 here (below).
    Route::get('/sites/ops/styleguide', fn () => view('styleguide', ['pagetitle' => 'Styleguide',
        'metaDescription' => "Databook's design system: the brand mark, colours, type, and the components every page is built from."]))
        ->name('maintenance.styleguide');
    Route::get('/sites/ops/styleguide/components', fn () => view('components-demo', ['pagetitle' => 'Blade components']))
        ->name('maintenance.styleguide.components');
    // Design review for the provenance / annotation / sign-in system
    // (docs/VOLUNTEER-ANNOTATION-PLAN.md §6). Fictional data, nothing wired.
    Route::get('/sites/ops/styleguide/provenance', fn () => view('styleguide-provenance', ['pagetitle' => 'Provenance · Styleguide']))
        ->name('maintenance.styleguide.provenance');
});
// Improve Databook AI's site (owner, 2026-11-25; docs/WORKSPACE-REGROUP-PLAN.md Q1): the public
// evals' pages moved here from the Ops site, framed as this site's artifacts. Public; the api decides
// what may be shown (modules/evalpublic). Route names kept (`maintenance.*`): every link follows.
// Before `/sites/{project}`, which would otherwise take them.
Route::middleware('site-artifact:databook-ai')->group(function () {   // ProjectSites::AI
    Route::get('/sites/databook-ai/evals', [\App\Http\Controllers\PublicEvals::class, 'evals'])->name('maintenance.evals');
    // Ask Databook feedback's summary (docs/ASK-FEEDBACK-PLAN.md F5): counts and accepted themes only.
    Route::get('/sites/databook-ai/ask-feedback', [\App\Http\Controllers\PublicEvals::class, 'feedback'])->name('maintenance.ask-feedback');
    Route::get('/sites/databook-ai/test-questions', [\App\Http\Controllers\PublicEvals::class, 'questions'])->name('maintenance.test-questions');
    Route::get('/sites/databook-ai/test-questions/{qid}', [\App\Http\Controllers\PublicEvals::class, 'question'])
        ->where('qid', '[A-Z][0-9]{2,3}')->name('maintenance.test-question');
});
// Their old addresses on the Ops site 301 there, query string kept (AiSiteMoveTest).
Route::get('/sites/ops/evals', fn () => redirect(\App\Custom\AiSiteMoves::to('evals'), 301));
Route::get('/sites/ops/ask-feedback', fn () => redirect(\App\Custom\AiSiteMoves::to('ask-feedback'), 301));
Route::get('/sites/ops/test-questions/{qid?}', fn (?string $qid = null) => redirect(\App\Custom\AiSiteMoves::to('test-questions', $qid), 301))
    ->where('qid', '[A-Z][0-9]{2,3}');
// The org register (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §4): Ops MEMBERS read
// it, its Managers / Project admins (and admins) edit it, an audit log of every edit with a
// revert. The api checks the same people again (org_admin READ / WRITE). Security analysis: Ops
// MANAGERS / Project admins and admins only, never public, never cached (the api's one reader,
// routers/web_estate_security.py, checks the same). ⚠ The GATE runs BEFORE the site frame (a
// route's middleware list keeps its order; the group's would run first): a refused visitor costs
// the api nothing, and the api down is the gate's answer, not a 503. ⚠ {id} is digits only, or
// it would swallow every literal path under the register.
Route::get('/sites/ops/org-register', [\App\Http\Controllers\OrgAdmin::class, 'index'])
    ->name('maintenance.org-register')->middleware('project-member:ops', 'site-artifact:ops');
Route::get('/sites/ops/org-register/{id}', [\App\Http\Controllers\OrgAdmin::class, 'edit'])
    ->where('id', '[0-9]+')->name('maintenance.org-register.edit')->middleware('project-member:ops', 'site-artifact:ops');
Route::get('/sites/ops/security', [\App\Http\Controllers\SecurityAdmin::class, 'index'])
    ->name('maintenance.security')->middleware('project-member:ops,manager', 'site-artifact:ops');
Route::get('/sites/ops/security/{id}', [\App\Http\Controllers\SecurityAdmin::class, 'show'])
    ->where('id', '[0-9]{1,10}')->name('maintenance.security.show')->middleware('project-member:ops,manager', 'site-artifact:ops');
// The org register's writes (JSON, from its own pages): Ops Managers / Project admins and admins.
Route::middleware('project-member:ops,manager')->prefix('/sites/ops/org-register')->group(function () {
    $c = \App\Http\Controllers\OrgAdmin::class;
    Route::post('', [$c, 'create'])->name('maintenance.org-register.create');
    Route::patch('{id}', [$c, 'save'])->where('id', '[0-9]+')->name('maintenance.org-register.save');
    Route::post('{id}/retire', [$c, 'retire'])->where('id', '[0-9]+')->name('maintenance.org-register.retire');
    Route::post('{id}/unretire', [$c, 'unretire'])->where('id', '[0-9]+')->name('maintenance.org-register.unretire');
    Route::post('{id}/aliases', [$c, 'addAlias'])->where('id', '[0-9]+')->name('maintenance.org-register.aliases.add');
    Route::post('{id}/aliases/remove', [$c, 'removeAlias'])->where('id', '[0-9]+')->name('maintenance.org-register.aliases.remove');
    Route::post('{id}/audit/{audit}/revert', [$c, 'revert'])->where(['id' => '[0-9]+', 'audit' => '[0-9]+'])
        ->name('maintenance.org-register.revert');
});
Route::get('/sites/{project}', [\App\Http\Controllers\ProjectSite::class, 'home'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site');
// A manager's "View as: Manager · Member · Public" on the site's pages (design study 2026-11-21,
// D1). Kept in the session; the api only ever narrows (projectsites.narrow_access).
Route::post('/sites/{project}/view-as', [\App\Http\Controllers\ProjectSite::class, 'viewAs'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.view-as');
// An artifact page's "Make a copy to edit" (design study 2026-11-21, D3): managers who did not make it.
Route::post('/sites/{project}/artifact-copy/{sha}', [\App\Http\Controllers\ProjectSite::class, 'copyArtifact'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'sha' => '[0-9a-f]{64}'])->name('project-site.artifact.copy');
// A standalone page's HTML, sandboxed (decision 49; ProjectSite::file). Before `{doc}`.
Route::get('/sites/{project}/files/{sha}', [\App\Http\Controllers\ProjectSite::class, 'file'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'sha' => '[0-9a-f]{64}'])->name('project-site.file');
// The signed "stop emails about this project" link (decision 48; SiteReminderStop). No sign-in.
// The site's public assistant (owner, 2026-10-28): a one-time ticket for one question, proxied so
// the device cookie and Turnstile stay first-party; the answer itself streams from /ask/run.
Route::post('/sites/{project}/ask/ticket', [\App\Http\Controllers\SiteAssistant::class, 'ticket'])
    ->where('project', '[a-z0-9][a-z0-9-]{0,63}')->name('project-site.ask.ticket');
Route::get('/sites/{project}/reminders/stop', [\App\Http\Controllers\SiteReminderStop::class, 'show'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.reminders.stop');
Route::post('/sites/{project}/reminders/stop', [\App\Http\Controllers\SiteReminderStop::class, 'stop'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.reminders.stop.post');
Route::get('/sites/{project}/questions', [\App\Http\Controllers\ProjectSite::class, 'questions'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.questions');
// One question's own page (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §3): what an email links to. Q24 or 24.
Route::get('/sites/{project}/questions/{number}', [\App\Http\Controllers\ProjectSite::class, 'question'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'number' => '[Qq]?[1-9][0-9]{0,5}'])->name('project-site.question');
// Tasks (docs/SITE-TASKS-PLAN.md): signed in only (workspace:person signs a visitor in); the
// api (routers/site_tasks.py) holds the read rule and the write gate. Before /sites/{project}/{doc}.
Route::middleware('workspace:person')->prefix('/sites/{project}/tasks')->where(['project' => '[a-z0-9][a-z0-9\-]*', 'number' => '[Tt]?[1-9][0-9]{0,6}'])
    ->group(function () {
        $c = \App\Http\Controllers\SiteTasks::class;
        Route::get('', [$c, 'index'])->name('project-site.tasks');
        Route::get('new', [$c, 'create'])->name('project-site.task.new');
        Route::post('', [$c, 'store'])->name('project-site.task.store');
        Route::get('{number}', [$c, 'show'])->name('project-site.task');
        Route::post('{number}', [$c, 'update'])->name('project-site.task.update');
        Route::post('{number}/comments', [$c, 'addComment'])->name('project-site.task.comment');
        Route::post('{number}/comments/{id}/hide', [$c, 'hideComment'])->where('id', '[0-9]{1,18}')->name('project-site.task.comment.hide');
    });
// Updates (docs/PROJECT-UPDATES-PLAN.md): a project's posts and its "Keep me updated". The
// subscriber's own links (confirm, stop) are personal: never edge-cached.
Route::get('/sites/{project}/updates', [\App\Http\Controllers\ProjectSite::class, 'updatesPage'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.updates');
Route::get('/sites/{project}/keep-updated', [\App\Http\Controllers\ProjectUpdates::class, 'form'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.subscribe.form');
Route::post('/sites/{project}/keep-updated', [\App\Http\Controllers\ProjectUpdates::class, 'subscribe'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.subscribe');
Route::get('/updates/confirm/{token}', [\App\Http\Controllers\ProjectUpdates::class, 'confirmForm'])
    ->where('token', '[0-9a-f]{48}')->name('updates.confirm');
Route::post('/updates/confirm/{token}', [\App\Http\Controllers\ProjectUpdates::class, 'confirm'])
    ->where('token', '[0-9a-f]{48}')->name('updates.confirm.post');
Route::get('/updates/stop/{id}/{sig}', [\App\Http\Controllers\ProjectUpdates::class, 'stopForm'])
    ->whereNumber('id')->where('sig', '[0-9a-f]{32}')->name('updates.stop');
Route::post('/updates/stop/{id}/{sig}', [\App\Http\Controllers\ProjectUpdates::class, 'stop'])
    ->whereNumber('id')->where('sig', '[0-9a-f]{32}')->name('updates.stop.post');
Route::post('/my/account/email', [\App\Http\Controllers\ProjectUpdates::class, 'setting'])->name('identity.account.email');
// Resend's webhook (unsubscribes, bounces, complaints): signed, no session (App\Custom\ResendContacts).
Route::post('/hooks/resend', [\App\Http\Controllers\ResendWebhook::class, 'handle'])->name('hooks.resend');
Route::get('/sites/{project}/decisions', [\App\Http\Controllers\ProjectSite::class, 'decisionsPage'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.decisions');
Route::get('/sites/{project}/activity', [\App\Http\Controllers\ProjectSite::class, 'activity'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.activity');
// News (docs/PROJECT-NEWS-PLAN.md): the project's site events and Databook data on its subjects.
Route::get('/sites/{project}/news', [\App\Http\Controllers\ProjectSite::class, 'news'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.news');
Route::get('/sites/{project}/artifacts', [\App\Http\Controllers\ProjectSite::class, 'artifacts'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.artifacts');
Route::get('/sites/{project}/get-involved', [\App\Http\Controllers\ProjectSite::class, 'involved'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.get-involved');
Route::get('/sites/{project}/summary', [\App\Http\Controllers\ProjectSite::class, 'summary'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.summary');
// About: the README with where things stand. Its old addresses (/start, the README's own
// slug, and /summary, "Info") 301 here; /start is answered by `document`.
Route::get('/sites/{project}/about', [\App\Http\Controllers\ProjectSite::class, 'about'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.about');
// Answering and commenting (phase 2): any signed-in person; the api checks the rest.
// "Take it down" in a reply receipt (QUESTIONS-ANSWER-FLOW-PLAN §10.1; ReplyTakedown): no sign-in, the GET only asks.
Route::get('/reply/takedown/{token}', [\App\Http\Controllers\ReplyTakedown::class, 'show'])->where('token', '[A-Za-z0-9_\-]{20,100}')->name('reply.takedown');
Route::post('/reply/takedown/{token}', [\App\Http\Controllers\ReplyTakedown::class, 'takedown'])->where('token', '[A-Za-z0-9_\-]{20,100}')
    ->name('reply.takedown.go')->middleware('throttle:10,1,reply-takedown');
// A suggestion email's links (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8 step 7; RecommendLink): no sign-in, the
// email's key is the authority; the GET records nothing.
Route::get('/r/{token}', [\App\Http\Controllers\RecommendLink::class, 'show'])->where('token', '[A-Za-z0-9_\-]{20,100}')->name('recommend.link');
Route::post('/r/{token}/decline', [\App\Http\Controllers\RecommendLink::class, 'decline'])->where('token', '[A-Za-z0-9_\-]{20,100}')->name('recommend.decline');
Route::post('/r/{token}/stop', [\App\Http\Controllers\RecommendLink::class, 'stop'])->where('token', '[A-Za-z0-9_\-]{20,100}')->name('recommend.stop');
Route::post('/r/{token}/pass-on', [\App\Http\Controllers\RecommendLink::class, 'passOn'])->where('token', '[A-Za-z0-9_\-]{20,100}')
    ->name('recommend.pass-on')->middleware('throttle:10,1,pass-on');
// Suggest someone to answer a public question (§2 J3): any signed-in person; the api checks and answers one thing.
Route::post('/sites/{project}/questions/{number}/recommend', [\App\Http\Controllers\ProjectSite::class, 'recommend'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'number' => '[1-9][0-9]{0,5}'])->name('project-site.question.recommend')->middleware('workspace:person');
// A question's resolution (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.3): its managers resolve, change or reopen it; the api checks.
Route::post('/sites/{project}/questions/{number}/resolution', [\App\Http\Controllers\ProjectSite::class, 'resolve'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'number' => '[1-9][0-9]{0,5}'])->name('project-site.question.resolve')->middleware('workspace:person');
Route::post('/sites/{project}/questions/{number}/reopen', [\App\Http\Controllers\ProjectSite::class, 'reopen'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'number' => '[1-9][0-9]{0,5}'])->name('project-site.question.reopen')->middleware('workspace:person');
Route::post('/sites/{project}/comments', [\App\Http\Controllers\ProjectSite::class, 'comment'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.comment')->middleware('workspace:person');
Route::get('/sites/{project}/manifest.json', [\App\Http\Controllers\ProjectSite::class, 'manifest'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.manifest');
Route::get('/sites/{project}/llms.txt', [\App\Http\Controllers\ProjectSite::class, 'llms'])
    ->where('project', '[a-z0-9][a-z0-9\-]*')->name('project-site.llms');
// Previews of a stored version that is not live: the site's managers, signed in (the api
// checks they manage it; review 2026-11-22 U11). Before `{doc}`, which would otherwise take
// `preview/3` as a document slug.
Route::get('/sites/{project}/preview/{version}', [\App\Http\Controllers\ProjectSite::class, 'preview'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'version' => '[0-9]{1,18}'])
    ->name('project-site.preview')->middleware('workspace:person');
Route::get('/sites/{project}/preview/{version}/{doc}', [\App\Http\Controllers\ProjectSite::class, 'preview'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'version' => '[0-9]{1,18}', 'doc' => '[a-z0-9][a-z0-9\-/]*'])
    ->name('project-site.preview-document')->middleware('workspace:person');
Route::get('/sites/{project}/{doc}.md', [\App\Http\Controllers\ProjectSite::class, 'markdown'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'doc' => '[a-z0-9][a-z0-9\-/]*'])->name('project-site.markdown');
Route::get('/sites/{project}/{doc}', [\App\Http\Controllers\ProjectSite::class, 'document'])
    ->where(['project' => '[a-z0-9][a-z0-9\-]*', 'doc' => '[a-z0-9][a-z0-9\-/]*'])->name('project-site.document');
// Help: Databook's own documentation lives on the Ops site, a group of documents headed by `help`
// (docs/HELP-PLAN.md D1, owner 2026-11-24); /help is its short address.
Route::get('/help', fn () => redirect(\App\Custom\ProjectSites::url(\App\Custom\ProjectSites::OPS, 'help'), 301))->name('help');
// ── About: Databook's own pages (owner, 2026-10-30: its own section again, not the Ops site) ──
// The Blog leads it: its three newest posts as cards, like the home page's (owner, 2026-11-09).
Route::get('/about', fn () => view('about.project', [
    'articles' => (new \App\Services\PayloadService())->getLatestArticles(3, 'Databook'),
]))->name('about');
// Data health moved into the Workspace (owner, 2026-10-07), then to the Ops site, members only
// (owner, 2026-11-04): /sites/ops/data-health.
Route::get('/about/data', function () {
    return redirect()->route('maintenance.data-health', request()->query(), 301);
})->name('about.data');
// 404 until approved (config/identity.php terms_published).
Route::get('/about/privacy', [\App\Http\Controllers\Legal::class, 'privacy'])->name('about.privacy');
Route::get('/about/terms', [\App\Http\Controllers\Legal::class, 'terms'])->name('about.terms');
// Sources and methods, site-wide (owner, 2026-10-27); procurement's detail stays at /procurement/data-sources.
Route::get('/about/methods', [\App\Http\Controllers\Methods::class, 'show'])->name('about.methods');
Route::get('/about/tables', [\App\Http\Controllers\Admin::class, 'dataTables'])->name('about.tables');
Route::get('/about/log', [\App\Http\Controllers\Admin::class, 'ingestionLog'])->name('about.log');
// A reminder email of 10-29/30 for Ops carries a one-click unsubscribe (RFC 8058) POSTed here: a
// POST cannot follow a 301, so it is answered in place, for Ops (CSRF-exempt like the /sites/ one).
Route::post('/about/reminders/stop', fn () => app()->call([app(\App\Http\Controllers\SiteReminderStop::class), 'stop'],
    ['project' => \App\Custom\ProjectSites::OPS]));
// The Ops site ran at /about/… from 2026-10-29 to 10-30: each of its pages there 301s to the same
// page under /sites/ops (/about/project, its About tool, to /sites/ops/about), query kept. LAST of the
// /about routes, so it never takes one of About's own.
Route::get('/about/{rest}', fn (string $rest) =>
        // the evals' pages went on to Improve Databook AI (2026-11-25): straight there, one hop
        redirect(in_array(explode('/', $rest)[0], \App\Custom\AiSiteMoves::PAGES, true)
            ? \App\Custom\AiSiteMoves::to($rest)
            : \App\Custom\ProjectSites::url(\App\Custom\ProjectSites::OPS, $rest === 'project' ? 'about' : $rest)
                . (request()->getQueryString() ? '?' . request()->getQueryString() : ''), 301))
    ->where('rest', '.+');
Route::get('/answers/{id}', [\App\Http\Controllers\Answers::class, 'show'])->whereNumber('id')->name('answers.show');
Route::post('/answers/{id}/publish', [\App\Http\Controllers\Ask::class, 'publish'])->whereNumber('id')->name('answers.publish');

// ── the org register's editing UI (Phase 5) ─────────────────────────────────
// ⚠ GATED BY THE SIGNED-IN ADMIN GRANT (workspace:admin), in the app, since
// 2026-10-01; the api checks again (org_admin.gate). Never only at Cloudflare: the
// origin answers direct connections (task dda13bf3). Removing the middleware turns
// these into an unauthenticated write surface onto the register.
// People and roles (docs/VOLUNTEER-ANNOTATION-PLAN.md §4.2). A signed-in admin
// grant, like the rest of /admin/; 404 while
// identity is off. `{id}` is digits-only, so /admin/people/grants/... can never
// arrive as a person id (the /admin/orgs/vocabulary trap above).
Route::get('/admin', [\App\Http\Controllers\WorkspaceHub::class, 'admin'])->name('admin.home')->middleware('workspace:admin');
// Every moderation queue of every project, in one list: Administration's, admins only (2026-11-24).
Route::get('/admin/moderation', [\App\Http\Controllers\WorkspaceHub::class, 'adminModeration'])->name('admin.moderation')->middleware('workspace:admin');
// View as (owner, 2026-11-13; App\Identity\ViewAs): an admin sees Databook as one person
// sees it, read-only, for up to an hour; every view is recorded (view_as_log). The two
// /admin routes carry the admin gate, which a view in progress never passes (`me` is
// then the viewed person, never an admin). Ending a view is outside /admin so that it can.
Route::get('/admin/shared-artifacts', [\App\Http\Controllers\SharedArtifactsAdmin::class, 'index'])
    ->name('admin.shared-artifacts')->middleware('workspace:admin');
Route::get('/admin/shared-artifacts/{id}', [\App\Http\Controllers\SharedArtifactsAdmin::class, 'show'])
    ->where('id', \App\Http\Controllers\AskArtifacts::ID)->name('admin.shared-artifacts.show')->middleware('workspace:admin');
Route::post('/admin/shared-artifacts/{id}/takedown', [\App\Http\Controllers\SharedArtifactsAdmin::class, 'takedown'])
    ->where('id', \App\Http\Controllers\AskArtifacts::ID)->name('admin.shared-artifacts.takedown')->middleware('workspace:admin');
Route::post('/admin/shared-artifacts/{id}/stop', [\App\Http\Controllers\SharedArtifactsAdmin::class, 'stop'])
    ->where('id', \App\Http\Controllers\AskArtifacts::ID)->name('admin.shared-artifacts.stop')->middleware('workspace:admin');
// Usage (owner, 2026-12-07; UsageAdmin): how Databook is used, one section. ADMINS ONLY (workspace:admin)
// and the api checks the admin grant again (routers/usage.py, ask_usage.py, follows.py /overview).
Route::get('/admin/usage', [\App\Http\Controllers\UsageAdmin::class, 'index'])->name('admin.usage')->middleware('workspace:admin');
Route::get('/admin/usage/mcp', [\App\Http\Controllers\UsageAdmin::class, 'mcp'])->name('admin.usage.mcp')->middleware('workspace:admin');
Route::get('/admin/usage/traffic', [\App\Http\Controllers\UsageAdmin::class, 'traffic'])->name('admin.usage.traffic')->middleware('workspace:admin');
Route::get('/admin/usage/analytics', [\App\Http\Controllers\UsageAdmin::class, 'analytics'])->name('admin.usage.analytics')->middleware('workspace:admin');
Route::get('/admin/usage/accounts', [\App\Http\Controllers\UsageAdmin::class, 'accountsPage'])->name('admin.usage.accounts')->middleware('workspace:admin');
Route::get('/admin/usage/contributions', [\App\Http\Controllers\UsageAdmin::class, 'contributions'])->name('admin.usage.contributions')->middleware('workspace:admin');
// Who follows what (PeopleAdmin::following, its own admin gate too).
Route::get('/admin/usage/following', [\App\Http\Controllers\PeopleAdmin::class, 'following'])->name('admin.usage.following')->middleware('workspace:admin');
// Ask Databook usage (2026-12-02): who asks, cost, refusals, feedback; people's questions. Its own page in Usage.
Route::get('/admin/usage/ask', [\App\Http\Controllers\AskUsageAdmin::class, 'index'])
    ->name('admin.ask-usage')->middleware('workspace:admin');
Route::get('/admin/usage/ask/people/{id}', [\App\Http\Controllers\AskUsageAdmin::class, 'person'])
    ->where('id', '[0-9]{1,13}')->name('admin.ask-usage.person')->middleware('workspace:admin');
// Their old addresses: 301s, still behind the admin gate (they serve nothing).
Route::get('/admin/ask-usage', fn () => redirect()->route('admin.ask-usage', [], 301))->middleware('workspace:admin');
Route::get('/admin/ask-usage/people/{id}', fn ($id) => redirect()->route('admin.ask-usage.person', ['id' => $id], 301))
    ->where('id', '[0-9]{1,13}')->middleware('workspace:admin');
Route::get('/admin/people/following', fn () => redirect()->route('admin.usage.following', [], 301))->middleware('workspace:admin');
Route::get('/admin/mcp-usage', fn () => redirect()->route('admin.usage.mcp', [], 301))->middleware('workspace:admin');   // #1650's page, folded in
// Ask Databook's tools (#1617, 2026-12-05): every MCP tool on by default; an admin switches one off.
// ADMINS ONLY (workspace:admin), and the api checks the admin grant again (routers/ask_tools.py).
Route::get('/admin/ask/tools', [\App\Http\Controllers\AskToolsAdmin::class, 'index'])
    ->name('admin.ask-tools')->middleware('workspace:admin');
Route::post('/admin/ask/tools/{tool}/off', [\App\Http\Controllers\AskToolsAdmin::class, 'off'])
    ->where('tool', \App\Http\Controllers\AskToolsAdmin::TOOL)->name('admin.ask-tools.off')->middleware('workspace:admin');
Route::post('/admin/ask/tools/{tool}/on', [\App\Http\Controllers\AskToolsAdmin::class, 'on'])
    ->where('tool', \App\Http\Controllers\AskToolsAdmin::TOOL)->name('admin.ask-tools.on')->middleware('workspace:admin');
Route::get('/admin/view-as', [\App\Http\Controllers\ViewAs::class, 'index'])->name('admin.view-as')->middleware('workspace:admin');
Route::post('/admin/view-as', [\App\Http\Controllers\ViewAs::class, 'start'])->name('admin.view-as.start')->middleware('workspace:admin');
Route::post('/view-as/stop', [\App\Http\Controllers\ViewAs::class, 'stop'])->name('view-as.stop')->middleware('workspace:person');
Route::get('/admin/people', [\App\Http\Controllers\PeopleAdmin::class, 'index'])->name('admin.people');
Route::post('/admin/people/grants/{grant}/revoke', [\App\Http\Controllers\PeopleAdmin::class, 'revoke'])
    ->where('grant', '[0-9]+')->name('admin.people.revoke');
Route::post('/admin/people/{id}/grants', [\App\Http\Controllers\PeopleAdmin::class, 'grant'])
    ->where('id', '[0-9]+')->name('admin.people.grant');
Route::post('/admin/people/{id}/application/close', [\App\Http\Controllers\PeopleAdmin::class, 'closeApplication'])->whereNumber('id')->name('admin.people.closeApplication');
Route::post('/admin/people/{id}/ask/forget', [\App\Http\Controllers\PeopleAdmin::class, 'forgetAsk'])->whereNumber('id')->name('admin.people.forgetAsk');
Route::post('/admin/people/{id}/ask/model', [\App\Http\Controllers\PeopleAdmin::class, 'askModel'])->whereNumber('id')->name('admin.people.askModel');
// Invitations to create an account (owner, 2026-10-16; App\Identity\Invitations). The
// /admin ones are PeopleAdmin's (its admin gate); /invite/{token} is the email's public link.
Route::post('/admin/ai-requests/{id}/{verdict}', [\App\Http\Controllers\AiRequests::class, 'decide'])
    ->whereNumber('id')->where('verdict', 'grant|decline')->name('admin.ai-requests.decide')->middleware('workspace:admin');
Route::get('/admin/people/invite', [\App\Http\Controllers\PeopleAdmin::class, 'invitePage'])->name('admin.people.invitePage');
Route::post('/admin/people/invite', [\App\Http\Controllers\PeopleAdmin::class, 'invite'])->name('admin.people.invite');
Route::post('/admin/people/invitations/{id}/resend', [\App\Http\Controllers\PeopleAdmin::class, 'resendInvite'])->whereNumber('id')->name('admin.people.invite.resend');
Route::post('/admin/people/invitations/{id}/revoke', [\App\Http\Controllers\PeopleAdmin::class, 'revokeInvite'])->whereNumber('id')->name('admin.people.invite.revoke');
// GET records nothing (a mail scanner fetches it); its page posts at once (review 2026-11-14 L31).
// The one-click sign-in link in a suggestion to answer (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8.1; AnswerLink).
// `continue` before `{token}`: it is where Authentik's databook-answer-link flow hands back.
Route::get('/a/continue', [\App\Http\Controllers\AnswerLink::class, 'continue'])->name('answer.link.continue');
Route::post('/a/not-you', [\App\Http\Controllers\AnswerLink::class, 'notYou'])->name('answer.link.not-you');
Route::get('/a/{token}', [\App\Http\Controllers\AnswerLink::class, 'show'])->where('token', '[A-Za-z0-9_\-]{20,100}')->name('answer.link');
Route::post('/a/{token}', [\App\Http\Controllers\AnswerLink::class, 'open'])->where('token', '[A-Za-z0-9_\-]{20,100}')
    ->name('answer.link.go')->middleware('throttle:20,1,answer-link');
Route::get('/invite/{token}', [\App\Http\Controllers\InviteLink::class, 'show'])->where('token', '[0-9a-f]{48}')->name('invite.open');
Route::post('/invite/{token}', [\App\Http\Controllers\InviteLink::class, 'open'])->where('token', '[0-9a-f]{48}')->name('invite.open.go');

// The web-estate security analysis moved to the Databook Ops site (owner, 2026-11-24;
// docs/WORKSPACE-REGROUP-PLAN.md §4): its old addresses 301 there, whoever asks (the new
// page's gate decides). Never the posture itself: only an address.
Route::get('/admin/security', fn () => redirect()->route('maintenance.security', [], 301));
Route::get('/admin/security/{id}', fn ($id) => redirect()->route('maintenance.security.show', ['id' => $id], 301))
    ->where('id', '[0-9]{1,10}');
// Candidates to answer a project site's questions (owner, 2026-10-20;
// docs/CIVIL-SERVICE-PEOPLE-FINDING.md): ADMINS ONLY, read and written through the api's
// one reader (routers/people_finding.py). Recording "invited" sends nothing.
Route::get('/admin/people-finding/{project}', [\App\Http\Controllers\PeopleFindingAdmin::class, 'index'])
    ->where('project', '[a-z0-9][a-z0-9-]{0,63}')->name('admin.people-finding')->middleware('workspace:admin');
Route::post('/admin/people-finding/{project}', [\App\Http\Controllers\PeopleFindingAdmin::class, 'add'])
    ->where('project', '[a-z0-9][a-z0-9-]{0,63}')->name('admin.people-finding.add')->middleware('workspace:admin');
Route::post('/admin/people-finding/{project}/{id}/status', [\App\Http\Controllers\PeopleFindingAdmin::class, 'move'])
    ->where('project', '[a-z0-9][a-z0-9-]{0,63}')->whereNumber('id')->name('admin.people-finding.move')->middleware('workspace:admin');
// A contract sender's email address (owner, 2026-10-21): ADMINS ONLY, read through the api's
// one reader (routers/page_reports.py). The messages themselves are triaged in the Workspace
// queue page-reports since 2026-10-30; the old page 301s there.
Route::get('/admin/reports/{id}/reply-to', [\App\Http\Controllers\ReportsAdmin::class, 'replyTo'])
    ->whereNumber('id')->name('admin.reports.reply-to')->middleware('workspace:admin');
Route::get('/admin/contract-messages', [\App\Http\Controllers\ReportsAdmin::class, 'moved'])
    ->name('admin.contract-messages')->middleware('workspace:admin');
// The org register moved to the Databook Ops site (owner, 2026-11-24): its old addresses 301
// there, query string kept. Its writes moved with the pages (only their own forms posted here).
Route::get('/admin/orgs', fn () => redirect(route('maintenance.org-register')
        . (request()->getQueryString() ? '?' . request()->getQueryString() : ''), 301));
Route::get('/admin/orgs/{id}', fn ($id) => redirect()->route('maintenance.org-register.edit', ['id' => $id], 301))
    ->where('id', '[0-9]+');

// The Data Health page's (/about/data) two check buttons: a signed-in admin, and
// the api checks the same person again (routers/pipeline_admin.py). {table} is a
// Postgres identifier and nothing else.
Route::post('/admin/data-health/check', [\App\Http\Controllers\DataHealthAdmin::class, 'checkAll'])
    ->name('admin.data-health.check')->middleware('workspace:admin');
Route::post('/admin/data-health/check/{table}', [\App\Http\Controllers\DataHealthAdmin::class, 'checkOne'])
    ->where('table', '[a-z][a-z0-9_]{0,62}')->name('admin.data-health.check-one')->middleware('workspace:admin');

// The follow emails: each rendered with sample data, its Resend tag, and how many went in 7 and
// 30 days (FollowEmailsAdmin; owner, 2026-11-25). Admin only.
Route::get('/admin/emails', [\App\Http\Controllers\FollowEmailsAdmin::class, 'index'])
    ->name('admin.emails')->middleware('workspace:admin');

// Access: every review queue, the role that works it, who holds it, and how each
// role must sign in (owner, 2026-10-02). Admin only; 404 while identity is off.
Route::get('/admin/access', [\App\Http\Controllers\AccessAdmin::class, 'index'])
    ->name('admin.access')->middleware('workspace:admin');

// Where a Digital Services vendor is headquartered: the review queue (owner,
// 2026-10-02). The `vendor-review` grant, or admin (RequireWorkspaceRole::holds);
// the api checks the same grant (api/routers/vendor_hq_review.py). {key} is a
// PASSPort supplier id or name:<A-Z0-9>, the api's own key, and nothing else.
Route::get('/admin/vendor-hq', [\App\Http\Controllers\VendorHqReview::class, 'index'])
    ->name('admin.vendor-hq')->middleware('workspace:vendor-review');
Route::post('/admin/vendor-hq/{key}/decision', [\App\Http\Controllers\VendorHqReview::class, 'decide'])
    ->where('key', '(?:[0-9]+|name:[A-Z0-9]+)')->name('admin.vendor-hq.decide')->middleware('workspace:vendor-review');

// The curation review app — Phase 1 of docs/REVIEW-APP-SCOPE.md.
//
// ⚠ Gated by nginx basic auth on /review/, exactly as /admin/ is: these pages
// show UNREVIEWED model output naming City programs and assigning them money,
// and #146's rule is that such rows never render publicly. The origin gate is
// what makes serving them safe; api/tests/test_review_ui.py pins the block.
//
// ⚠ The item route is declared with a constrained {item} rather than a bare
// wildcard so a future /review/{queue}/export cannot arrive as an item id —
// the same trap /admin/orgs/vocabulary already documents above.
Route::get('/review', [\App\Http\Controllers\Review::class, 'index'])->name('review')->middleware('workspace:reviewer');
// One glossary (docs/ONE-MENU-PLAN.md step 3): the review terms are /glossary's now. ⚠ Declared
// BEFORE the {queue} route or /review/glossary arrives as a queue name.
Route::get('/review/glossary', fn () => redirect(\App\Custom\WorkspaceMoves::glossary(), 301));
// The Digital Services Workspace (docs/OPPORTUNITIES-PLAN.md §4.4, step 6): TWO tasks.
//  - Opportunities: one queue of the renewals and upcoming technology solicitations (the
//    planning window first, then by decision date), one dossier per entry, one form (the
//    entry's "Add to this entry"). It replaced Renewal review and Upcoming solicitations.
//  - Open-source and AI-coding assessments: it replaced Open-source alternatives and
//    License replacements, and holds the data queues that judge each product line or
//    publisher (/review/{queue}).
// ⚠ Declared BEFORE /review/{queue} and /review/{queue}/{item}, or "opportunities" arrives
// as a queue name and "opportunities/export" as an item.
Route::get('/review/opportunities', [\App\Http\Controllers\OpportunitiesWorkspace::class, 'index'])
    ->name('review.opportunities')->middleware('workspace:person');
// The renewal entries' CSV, with the old queue's filters (it reads the queue itself).
Route::get('/review/opportunities/export', [ProcurementController::class, 'digitalReformReviewExport'])
    ->name('review.opportunities.export')->middleware('workspace:person');
Route::get('/review/opportunities/{kind}/{id}', [\App\Http\Controllers\OpportunitiesWorkspace::class, 'show'])
    ->where(['kind' => 'renewal|upcoming', 'id' => \App\Custom\OpportunityPage::ID])
    ->name('review.opportunity')->middleware('workspace:person');
Route::get('/review/assessments', [\App\Http\Controllers\AssessmentsWorkspace::class, 'index'])
    ->name('review.assessments')->middleware('workspace:person');
// The four old tasks' pages 301 to the new ones, the item and the filters carried
// (App\Custom\WorkspaceMoves owns the map; test_opportunities_workspace.py and
// site_consistency check every one). The names stay: public pages link through them
// (RenewalQueue), and a 301 keeps every shared link working.
Route::get('/review/renewals', fn () => redirect(\App\Custom\WorkspaceMoves::renewals(request()->query()), 301))
    ->name('review.renewals');
Route::get('/review/open-source', fn () => redirect(\App\Custom\WorkspaceMoves::assessments(), 301))
    ->name('review.open-source');
Route::get('/review/renewals/export', fn () => redirect(\App\Custom\WorkspaceMoves::export(request()->query()), 301))
    ->name('review.renewals.export');
Route::get('/review/renewals/{contract}', fn (string $contract) => redirect(\App\Custom\WorkspaceMoves::renewal($contract), 301))
    ->where('contract', '[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}')
    ->name('review.renewals.contract');
// Research on a renewal from Ask (the chat page saves an answer as evidence, or says a
// question was not useful) and removing evidence from the dossier: actions, not pages, so
// they keep their addresses. POST, so the web group's CSRF check applies.
Route::post('/review/renewals/{contract}/evidence', [ProcurementController::class, 'digitalReformReviewEvidence'])
    ->where('contract', '[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}')
    ->name('review.renewals.evidence')->middleware('workspace:person');
Route::post('/review/renewals/{contract}/evidence/{evidence}/remove', [ProcurementController::class, 'digitalReformReviewEvidenceRemove'])
    ->where(['contract' => '[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}', 'evidence' => '[0-9]{1,10}'])
    ->name('review.renewals.evidence.remove')->middleware('workspace:person');
Route::post('/review/renewals/{contract}/feedback', [ProcurementController::class, 'digitalReformReviewFeedback'])
    ->where('contract', '[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}')
    ->name('review.renewals.feedback')->middleware('workspace:person');
// Data health: every dataset's freshness, for anyone signed in (owner, 2026-10-07; was
// public at /about/data). Its check buttons stay admin-only (DataHealthAdmin).
// Its Workspace address (2026-10-07 to 11-04) 301s to the Ops site's page, for anyone: the
// page there decides who may read it.
Route::get('/review/data-health', fn () => redirect()->route('maintenance.data-health', request()->query(), 301))
    ->name('review.data-health');
// Moderating volunteer opinions (plan §5.3). Before {queue} for the same reason.
// Ask Databook eval runs (owner, 2026-10-09; EvalRuns): Databook Maintenance. Read-only; the api
// lets only `evals` reviewers and admins read them. Before /review/{queue}, which would read
// "evals" as a queue.
Route::get('/review/evals', [\App\Http\Controllers\EvalRuns::class, 'index'])->name('review.evals')->middleware('workspace:person');
Route::get('/review/evals/compare', [\App\Http\Controllers\EvalRuns::class, 'compare'])->name('review.evals.compare')->middleware('workspace:person');
// Phases 2-3 (EvalRuns): Check the judge and Test questions. Writes go to the api as the
// signed-in person, which enforces the evals reviewer grant and the second sign-off.
Route::get('/review/evals/judge', [\App\Http\Controllers\EvalRuns::class, 'judge'])->name('review.evals.judge')->middleware('workspace:person');
Route::post('/review/evals/judge/{run}/{qid}', [\App\Http\Controllers\EvalRuns::class, 'judgeCheck'])
    ->where(['run' => '[0-9]{1,18}', 'qid' => '[A-Z][0-9]{2,3}'])->name('review.evals.judge.check')->middleware('workspace:person');
Route::get('/review/evals/questions', [\App\Http\Controllers\EvalRuns::class, 'questions'])->name('review.evals.questions')->middleware('workspace:person');
Route::post('/review/evals/proposals', [\App\Http\Controllers\EvalRuns::class, 'propose'])->name('review.evals.propose')->middleware('workspace:person');
Route::post('/review/evals/proposals/approve-batch', [\App\Http\Controllers\EvalRuns::class, 'approveBatch'])->name('review.evals.proposal.approve_batch')->middleware('workspace:person');
Route::post('/review/evals/proposals/{id}/{action}', [\App\Http\Controllers\EvalRuns::class, 'decideProposal'])
    ->where(['id' => '[0-9]{1,18}', 'action' => 'approve|reject|withdraw'])->name('review.evals.proposal.decide')->middleware('workspace:person');
// The old Upcoming solicitations pages 301 into Opportunities (WorkspaceMoves). Before
// /review/{queue} and /review/{queue}/{item}, which would otherwise read "solicitations"
// as a queue and an EPIN as an item.
Route::get('/review/solicitations', fn () => redirect(\App\Custom\WorkspaceMoves::solicitations(), 301))
    ->name('review.solicitations');
Route::get('/review/solicitations/{epin}', fn (string $epin) => redirect(\App\Custom\WorkspaceMoves::solicitation($epin), 301))
    ->where('epin', '[0-9A-Za-z]{6,20}')->name('review.solicitations.show');
// Research on a brief from Ask (save an answer as evidence; JSON from the chat page), and
// removing it from the dossier: actions, not pages. The api checks the volunteer grant.
Route::post('/review/solicitations/{epin}/evidence', [\App\Http\Controllers\SolicitationBriefs::class, 'saveEvidence'])
    ->where('epin', '[0-9A-Za-z]{6,20}')->name('review.solicitations.evidence')->middleware('workspace:person');
Route::post('/review/solicitations/{epin}/evidence/{evidence}/remove', [\App\Http\Controllers\SolicitationBriefs::class, 'removeEvidence'])
    ->where(['epin' => '[0-9A-Za-z]{6,20}', 'evidence' => '[0-9]{1,10}'])->name('review.solicitations.evidence.remove')->middleware('workspace:person');
// Before /review/{queue}, which would otherwise take "moderation" for a queue's name.
// Moderation is no section since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §2): a 302, an admin
// to /admin/moderation, anyone else to their projects.
Route::get('/review/moderation', [\App\Http\Controllers\WorkspaceHub::class, 'moderation'])->name('review.moderation')->middleware('workspace:person');
Route::get('/review/opinions', [\App\Http\Controllers\Review::class, 'opinions'])->name('review.opinions')->middleware('workspace:reviewer');
Route::post('/review/opinions/{action}', [\App\Http\Controllers\Review::class, 'moderateOpinions'])
	->where('action', 'void|restore')->name('review.opinions.moderate')->middleware('workspace:reviewer');
// Suspending one person's commenting on a project site (phase 2). Before `/review/{queue}/{item}`,
// which would take `site-comments/people` as an item of the site-comments queue.
Route::get('/review/site-comments/people', [\App\Http\Controllers\SiteModeration::class, 'people'])
    ->name('review.site-people')->middleware('workspace:reviewer');
Route::post('/review/site-comments/people/{action}', [\App\Http\Controllers\SiteModeration::class, 'act'])
    ->where('action', 'suspend|lift')->name('review.site-people.act')->middleware('workspace:reviewer');
Route::get('/review/{queue}', [\App\Http\Controllers\Review::class, 'queue'])
	->where('queue', '[a-z0-9\-]+')->name('review.queue')->middleware('workspace:volunteer');
Route::get('/review/{queue}/{item}', [\App\Http\Controllers\Review::class, 'item'])
	->where(['queue' => '[a-z0-9\-]+', 'item' => '[^/]+'])->name('review.item')->middleware('workspace:volunteer');
// A volunteer's answer to a data task (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2);
// the api decides which queues are open to them. Declared before the decide route.
Route::post('/review/{queue}/{item}/answer', [\App\Http\Controllers\Review::class, 'answer'])
	->where(['queue' => '[a-z0-9\-]+', 'item' => '[^/]+'])->name('review.answer')->middleware('workspace:volunteer');
Route::post('/review/{queue}/{item}', [\App\Http\Controllers\Review::class, 'decide'])
	->where(['queue' => '[a-z0-9\-]+', 'item' => '[^/]+'])->name('review.decide')->middleware('workspace:reviewer');
Route::post('/review/{queue}/{item}/links', [\App\Http\Controllers\Review::class, 'addLink'])
	->where(['queue' => '[a-z0-9\-]+', 'item' => '[^/]+'])->name('review.link')->middleware('workspace:reviewer');
Route::post('/review/{queue}/{item}/links/{link}/delete', [\App\Http\Controllers\Review::class, 'deleteLink'])
	->where(['queue' => '[a-z0-9\-]+', 'item' => '[^/]+', 'link' => '[0-9]+'])->name('review.unlink')->middleware('workspace:reviewer');
Route::post('/review/{queue}/{item}/links/{link}/source', [\App\Http\Controllers\Review::class, 'flagLink'])
	->where(['queue' => '[a-z0-9\-]+', 'item' => '[^/]+', 'link' => '[0-9]+'])->name('review.linksource')->middleware('workspace:reviewer');

// The Styleguide moved to the Ops site (owner, 2026-11-09): each old address 301s to its page there.
Route::get('/styleguide', fn () => redirect()->route('maintenance.styleguide', [], 301));
Route::get('/styleguide/components', fn () => redirect()->route('maintenance.styleguide.components', [], 301));
Route::get('/styleguide/provenance', fn () => redirect()->route('maintenance.styleguide.provenance', [], 301));
Route::get('/mcp', function () {
    return view('mcp', ['pagetitle' => 'MCP server for NYC government data']);
})->name('mcp');

Route::get('/blog', [\App\Http\Controllers\Articles::class, 'index'])->name('blog');
Route::get('/articles/{slug}', [\App\Http\Controllers\Articles::class, 'show'])->name('article');
// The section's home, an overview (owner, 2026-10-29). An old link with a query string
// (a filter of the agencies list it used to redirect to) still goes there.
Route::get('/organizations', function (\Illuminate\Http\Request $r) {
    $qs = $r->getQueryString();
    return $qs ? redirect('/organizations/agencies?' . $qs) : app()->call([app(Organizations::class), 'overview']);
})->name('orgs');
Route::get('/organizations/agencies', [Organizations::class, 'orgsAgencies'])->name('orgsAgencies');
Route::get('/organizations/directory', function () { return redirect(route('orgs')); });
Route::get('/organizations/chart', [Organizations::class, 'orgsChart'])->name('orgsChart');
Route::get('/organizations/chart/{id}', [Organizations::class, 'orgsChart'])->name('orgsChartFocus');
Route::get('/organizations/all', [Organizations::class, 'orgsAll'])->name('orgsAll');
Route::get('/organizations/all/{req}', [Organizations::class, 'orgsAll'])->name('orgsAllReq');

Route::get('/organization/{id}', [Organizations::class, 'orgAbout'])->name('orgProfileDepr');
Route::get('/o/{id}-{orgslug}', [Organizations::class, 'orgAbout'])->name('orgProfile');
Route::get('/o/{id}-{orgslug}/projects', [Organizations::class, 'orgProjectSection'])->name('orgProjectSection');
Route::get('/organizations/{id}/events.ics', [Organizations::class, 'ical'])->name('orgIcalEvents');
Route::get('/organizations/{id}/news.rss', [Organizations::class, 'rss'])->name('orgRSSNews');
Route::get('/o/{id}-{orgslug}/notices/{subsection}', function ($id, $orgslug, $subsection) {
    return redirect(route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => $subsection]));
})->name('orgNoticeSection');
Route::get('/o/{id}-{orgslug}/{section}', [Organizations::class, 'orgSection'])->name('orgSection');
// The web-estate security posture moved into the Workspace, for admins only (owner,
// 2026-10-07): /admin/security/{id}. The old public spellings (and their pre-10-01
// form) 301 there; the admin gate, not nginx, now decides who reads it.
Route::get('/o/{id}-{orgslug}/digital/security', function ($id) {
    return redirect()->route('maintenance.security.show', ['id' => $id], 301);
})->where('id', '[0-9]+');
Route::get('/o/{id}-{orgslug}/digital-services/security', function ($id) {
    return redirect()->route('maintenance.security.show', ['id' => $id], 301);
})->where('id', '[0-9]+');
// One web-estate host, under the org it is attributed to (owner, 2026-10-01).
// Public fields only; the posture stays on the gated subpage above.
Route::get('/o/{id}-{orgslug}/digital/estate', function ($id, $orgslug) {
    return redirect(route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'digital']) . '#web-estate', 301);
});
Route::get('/o/{id}-{orgslug}/digital/estate/{host}', [Organizations::class, 'orgDigitalHost'])
    ->where('host', '[A-Za-z0-9.-]+')->name('orgDigitalHost');
Route::get('/o/{id}-{orgslug}/p/{prjId}-{prjslug}', function ($id, $prjId, $prjslug) {
    return redirect(route('project', ['prjId' => $prjId, 'prjslug' => $prjslug]));
})->name('orgProject');
Route::get('/p/{prjId}_{prjslug}', [Organizations::class, 'project'])->name('project');
// Support ID-only URLs without slug (e.g., /p/PW193ELV)
Route::get('/p/{prjId}', [Organizations::class, 'project'])->name('project-id-only')
    ->where('prjId', '[A-Za-z0-9\-]+');
// Support dash-separated URLs (redirect to underscore version)
Route::get('/p/{prjId}-{prjslug}', function ($prjId, $prjslug) {
    return redirect(route('project', ['prjId' => $prjId, 'prjslug' => $prjslug] + request()->query()), 301);
});
// Legacy capital-archive project URLs → redirect to /p/
Route::get('/capital-archive/p/{prjId}_{prjslug}', function ($prjId, $prjslug) {
    return redirect(route('project', ['prjId' => $prjId, 'prjslug' => $prjslug]), 301);
});

// Every menu page, organization and public project site (robots.txt names it).
Route::get('/sitemap.xml', [\App\Http\Controllers\Sitemap::class, 'show'])->name('sitemap');

// /orgChartsXHR/{id}/{section} is gone (review 2026-11-14 H2): nothing called it, and it printed its raw {id} into a script.



Route::get('/districts', [Districts::class, 'main'])->name('districts');
// ONE route for every type (Laravel keys routes by URI): the four original types' map presets, and the
// other types' index pages (DistrictPage::index; the Districts submenu, owner 2026-11-12).
Route::get('/districts/{type}', function ($type) {
    if (!in_array($type, \App\Custom\DistrictName::LEGACY, true))
        return app(\App\Http\Controllers\DistrictPage::class)->index($type);
    return app(Districts::class)->main($type);
})->where('type', \App\Custom\DistrictName::pagesPattern())->name('districtsPresetType');
// Landing section comes from DistDatasets, never a literal here: 'projects'
// does not exist for sd, so hardcoding it 404'd every school-district URL that
// named no section. See DistDatasets::defaultSection().
// ⚠⚠ THE ID/SLUG SEPARATOR IS `_`, NOT `-`, AND THAT IS NOT COSMETIC.
// `{id}` compiles to a LAZY match, so on `/d/nta-Tribeca-Civic Center-district`
// it stopped at the first hyphen and the controller received `Tribeca`. **103 of
// the 255 NTA names carry a hyphen** — Tribeca-Civic Center,
// Downtown Brooklyn-DUMBO-Boerum Hill — so 40% of neighbourhood districts
// resolved to a name that does not exist and rendered an empty page.
// ⚠ This is the same fix `/p/{prjId}_{prjslug}` already uses, for the same
// reason: project ids contain hyphens too (`HED-545`). An underscore cannot
// appear in an NTA name or a slug, so the split is unambiguous by construction
// rather than by luck about the data.
// ⚠ Every link is generated through `route('districtsPreset', …)`, so they all
// move together; the legacy hyphen routes below keep old links working.
// ⚠ ONE route for every district type (2026-11-12): Laravel keys routes by URI, so a second route with this
// URI and another type pattern silently REPLACES the first. The four original types redirect to their
// landing section, as always; the other 12 (Phase 3 of docs/MAP-CONVERGENCE-PLAN.md) are DistrictPage's.
// Every redirect a map panel can reach keeps the query string: a map's expanded panel loads the profile with
// ?embed=map, and a redirect that dropped it drew the whole site inside the panel (test_map_embed_redirects).
Route::get('/d/{type}-{id}_{dslug}', function ($type, $id, $dslug) {
    if (!in_array($type, \App\Custom\DistrictName::LEGACY, true))
        return app(\App\Http\Controllers\DistrictPage::class)->show($type, $id, $dslug);
    return redirect(route('districtsPreset', ['type' => $type, 'id' => $id, 'dslug' => $dslug, 'section' => (new DistDatasets())->defaultSection($type)] + request()->query()));
})->where(['type' => \App\Custom\DistrictName::pagesPattern(), 'id' => '[A-Za-z0-9.-]+'])->name('district');
Route::get('/d/{type}-{id}_{dslug}/{section}', [Districts::class, 'main'])->where(['type' => \App\Custom\DistrictName::legacyPattern(), 'id' => '[A-Za-z0-9.-]+'])->name('districtsPreset');

// ⚠ LEGACY hyphen shape, kept so existing links and bookmarks still resolve.
// Constrained to NUMERIC ids: cd/cc/sd are numbers and were never ambiguous,
// while an nta name is exactly the case the lazy match got wrong. Leaving nta on
// this pattern would keep silently truncating it.
Route::get('/d/{type}-{id}-{dslug}', function ($type, $id, $dslug) {
    return redirect(route('district', ['type' => $type, 'id' => $id, 'dslug' => $dslug] + request()->query()));
})->where(['type' => \App\Custom\DistrictName::legacyPattern(), 'id' => '[0-9]+'])->name('districtLegacy');
Route::get('/d/{type}-{id}-{dslug}/{section}', [Districts::class, 'main'])
    ->where(['type' => \App\Custom\DistrictName::legacyPattern(), 'id' => '[0-9]+'])->name('districtsPresetLegacy');
Route::get('/districtXHR/{type}/{id}/projects', [Districts::class, 'projectSectionXHR'])->where('id', '[A-Za-z0-9.-]+')->name('distProjectSection');
Route::get('/districtXHR/{type}/{id}/{section}', [Districts::class, 'sectionXHR'])->where('id', '[A-Za-z0-9.-]+')->name('distSection');


Route::get('/schools', [Districts::class, 'schools'])->name('schools');
Route::get('/s/{code}-{slug}', function ($code, $slug) {
    return redirect(route('schoolSection', ['code' => $code, 'slug' => $slug, 'section' => 'enrollment'] + request()->query()));
})->name('school');
Route::get('/s/{code}-{slug}/{section}', [Districts::class, 'schoolSection'])->name('schoolSection');

// The city map (owner, 2026-11-12; handoffs/MAP-NAV-OPTIONS-2026-11.md): signed in only for now.
// /maps: the overview, and each other map its own page beside it (owner, 2026-11-18; signed in, all of them).
// The route NAMES stay 'map' and 'map.capital', so every link built with route() follows the address.
Route::get('/maps', [\App\Http\Controllers\MapPage::class, 'show'])->name('map')->middleware('workspace:person');
Route::get('/maps/capital-planning', [\App\Http\Controllers\MapPage::class, 'capitalPlanning'])->name('map.capital')->middleware('workspace:person');
Route::get('/maps/city-facilities', [\App\Http\Controllers\MapPage::class, 'cityFacilities'])->name('map.facilities')->middleware('workspace:person');
Route::get('/maps/city-council', [\App\Http\Controllers\MapPage::class, 'cityCouncil'])->name('map.council')->middleware('workspace:person');
Route::get('/maps/housing-development', [\App\Http\Controllers\MapPage::class, 'housingDevelopment'])->name('map.housing')->middleware('workspace:person');
Route::get('/maps/buildings-lots', [\App\Http\Controllers\MapPage::class, 'buildingsLots'])->name('map.lots')->middleware('workspace:person');
Route::get('/maps/schools', [\App\Http\Controllers\MapPage::class, 'schools'])->name('map.schools')->middleware('workspace:person');
Route::get('/maps/public-safety', [\App\Http\Controllers\MapPage::class, 'publicSafety'])->name('map.safety')->middleware('workspace:person');
Route::get('/maps/flood', [\App\Http\Controllers\MapPage::class, 'flood'])->name('map.flood')->middleware('workspace:person');
// /map was the overview's address until 2026-11-18: links and bookmarks keep working, query and all (a
// #position is the browser's and survives a redirect on its own).
Route::get('/map', fn (\Illuminate\Http\Request $r) => redirect()->to(route('map') . ($r->getQueryString() ? '?' . $r->getQueryString() : ''), 301));

// Building profiles (map convergence Phase 2, docs/MAP-CONVERGENCE-PLAN.md): the
// map's /building/{bin} rebuilt on Databook's design system and cross-links. A BIN is
// 7 digits; anything else never reaches the controller.
Route::get('/building/{bin}', [Buildings::class, 'show'])->where('bin', '[0-9]{7}')->name('building');
// A facility (City Planning's Facilities Database; Following plan §6d): its record, building, capital work, Follow.
Route::get('/facility/{uid}', [\App\Http\Controllers\Facility::class, 'show'])->where('uid', '[0-9A-Za-z_-]{6,64}')->name('facility');
Route::get('/building/{bin}/records/{table}', [Buildings::class, 'records'])
    ->where(['bin' => '[0-9]{7}', 'table' => '[a-z0-9_]+'])->name('buildingRecords');
// Owner portfolios (Phase 2): by the BBL (10 digits) of any building in the portfolio.
Route::get('/owner/{bbl}', [Buildings::class, 'owner'])->where('bbl', '[0-9]{10}')->name('owner');
Route::get('/owner/{bbl}/trend', [Buildings::class, 'ownerTrend'])->where('bbl', '[0-9]{10}')->name('ownerTrend');
// Management portfolios (owner, 2026-12-04: who MANAGES, apart from who owns): by the BBL of any building in one.
Route::get('/manager/{bbl}', [Buildings::class, 'management'])->where('bbl', '[0-9]{10}')->name('management');
Route::get('/manager/{bbl}/trend', [Buildings::class, 'managementTrend'])->where('bbl', '[0-9]{10}')->name('managementTrend');
Route::get('/schoolsXHR/geojson', [Districts::class, 'schoolsGeoJson'])->name('schoolsGeoJson');



// Legacy capital-archive URLs → redirect to /projects/ equivalents
Route::get('/capital-archive', function () { return redirect(route('capital'), 301); });
Route::get('/capital-archive/projects', function () { return redirect(route('projects'), 301); });
Route::get('/capital-archive/project-types/{tslug?}', function ($tslug = null) { return $tslug ? redirect(route('prjType', ['tslug' => $tslug]), 301) : redirect(route('prjTypes'), 301); });
Route::get('/capital-archive/categories/{cslug?}', function ($cslug = null) { return $cslug ? redirect(route('prjStratCategory', ['cslug' => $cslug]), 301) : redirect(route('prjCategories'), 301); });
Route::get('/capital-archive/budget-lines/{blcode?}', function ($blcode = null) { return $blcode ? redirect(route('budgetLine', ['blcode' => $blcode]), 301) : redirect(route('budgetLines'), 301); });
Route::get('/capital-archive/commitments', function () { return redirect(route('prjCommitments'), 301); });

Route::get('/capital/minor-projects', [Projects::class, 'mProjects'])->name('mProjects');
Route::get('/capital/minor-projects/{maprojid}', [Projects::class, 'mProject'])->name('mProject');


Route::get('/projects', [Projects::class, 'projects'])->name('projects');
// ⚠ Renamed /projects/capital -> /projects/about (owner request). The ROUTE
// NAME stays `capital` deliberately: eleven call sites and several guards
// resolve it by name, and churning the name would touch all of them to no
// visible end. The old URL 302s so existing links and bookmarks still land —
// the same convention the Digital Services reorg used.
Route::get('/projects/about', [Projects::class, 'main'])->name('capital');
Route::get('/projects/capital', function () {
    return redirect()->route('capital', request()->query(), 302);
});
Route::get('/projects/types', [Projects::class, 'prjTypes_a'])->name('prjTypes');
Route::get('/projects/types/{tslug}', [Projects::class, 'prjType_a'])->name('prjType');
Route::get('/projects/categories', [Projects::class, 'categories_a'])->name('prjCategories');
Route::get('/projects/categories/{cslug?}', [Projects::class, 'category_a'])->name('prjStratCategory');
Route::get('/projects/budget-lines', [Projects::class, 'budgetLines_a'])->name('budgetLines');
// ⚠⚠ DECLARED BEFORE `{blcode}`, and the order is load-bearing — the same trap
// the digital-services section already pins: a specific path declared AFTER a
// single-segment wildcard is swallowed by it. `/projects/budget-lines/families`
// would arrive as `blcode = "families"`.
Route::get('/projects/budget-lines/families/{fslug}', [Projects::class, 'budgetLineFamily_a'])->name('budgetLineFamily');
Route::get('/projects/budget-lines/{blcode}', [Projects::class, 'budgetLine_a'])->name('budgetLine');
Route::get('/projects/commitments', [Projects::class, 'commitments_a'])->name('prjCommitments');

// Backward compatibility redirects
Route::get('/capital', function () { return redirect(route('capital')); });
Route::get('/capital/projects', function () { return redirect(route('projects')); });
Route::get('/capital/project-types/{tslug?}', function ($tslug = null) { return $tslug ? redirect(route('prjType', ['tslug' => $tslug])) : redirect(route('prjTypes')); });
Route::get('/capital/categories/{cslug?}', function ($cslug = null) { return $cslug ? redirect(route('prjStratCategory', ['cslug' => $cslug])) : redirect(route('prjCategories')); });
Route::get('/capital/budget-lines/{blcode?}', function ($blcode = null) { return $blcode ? redirect(route('budgetLine', ['blcode' => $blcode])) : redirect(route('budgetLines')); });
Route::get('/capital/commitments', function () { return redirect(route('prjCommitments')); });



Route::get('/jobs-exams', function () {
    return view('jobs_exams', [
        'pagetitle' => 'NYC civil service exams',
        'breadcrumbs' => [[route('titles'), 'Titles'], [null, 'Exams']],
        // Databook's copies, never Socrata live (test_exam_schedule.py).
        'examsUrl' => \App\Custom\DatabookAPI::url('/get/exams'),
        'examsIcalUrl' => \App\Custom\DatabookAPI::url('/get/exams/calendar.ics'),
        'titlesUrl' => \App\Custom\DatabookAPI::url('/get/titles'),
        // The open and upcoming windows in the page's own HTML, for readers and crawlers that
        // run no script (App\Custom\ExamsNow); null when the api cannot answer.
        'examsNow' => \App\Custom\ExamsNow::get(),
    ]);
})->name('jobsExams');

// City employees: where a civil service title leads, from its spec's lines of promotion
// (docs/TITLE-EXPLORER-PLAN.md §8 item 5). Declared before nothing it could shadow.
Route::get('/jobs/from-my-title', [Titles::class, 'fromMyTitle'])->name('jobsFromTitle');
Route::get('/jobs', function () {
    return view('jobs', [
        'pagetitle' => 'NYC Jobs',
        'breadcrumbs' => [[null, 'NYC Jobs']],
        'jobsUrl' => \App\Custom\DatabookAPI::url('/get/jobs/all'),
        'examsUrl' => \App\Custom\DatabookAPI::url('/get/exams'),
        // Save a posting (FOLLOWING-EXPANSION-PLAN §3a J4): signed in only; the reader's saves.
        'savedPostings' => \App\Custom\DatabookAPI::userToken() !== null ? \App\Http\Controllers\SavedPostings::ids() : null,
        // The open postings in the page's own HTML, for readers and crawlers that run no script
        // (App\Custom\JobsNow, GET /get/jobs/open); null when the api cannot answer.
        'jobsNow' => \App\Custom\JobsNow::get(),
    ]);
})->name('jobs');
Route::post('/jobs/save', [\App\Http\Controllers\SavedPostings::class, 'toggle'])->name('jobs.save');


Route::get('/jobs-dashboard', function () {
    $sharedPath = '/var/shared/dashboard_data.json';
    $localPath = base_path('../dashboard_data.json');
    $jsonPath = file_exists($sharedPath) ? $sharedPath : $localPath;
    $data = file_exists($jsonPath) ? json_decode(file_get_contents($jsonPath), true) : null;
    return view('titles_overview', [
        'pagetitle' => 'NYC Jobs Dashboard',
        'breadcrumbs' => [[null, 'Jobs Dashboard']],
        'data' => $data,
        'jobsUrl' => \App\Custom\DatabookAPI::url('/get/jobs/all'),
        'examsUrl' => \App\Custom\DatabookAPI::url('/get/exams'),
        'titlesUrl' => \App\Custom\DatabookAPI::url('/get/titles'),
    ]);
})->name('jobsDashboard');

Route::get('/titles-overview', function () {
    return redirect('/jobs-dashboard', 301);
})->name('titlesOverview');

Route::get('/titles', [Titles::class, 'main'])->name('titles');
// AI helpers (docs/AI-HELPERS-PLAN.md): the job finder's box. Its plain search (no model, H0) is
// open to everyone; its AI run takes a one-time ticket (the api checks who may, and the caps) and
// streams from /chat/run like the site assistant. Declared before any /titles/{x}.
Route::post('/titles/by-work', [\App\Http\Controllers\Helpers::class, 'byWork'])->name('titles.byWork')
    ->middleware('throttle:60,1,titles-by-work');
Route::post('/helpers/{key}/ticket', [\App\Http\Controllers\Helpers::class, 'ticket'])
    ->where('key', '[a-z][a-z0-9-]{1,31}')->name('helpers.ticket')->middleware('throttle:30,1,helpers');
Route::post('/helpers/{key}/rate', [\App\Http\Controllers\Helpers::class, 'rate'])
    ->where('key', '[a-z][a-z0-9-]{1,31}')->name('helpers.rate')->middleware('throttle:60,1,helpers-rate');
// Titles side by side (docs/TITLE-EXPLORER-PLAN.md wireframe 3; ?codes=10251,10252, at most four).
Route::get('/titles/compare', [Titles::class, 'compare'])->name('titlesCompare');
// The first version of the titles analysis; its charts moved to the project site (2026-10-13).
Route::get('/title-stats', fn () => redirect()->route('civil-service.titles', [], 301))->name('titleStats');

// Legacy Routes (Long URL)
Route::get('/t/{id}-{tslug}', function ($id, $tslug) {
    return redirect(route('titleSectionLong', ['id' => $id, 'tslug' => $tslug, 'section' => 'overview']));
})->name('titleLong');
Route::get('/t/{id}-{tslug}/{section}', [Titles::class, 'section'])->name('titleSectionLong');

// New Routes (Short URL)
// Keeps the query (?from= leads the page's crumbs back to a project site: ProjectReturn).
Route::get('/t/{id}', function ($id) {
    return redirect(route('titleSection', ['id' => $id, 'section' => 'overview'] + request()->query()));
})->name('title');
Route::get('/t/{id}/{section}', [Titles::class, 'sectionShort'])->name('titleSection');


// The News page replaced the Notices dashboard (owner, 2026-12-07): everything the dashboard showed is on it.
// The notice lists (/notices/{section}) and the feeds stay where they are.
// The News section (owner, 2026-12-07; App\Http\Controllers\News): the front page and its views.
Route::get('/news', [\App\Http\Controllers\News::class, 'front'])->name('news');
Route::get('/news/all', [\App\Http\Controllers\News::class, 'all'])->name('news.all');
Route::get('/news/calendar', [\App\Http\Controllers\News::class, 'calendar'])->name('news.calendar');
Route::get('/news/council', [\App\Http\Controllers\News::class, 'council'])->name('news.council');
Route::get('/news/boards', [\App\Http\Controllers\News::class, 'boards'])->name('news.boards');
Route::get('/news/my-feed', [\App\Http\Controllers\News::class, 'myFeed'])->name('news.myfeed');
Route::get('/notices', fn () => redirect(route('news'), 301))->name('notices');
Route::get('/notices/events.ics', [Notices::class, 'ical'])->name('noticesIcalEvents');
Route::get('/notices/news.rss', [Notices::class, 'rss'])->name('noticesRSSNews');
Route::get('/notices/{section}', [Notices::class, 'section'])->name('noticesSection');


Route::get('/auctions', [Auctions::class, 'main'])->name('auctions');

Route::get('/council', function () {
    return view('council', ['pagetitle' => 'City Council Hearings']);
})->name('council');


// Global search — server-rendered results page. Federates entity types via the
// API's /get/search (one round-trip); see api/routers/search.py.
Route::get('/search', function (\Illuminate\Http\Request $request) {
	$q = trim((string) $request->query('q', ''));
	$data = ['query' => $q, 'total' => 0, 'groups' => []];
	// ⚠ A FAILED search is not "No results" (review M11, owner 2026-11-15). The api answers a
	// search whose queries failed with nothing found as a 503 (`incomplete`, no groups), and a
	// partial one as a 200 `incomplete`; reqOCE gives false when the api did not answer at all.
	// The page says which, and is not kept by anyone (`no-store`).
	$failed = false;
	if (mb_strlen($q) >= 2) {
		// reqOCE returns the full decoded JSON; req() would strip to ['rows'] only.
		$res = \App\Custom\DatabookAPI::reqOCE('/get/search?q=' . rawurlencode($q), 8);
		if (is_array($res) && isset($res['groups'])) {
			$data = $res;
		}
		$failed = !is_array($res) || !isset($res['groups']) || !empty($res['incomplete']);
		// A contract number, PIN or title code that names exactly one page goes straight
		// to it (2026-10-27: people typed contract ids and got nothing). Our own paths only.
		$exact = array_values(array_filter($res['exact'] ?? [], fn ($e) => is_string($e['url'] ?? null) && str_starts_with($e['url'], '/')));
		if (count($exact) === 1)
			return redirect($exact[0]['url'], 302);
	}
	$page = response()->view('search', [
		'q' => $q,
		'data' => $data,
		'failed' => $failed,
		'pagetitle' => ($q !== '' ? "Search: {$q}" : 'Search'),
		'noindex' => true,
	]);
	return $failed ? $page->header('Cache-Control', 'no-store') : $page;
})->name('search');

// Navbar typeahead — JSON proxy to the API's lightweight suggest endpoint.
// Proxied (not browser→API direct) so the bearer key stays server-side.
Route::get('/search/suggest', function (\Illuminate\Http\Request $request) {
	$q = trim((string) $request->query('q', ''));
	$out = ['query' => $q, 'suggestions' => []];
	$failed = false;
	if (mb_strlen($q) >= 2) {
		$res = \App\Custom\DatabookAPI::reqOCE('/get/search/suggest?q=' . rawurlencode($q), 3);
		if (is_array($res) && isset($res['suggestions'])) {
			$out = $res;
		}
		// A failed or partial typeahead is not kept by the browser either (review M11).
		$failed = !is_array($res) || !isset($res['suggestions']) || !empty($res['incomplete']);
	}
	return response()->json($out)
		->header('Cache-Control', $failed ? 'no-store' : 'private, max-age=30');
})->name('search.suggest');

Route::get('/people', [People::class, 'main'])->name('people');
Route::get('/people/search/{req}', function ($req) {
	return redirect(route('peopleSearchTbl', ['req' => $req, 'tbl' => 'all']));
})->name('peopleSearch');
Route::get('/people/search/{req}/{tbl}', [People::class, 'search'])->name('peopleSearchTbl');
Route::get('/people/{id}-{slug}', [People::class, 'person'])->name('peoplePerson');


# Procurement
Route::get('/procurement', [ProcurementController::class, 'index'])->name('procurement.index');
Route::get('/procurement/vendors', [ProcurementController::class, 'vendors'])->name('procurement.vendors');
Route::get('/procurement/vendor/{id}', [ProcurementController::class, 'vendorProfile'])->name('procurement.vendor');
Route::get('/procurement/agencies', [ProcurementController::class, 'agencies'])->name('procurement.agencies');
Route::get('/procurement/contracts', [ProcurementController::class, 'contracts'])->name('procurement.contracts');
Route::get('/procurement/contract/{id}', [ProcurementController::class, 'contractProfile'])->name('procurement.contract');
// "Share more information about this contract" (owner, 2026-10-21): anyone, signed out.
// The api verifies the Turnstile token and holds the rate limits (routers/page_reports.py);
// the messages are triaged in the Workspace queue page-reports. A POST: never edge-cached.
Route::post('/procurement/contract/{id}/share', [\App\Http\Controllers\ContractShare::class, 'store'])
    ->where('id', '[A-Za-z0-9][A-Za-z0-9-]{0,63}')->name('procurement.contract.share');
// Following (docs/FOLLOWING-PLAN.md §5; owner 2026-10-27, 2026-11-08): signed in, one click; signed
// out, an email and Turnstile, then a confirmation button. The api holds every check, the rate
// limits and the store (routers/follows.py). POSTs and personal links: never edge-cached.
Route::post('/follow', [\App\Http\Controllers\Follow::class, 'store'])->name('follow.any');
Route::post('/t/{id}/follow', [\App\Http\Controllers\Follow::class, 'title'])
    ->where('id', '[0-9A-Za-z]{1,5}')->name('follow.store');
Route::get('/follow/confirm/{token}', [\App\Http\Controllers\Follow::class, 'confirm'])
    ->where('token', '[A-Za-z0-9_-]{10,200}')->name('follow.confirm');      // a button only: a mail scanner's GET confirms nothing
Route::post('/follow/confirm/{token}', [\App\Http\Controllers\Follow::class, 'confirmPost'])
    ->where('token', '[A-Za-z0-9_-]{10,200}')->name('follow.confirm.post');
Route::get('/follow/off/{id}/{sig}', [\App\Http\Controllers\Follow::class, 'offForm'])
    ->whereNumber('id')->where('sig', '[0-9a-f]{8,64}')->name('follow.off.form');
Route::post('/follow/off/{id}/{sig}', [\App\Http\Controllers\Follow::class, 'off'])
    ->whereNumber('id')->where('sig', '[0-9a-f]{8,64}')->name('follow.off');
// The stop link in title emails sent before the follow store (2026-10-27 to 11-09).
Route::get('/follow/stop/{id}/{sig}', [\App\Http\Controllers\Follow::class, 'stopForm'])
    ->whereNumber('id')->where('sig', '[0-9a-f]{8,64}')->name('follow.stop.form');
Route::post('/follow/stop/{id}/{sig}', [\App\Http\Controllers\Follow::class, 'stop'])
    ->whereNumber('id')->where('sig', '[0-9a-f]{8,64}')->name('follow.stop');
Route::get('/follow/stop-all/{h}/{sig}', [\App\Http\Controllers\Follow::class, 'stopAllForm'])
    ->where('h', '[0-9a-f]{16,80}')->where('sig', '[0-9a-f]{8,64}')->name('follow.stopall.form');
Route::post('/follow/stop-all/{h}/{sig}', [\App\Http\Controllers\Follow::class, 'stopAll'])
    ->where('h', '[0-9a-f]{16,80}')->where('sig', '[0-9a-f]{8,64}')->name('follow.stopall');
// The weekly postings summary's one-click links (J-migrate, docs/FOLLOWING-EXPANSION-PLAN.md §3a):
// a button page on GET (a mail scanner opens every link), the change on POST.
Route::get('/follow/postings/{id}/{action}/{sig}', [\App\Http\Controllers\Follow::class, 'postingsForm'])
    ->whereNumber('id')->where('action', 'stop|daily')->where('sig', '[0-9a-f]{8,64}')->name('follow.postings.form');
Route::post('/follow/postings/{id}/{action}/{sig}', [\App\Http\Controllers\Follow::class, 'postings'])
    ->whereNumber('id')->where('action', 'stop|daily')->where('sig', '[0-9a-f]{8,64}')->name('follow.postings');
Route::get('/follow/manage/{h}/{sig}', [\App\Http\Controllers\Follow::class, 'manage'])
    ->where('h', '[0-9a-f]{16,80}')->where('sig', '[0-9a-f]{8,64}')->name('follow.manage');
Route::post('/follow/manage/{h}/{sig}', [\App\Http\Controllers\Follow::class, 'manageSave'])
    ->where('h', '[0-9a-f]{16,80}')->where('sig', '[0-9a-f]{8,64}')->name('follow.manage.save');
// Atom feeds: a title's news, and one list's (public facts only; FOLLOWING-PLAN §5.4a).
Route::get('/feeds/title/{code}.atom', [\App\Http\Controllers\Follow::class, 'feed'])
    ->where('code', '[0-9A-Za-z]{1,5}')->name('feed.title');
Route::get('/feeds/title/{code}/list/{exam}.atom', [\App\Http\Controllers\Follow::class, 'feed'])
    ->where('code', '[0-9A-Za-z]{1,5}')->where('exam', '[0-9A-Za-z]{1,8}')->name('feed.list');
Route::get('/feeds/contracts/{id}.atom', [\App\Http\Controllers\Follow::class, 'contractFeed'])
    ->where('id', '[0-9A-Za-z][0-9A-Za-z-]{4,39}')->name('feed.contract');
Route::get('/feeds/solicitations.atom', [\App\Http\Controllers\Follow::class, 'solicitationsFeed'])->name('feed.solicitations');
// A capital project's and a district's news (docs/FOLLOWING-EXPANSION-PLAN.md §4, §8.2). An FMS id with a `/` has no feed.
Route::get('/feeds/capital/{agency}/{fms}.atom', [\App\Http\Controllers\Follow::class, 'capitalFeed'])
    ->where('agency', '[0-9A-Za-z]{1,4}')->where('fms', '[0-9A-Za-z][0-9A-Za-z &.-]{0,19}')->name('feed.capital');
Route::get('/feeds/district/{type}-{id}.atom', [\App\Http\Controllers\Follow::class, 'districtFeed'])
    ->where('type', 'cc|cd|sd|bb|pp|zipcode')->where('id', '[0-9]{1,5}')->name('feed.district');
Route::get('/procurement/solicitations', [ProcurementController::class, 'solicitations'])->name('procurement.solicitations');
Route::get('/procurement/solicitation/{epin}', [ProcurementController::class, 'solicitationProfile'])->name('procurement.solicitation');
Route::get('/procurement/agency/{name}', [ProcurementController::class, 'orgProcurement'])->where('name', '.*')->name('agency.procurement');
// Moved to /sites/digital-services (2026-10-11, above). nginx 301s these before PHP;
// this is the fallback for anything that reaches the app (a local stack, a missed block).
// ⚠ The bare path is its own literal route so the frontend smoke still PROBES an old
// address (test_a_renamed_path_keeps_a_row_for_its_redirect); `{rest}` takes the rest.
Route::get('/research/digital-reform', function () {
    $q = request()->getQueryString();
    return redirect('/sites/digital-services' . ($q ? '?' . $q : ''), 301);
});
Route::get('/research/digital-reform/{rest}', function (string $rest) {
    $q = request()->getQueryString();
    return redirect('/sites/digital-services/' . $rest . ($q ? '?' . $q : ''), 301);
})->where('rest', '.*')->name('research.digital-reform.moved');
Route::get('/procurement/transactions', [ProcurementController::class, 'transactions'])->name('procurement.transactions');
Route::get('/procurement/transactions/search', [ProcurementController::class, 'transactionsSearch'])->name('procurement.transactions.search');
// Budget, Revenue and Payroll left Procurement for the Finances section (owner,
// 2026-10-27; docs/FINANCES-SECTION-PLAN.md). The old paths 301, query kept
// (?fiscal_year=, and payroll's explorer filters), so links and bookmarks land.
// ⚠ Written out, not looped: the frontend smoke reads literal paths, and a renamed
// path keeps a smoke row for its redirect (test_a_renamed_path_keeps_a_row_for_its_redirect).
Route::get('/procurement/budget', function () {
    $q = request()->getQueryString();
    return redirect('/finances/budget' . ($q ? '?' . $q : ''), 301);
})->name('procurement.budget.moved');
Route::get('/procurement/revenue', function () {
    $q = request()->getQueryString();
    return redirect('/finances/revenue' . ($q ? '?' . $q : ''), 301);
})->name('procurement.revenue.moved');
Route::get('/procurement/payroll', function () {
    $q = request()->getQueryString();
    return redirect('/finances/payroll' . ($q ? '?' . $q : ''), 301);
})->name('procurement.payroll.moved');
Route::get('/finances', [FinancesController::class, 'index'])->name('finances.index');
Route::get('/finances/budget', [FinancesController::class, 'budget'])->name('finances.budget');
Route::get('/finances/budget/agency/{id}', [FinancesController::class, 'budgetAgency'])->where('id', '[0-9]+')->name('finances.budget.agency');
Route::get('/finances/budget/agency/{id}/compare', [FinancesController::class, 'budgetAgencyCompare'])->where('id', '[0-9]+')->name('finances.budget.agency.compare');
Route::get('/finances/budget/agency/{id}/export.csv', [FinancesController::class, 'budgetAgencyCsv'])->where('id', '[0-9]+')->name('finances.budget.agency.csv');
Route::get('/finances/revenue', [FinancesController::class, 'revenue'])->name('finances.revenue');
Route::get('/finances/payroll', [FinancesController::class, 'payroll'])->name('finances.payroll');
Route::get('/procurement/nycha', [NychaController::class, 'index'])->name('procurement.nycha');
Route::get('/procurement/nycha/budget', [NychaController::class, 'budget'])->name('procurement.nycha.budget');
Route::get('/procurement/nycha/revenue', [NychaController::class, 'revenue'])->name('procurement.nycha.revenue');
Route::get('/procurement/nycha/contracts', [NychaController::class, 'contracts'])->name('procurement.nycha.contracts');
Route::get('/procurement/nycha/spending', [NychaController::class, 'spending'])->name('procurement.nycha.spending');
Route::get('/procurement/data-sources', [ProcurementController::class, 'dataSources'])->name('procurement.datasources');
// Contracts worth a closer look (owner, 2026-10-19): the public review priority list.
Route::get('/procurement/review-priority', [\App\Http\Controllers\ReviewPriorityController::class, 'index'])->name('procurement.review-priority');
// Context on a listed contract: any signed-in person; moderated before it is shown.
Route::get('/procurement/review-priority/context/{id}', [\App\Http\Controllers\ReviewPriorityController::class, 'contextForm'])
    ->where('id', '[A-Za-z0-9][A-Za-z0-9\-_.]{2,63}')->name('procurement.review-priority.context')->middleware('workspace:person');
Route::post('/procurement/review-priority/context/{id}', [\App\Http\Controllers\ReviewPriorityController::class, 'contextStore'])
    ->where('id', '[A-Za-z0-9][A-Za-z0-9\-_.]{2,63}')->name('procurement.review-priority.context.store')->middleware('workspace:person');
// The same explanation written for AI agents: which MCP tool answers what, and the rules (2026-10-18).
Route::get('/procurement/data-sources.md', [ProcurementController::class, 'dataSourcesForAgents'])->name('procurement.datasources.agents');

# Legacy OCE blog redirects
Route::get('/blog/the-missing-pieces-bridging-nyc-procurement-data-with-ocds', fn() =>
    redirect('/articles/the-missing-pieces-bridging-nyc-procurement-data-with-ocds', 301));
Route::get('/blog/all-in-a-days-work-building-the-open-contracting-explorer', fn() =>
    redirect('/articles/all-in-a-days-work-building-the-open-contracting-explorer', 301));


// ⚠ LAST. A URL no route matches used to 404 before any route middleware ran: no session,
// no LoadIdentity, so a signed-in person got the signed-out classic 404 (never the shell).
// The fallback runs inside the `web` group, so the 404 page knows who is reading it.
// Every method, answered as before there was a fallback: 405 (with Allow) when a real route
// has this path under another method, else 404. Route::fallback is GET only, so an unknown
// POST matched it by path and became a 405; without CSRF excluded, a POST here was a 419 on prod.
Route::any('{fallbackPlaceholder}', function (Request $request) {
    $allow = collect(Route::getRoutes()->getRoutes())
        ->filter(fn ($r) => !$r->isFallback && $r->matches($request, false))
        ->flatMap(fn ($r) => $r->methods())->unique()->values()->all();
    if ($allow) {
        throw new \Symfony\Component\HttpKernel\Exception\MethodNotAllowedHttpException($allow);
    }
    abort(404);
})->where('fallbackPlaceholder', '.*')->fallback()
  ->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class);
