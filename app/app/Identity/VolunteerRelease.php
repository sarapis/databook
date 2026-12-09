<?php

namespace App\Identity;

/**
 * The contributor release a person accepts when they apply to volunteer (owner,
 * 2026-10-07). ONE owner of its words: the form shows these paragraphs and the
 * application records VERSION, so what each person agreed to can always be shown.
 *
 * It restates, in the first person, what resources/legal/user-terms.md already
 * says (Licence: CC BY 4.0, credit as "Databook Users" or by name; not employment;
 * public matters only; conflicts declared). ⚠ Change the words, change VERSION:
 * an application keeps the version it accepted, never a later text.
 */
final class VolunteerRelease
{
    public const VERSION = '2026-10-07';

    /** @return list<string> */
    public static function paragraphs(): array
    {
        return [
            'I license everything I contribute to Databook (reviews, ratings, notes, sources, corrections and the '
                . 'evidence I save) under the Creative Commons Attribution 4.0 International licence (CC BY 4.0). '
                . 'Anyone may share and adapt it, with credit to "Databook Users", or to me by name if I choose that '
                . 'in my account settings.',
            'Sarapis, which runs Databook, may publish, edit for clarity, decline or remove my contributions, and '
                . 'may sign them as records that point at the facts and evidence they rest on.',
            'I have the right to contribute what I submit. It is my own work, or quotes a source briefly and names it.',
            'Volunteering is not employment. I will not be paid, and I can stop at any time.',
            'I will keep to public matters, post nothing confidential or personal about private individuals, and '
                . 'say so when I have a stake in a vendor, agency or program I review.',
        ];
    }
}
