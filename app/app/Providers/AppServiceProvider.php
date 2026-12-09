<?php

namespace App\Providers;

use Illuminate\Http\Request;
use Illuminate\Support\Facades\URL;
use Illuminate\Support\ServiceProvider;

class AppServiceProvider extends ServiceProvider
{
    /**
     * Register any application services.
     *
     * @return void
     */
    public function register()
    {
        //
    }

    /**
     * Bootstrap any application services.
     *
     * @return void
     */
    public function boot()
    {
        // Force HTTPS for URL generation when serving on production domain
        // Note: APP_ENV is 'local' even in production, so we detect by APP_URL or request host
        if (str_contains(config('app.url', ''), 'databook.nyc') ||
            str_contains(request()->getHost() ?? '', 'databook.nyc')) {
            URL::forceScheme('https');
        }

        // One string from the request, never an array: `?to[]=x` made every `(string)
        // $request->input('to')` an "Array to string conversion", a 500 (review 2026-11-14
        // L29). Exactly the cast's result for anything else; an array reads as the default.
        // test_request_text_input.py keeps controllers off the bare cast.
        Request::macro('textInput', function (string $key, $default = '') {
            $v = $this->input($key, $default);
            return is_array($v) ? (string) $default : (string) $v;
        });
        Request::macro('textQuery', function (string $key, $default = '') {
            $v = $this->query($key, $default);
            return is_array($v) ? (string) $default : (string) $v;
        });
    }
}
