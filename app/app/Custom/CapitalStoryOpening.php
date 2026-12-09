<?php

namespace App\Custom;

/**
 * The capital storyscroller's opening words: ONE owner for the two places they
 * appear, the full story (sub/capital-story, /projects/about) and the teaser at the
 * top of /projects (sub/capital-story-teaser). Reviewer feedback 2026-10-22 wanted
 * the story back on /projects; the owner chose a short, collapsible teaser that
 * opens the full story (2026-10-23), so the opening is shown twice and must read the
 * same in both.
 */
class CapitalStoryOpening
{
    const EYEBROW = 'The capital program · an introduction';
    const HEADLINE = 'Almost everything you see is capital.';
    const LEAD = 'Streets, sewers, parks, libraries, hospitals, firehouses, jails. Most anything the city builds or buys that is meant to last years is paid for through the capital budget, mostly with borrowed money.';
}
