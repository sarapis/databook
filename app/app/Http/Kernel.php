<?php

namespace App\Http;

use Illuminate\Foundation\Http\Kernel as HttpKernel;

class Kernel extends HttpKernel
{
    /**
     * The application's global HTTP middleware stack.
     *
     * These middleware are run during every request to your application.
     *
     * @var array
     */
    protected $middleware = [
        // ⚠ FIRST, before anything else sees the request: `/index.php/admin/…`
        // bypassed every nginx-only gate (see the class).
        \App\Http\Middleware\RejectFrontControllerPath::class,
        // No other site frames a Databook page (review 2026-11-20 L19d).
        \App\Http\Middleware\FrameOptions::class,
        // \App\Http\Middleware\TrustHosts::class,
        \App\Http\Middleware\TrustProxies::class,
        \Illuminate\Http\Middleware\HandleCors::class,
        \App\Http\Middleware\PreventRequestsDuringMaintenance::class,
        \Illuminate\Foundation\Http\Middleware\ValidatePostSize::class,
        \App\Http\Middleware\TrimStrings::class,
        \Illuminate\Foundation\Http\Middleware\ConvertEmptyStringsToNull::class,
    ];

    /**
     * The application's route middleware groups.
     *
     * @var array
     */
    protected $middlewareGroups = [
        'web' => [
            \App\Http\Middleware\EncryptCookies::class,
            \Illuminate\Cookie\Middleware\AddQueuedCookiesToResponse::class,
            \Illuminate\Session\Middleware\StartSession::class,
            // \Illuminate\Session\Middleware\AuthenticateSession::class,
            \Illuminate\View\Middleware\ShareErrorsFromSession::class,
            \App\Http\Middleware\VerifyCsrfToken::class,
            // Who is signed in (null unless identity is on): request `me`, view `$me`.
            \App\Http\Middleware\LoadIdentity::class,
            // An admin viewing as someone (App\Identity\ViewAs) changes nothing: GET/HEAD only.
            \App\Http\Middleware\ViewAsReadOnly::class,
            // A page drawn in the site shell (a signed-in trial) is never shared by a cache.
            \App\Http\Middleware\SiteShellPrivate::class,
            \Illuminate\Routing\Middleware\SubstituteBindings::class,
        ],

        'api' => [
            'throttle:60,1,api',
            \Illuminate\Routing\Middleware\SubstituteBindings::class,
        ],
    ];

    /**
     * The application's route middleware.
     *
     * These middleware may be assigned to groups or used individually.
     *
     * @var array
     */
    protected $routeMiddleware = [
        'auth' => \App\Http\Middleware\Authenticate::class,
        // The workspace gate: role when identity is on, nginx's credential when off.
        'workspace' => \App\Http\Middleware\RequireWorkspaceRole::class,
        // A project site's artifact: frame the page in its site (docs/PROJECT-SITES-PLAN.md).
        'site-artifact' => \App\Http\Middleware\SiteArtifact::class,
        // A page for a project's members only (Databook Ops' Data health).
        'project-member' => \App\Http\Middleware\RequireProjectMember::class,
        'auth.basic' => \Illuminate\Auth\Middleware\AuthenticateWithBasicAuth::class,
        'bindings' => \Illuminate\Routing\Middleware\SubstituteBindings::class,
        'cache.headers' => \Illuminate\Http\Middleware\SetCacheHeaders::class,
        'can' => \Illuminate\Auth\Middleware\Authorize::class,
        'guest' => \App\Http\Middleware\RedirectIfAuthenticated::class,
        'password.confirm' => \Illuminate\Auth\Middleware\RequirePassword::class,
        'signed' => \Illuminate\Routing\Middleware\ValidateSignature::class,
        'throttle' => \Illuminate\Routing\Middleware\ThrottleRequests::class,
        'verified' => \Illuminate\Auth\Middleware\EnsureEmailIsVerified::class,
    ];
}
