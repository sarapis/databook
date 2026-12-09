<?php

namespace App\Custom;

/**
 * The "stop these emails" link in a project's emails (decision 48): invitations to answer
 * and "still waiting on you" reminders. Signed with the app key, so the link alone is the
 * authority to stop ONE address's emails about ONE project, and nothing else.
 */
class SiteReminders
{
    public static function signature(string $project, string $email): string
    {
        return hash_hmac('sha256', 'site-reminders|' . $project . '|' . mb_strtolower($email), (string) config('app.key'));
    }

    public static function valid(string $project, string $email, string $sig): bool
    {
        return $sig !== '' && hash_equals(self::signature($project, $email), $sig);
    }

    public static function stopUrl(string $project, string $email): string
    {
        return route('project-site.reminders.stop', ['project' => $project,
            'e' => mb_strtolower($email), 's' => self::signature($project, $email)]);
    }
}
